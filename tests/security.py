"""Security regression suite: only uses a temporary database and test clients."""

import os, tempfile, re, sqlite3, time, hashlib, hmac, io
from unittest.mock import patch

os.environ["DATABASE"] = tempfile.mktemp(suffix=".sqlite3")
os.environ["UPLOADS_PER_HOUR"] = "1000"
from app import app, db, USER, PASSWORD, KEY
from support import start_workers

stop_workers = start_workers(db, app)
app.config["TESTING"] = True
c = app.test_client()
anon = app.test_client()


def field(r, name="csrf"):
    return re.findall(r'name="' + name + r'" value="([^"]+)"', r.text)[-1]


def login(client):
    r = client.get("/admin/login")
    assert r.status_code == 200
    return client.post(
        "/admin/login", data={"username": USER, "password": PASSWORD, "csrf": field(r)}
    )


def upload(html="<h1>Original</h1>", **kw):
    r = c.post("/api/projects", json={"html": html, **kw})
    assert r.status_code == 201, r.status_code
    return r.json["id"]


def ids():
    with db() as d:
        return [r[0] for r in d.execute("SELECT id FROM projects ORDER BY id")]


slug = upload(title="<img src=x onerror=alert(1)>")
original = c.get("/" + slug).data
for method in ("post", "put", "patch", "delete"):
    for path in ("/" + slug, "/api/projects/" + slug):
        assert getattr(anon, method)(path, json={"html": "REPLACED"}).status_code in (
            403,
            404,
            405,
        )
for fieldname in ("id", "slug", "url"):
    r = anon.post("/api/projects", json={"html": "REPLACED", fieldname: slug})
    assert r.status_code == 400
assert c.get("/" + slug).data == original
with db() as d:
    for sql, args in [
        ("UPDATE projects SET html=? WHERE id=?", ("REPLACED", slug)),
        (
            "INSERT OR REPLACE INTO projects VALUES(?,?,?,?,?)",
            (slug, "x", "REPLACED", 8, 1),
        ),
    ]:
        try:
            d.execute(sql, args)
            raise AssertionError("Database accepted mutation")
        except sqlite3.IntegrityError:
            pass
with patch("app.new_project_id", side_effect=[slug, "abcdefghijkl"]):
    assert upload("<h1>Second</h1>") == "abcdefghijkl"
assert c.get("/" + slug).data == original
assert anon.get("/admin").status_code == 303
assert anon.post("/admin/delete/" + slug, data={}).status_code == 401
assert (
    anon.post(
        "/admin/delete-all", data={"password": PASSWORD, "confirmation": "DELETE ALL"}
    ).status_code
    == 401
)
assert c.get("/").headers.get("Set-Cookie") is None
assert (
    c.post("/admin/login", data={"username": USER, "password": PASSWORD}).status_code
    == 403
)
r = c.get("/admin/login")
token = field(r)
assert (
    c.post(
        "/admin/login",
        data={"username": USER, "password": PASSWORD, "csrf": token},
        headers={"Origin": "null"},
    ).status_code
    == 403
)
assert login(c).status_code == 303
r = c.get("/admin")
assert r.status_code == 200 and "<img src=x" not in r.text and "&lt;img src=x" in r.text
assert (
    "'unsafe-inline'" not in r.headers["Content-Security-Policy"]
    and "nonce-" in r.headers["Content-Security-Policy"]
)
assert (
    r.headers["Cache-Control"] == "no-store"
    and r.headers.get("Content-Encoding") is None
)
assert r.headers["X-Frame-Options"] == "DENY"
assert c.get("/admin?q=" + slug).text.count('class="project-row"') == 1
assert c.get("/admin?q=%27%20OR%201=1--").text.count('class="project-row"') == 0
assert c.get("/admin?q=%25").text.count('class="project-row"') == 0
r = c.get("/admin/delete/" + slug)
token = field(r)
assert c.get("/" + slug).data == original  # GET confirmation never deletes.
assert (
    anon.post(
        "/admin/delete/" + slug, data={"csrf": token, "confirm": "delete"}
    ).status_code
    == 401
)
assert (
    c.post(
        "/admin/delete/" + slug,
        data={"csrf": token, "confirm": "delete"},
        headers={"Origin": "null"},
    ).status_code
    == 403
)
assert c.post("/admin/delete/" + slug, data={"csrf": token}).status_code == 400
assert (
    c.post(
        "/admin/delete/" + slug, data={"csrf": token, "confirm": "delete"}
    ).status_code
    == 303
)
assert c.get("/" + slug).status_code == 404
with db() as d:
    assert d.execute("SELECT 1 FROM project_ids WHERE id=?", (slug,)).fetchone()
    try:
        d.execute(
            "INSERT INTO projects VALUES(?,?,?,?,?)", (slug, "reuse", "REPLACED", 8, 1)
        )
        raise AssertionError("Reused retired URL")
    except sqlite3.IntegrityError:
        pass
    for sql in ("DELETE FROM project_ids", "UPDATE project_ids SET id=id"):
        try:
            d.execute(sql)
            raise AssertionError("Changed reservation registry")
        except sqlite3.IntegrityError:
            pass
with patch("app.new_project_id", side_effect=[slug, "bcdefghijklm"]):
    assert upload("<h1>Third</h1>") == "bcdefghijklm"
# Re-authentication, CSRF, explicit confirmation, and concurrent changes all fail closed.
before = ids()
r = c.get("/admin/delete-all")
token = field(r)
snapshot = field(r, "snapshot")
assert ids() == before
payload = {
    "csrf": token,
    "snapshot": snapshot,
    "password": "WRONG",
    "confirmation": "DELETE ALL",
}
assert c.post("/admin/delete-all", data=payload).status_code == 403 and ids() == before
payload["password"] = PASSWORD
payload["confirmation"] = "yes"
assert c.post("/admin/delete-all", data=payload).status_code == 400 and ids() == before
payload["confirmation"] = "DELETE ALL"
payload["csrf"] = "forged"
assert c.post("/admin/delete-all", data=payload).status_code == 403 and ids() == before
payload["csrf"] = token
fourth = upload("<h1>Fourth</h1>")
assert (
    c.post("/admin/delete-all", data=payload).status_code == 409
    and len(ids()) == len(before) + 1
)
other = app.test_client()
assert login(other).status_code == 303
r = c.get("/admin/delete-all")
payload.update(csrf=field(r), snapshot=field(r, "snapshot"))
assert c.post("/admin/delete-all", data=payload).status_code == 303 and ids() == []
assert other.get("/admin").status_code == 303  # Bulk deletion revokes other sessions.
assert (
    c.post("/admin/delete-all", data=payload).status_code == 403
)  # Old form cannot replay.
# Logout revokes the server session, including a replayed signed cookie.
r = c.get("/admin")
token = field(r)  # Header logout is the first form.
cookie = c.get_cookie("cordium_admin", path="/admin").value
assert c.post("/admin/logout", data={"csrf": token}).status_code == 303
replay = app.test_client()
replay.set_cookie("cordium_admin", cookie, path="/admin")
assert replay.get("/admin").status_code == 303
assert login(c).status_code == 303
with db() as d:
    d.execute("UPDATE admin_sessions SET expires=?", (int(time.time()) - 1,))
assert c.get("/admin").status_code == 303
# Expired reservations survive removal of every project; rate records contain no raw IP.
with db() as d:
    assert d.execute("SELECT count(*) FROM project_ids").fetchone()[0] == 4
    assert all(
        re.fullmatch("[a-f0-9]{64}", r[0]) for r in d.execute("SELECT key FROM limits")
    )
assert c.get("/administrator").status_code == 404
assert c.get("/admin", headers={"Host": "evil.example"}).status_code == 400
assert c.get("/admin/login").headers["Referrer-Policy"] == "same-origin"
assert (
    c.post("/api/projects", data=b"\xff", content_type="text/html").status_code == 400
)
assert c.post("/api/projects", json={"html": "\ud800"}).status_code == 400
# Failed logins are throttled even when a public peer supplies forged proxy headers.
blocked = app.test_client()
for i in range(11):
    r = blocked.get("/admin/login")
    token = field(r)
    r = blocked.post(
        "/admin/login",
        data={"csrf": token, "username": "nobody", "password": "wrong"},
        headers={"CF-Connecting-IP": f"203.0.113.{i+1}"},
        environ_overrides={"REMOTE_ADDR": "8.8.8.8"},
    )
    assert r.status_code == (401 if i < 10 else 429), r.status_code
assert int(r.headers["Retry-After"]) > 0
assert "HttpOnly" in app.test_client().get("/admin/login").headers["Set-Cookie"]
print(
    "PASS: immutable live/deleted IDs, DB mutation guards, collision retry, anonymous access controls, CSRF/session binding, strict CSP, search escaping, delete-all reauthentication/confirmation/snapshot, replay prevention, logout revocation and session expiry."
)
stop_workers()
os.unlink(os.environ["DATABASE"])
