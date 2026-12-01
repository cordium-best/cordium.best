import os, tempfile, re

os.environ["DATABASE"] = tempfile.mktemp(suffix=".sqlite3")
os.environ["UPLOADS_PER_HOUR"] = "5"
os.environ["MAX_HTML_BYTES"] = "1048576"
from app import app, USER, PASSWORD, db
from support import start_workers

stop_workers = start_workers(db, app)
c = app.test_client()


def token(r):
    return re.findall(r'name="csrf" value="([^"]+)', r.text)[-1]


assert c.get("/healthz").status_code == 200
assert c.get("/admin").status_code == 303
r = c.post(
    "/api/projects",
    json={
        "title": "<script>bad</script>",
        "html": "<h1>Hello</h1><script>console.log(1)</script>",
    },
)
assert r.status_code == 201, r.status_code
slug = r.json["id"]
assert re.fullmatch("[a-z0-9]{12}", slug)
r = c.get("/" + slug)
assert (
    r.status_code == 200
    and "sandbox allow-scripts" in r.headers["Content-Security-Policy"]
)
assert "allow-same-origin" not in r.headers["Content-Security-Policy"]
assert c.delete("/api/projects/" + slug).status_code in (403, 404, 405)
assert (
    c.post("/api/projects", data="<h1>raw</h1>", content_type="text/html").status_code
    == 201
)
import io

assert (
    c.post(
        "/api/projects", data={"file": (io.BytesIO(b"<h1>file</h1>"), "index.html")}
    ).status_code
    == 201
)
assert c.post("/api/projects", json={"html": ""}).status_code == 400
assert c.post("/api/projects", json={"html": "x" * 1048577}).status_code == 413
for _ in range(55):
    assert c.post("/api/projects", json={"html": ""}).status_code == 400
assert c.post("/api/projects", json={"html": "hi"}).status_code == 429
assert c.post("/admin/delete/" + slug).status_code == 401
r = c.get("/admin/login")
assert (
    c.post(
        "/admin/login", data={"username": USER, "password": PASSWORD, "csrf": token(r)}
    ).status_code
    == 303
)
assert c.post("/admin/delete/" + slug).status_code == 403
r = c.get("/admin")
assert b"&lt;script&gt;bad" in r.data
csrf = token(c.get("/admin/delete/" + slug))
assert (
    c.post(
        "/admin/delete/" + slug, data={"csrf": csrf, "confirm": "delete"}
    ).status_code
    == 303
)
assert c.get("/" + slug).status_code == 404
with db() as d:
    assert d.execute("SELECT count(*) FROM projects").fetchone()[0] == 2
stop_workers()
os.unlink(os.environ["DATABASE"])
print(
    "PASS: JSON, raw and file uploads; exact ID length; sandbox; validation; size/rate limits; admin authentication, escaping, CSRF and deletion; SQLite persistence."
)
