import os, tempfile, re, subprocess, sys

os.environ["DATABASE"] = tempfile.mktemp(suffix=".sqlite3")
os.environ["MAX_STORAGE_BYTES"] = "10737418240"
from app import app, db, USER, PASSWORD, storage_quota
from support import start_workers

stop_workers = start_workers(db, app)
app.config["TESTING"] = True
c = app.test_client()
anon = app.test_client()


def token(r):
    return re.findall('name="csrf" value="([^"]+)', r.text)[-1]


r = c.get("/admin/login")
assert (
    c.post(
        "/admin/login", data={"csrf": token(r), "username": USER, "password": PASSWORD}
    ).status_code
    == 303
)
assert anon.get("/admin/settings").status_code == 303
assert anon.post("/admin/settings", data={}).status_code == 401
for letter in ("a", "b"):
    assert c.post("/api/projects", json={"html": letter * 600000}).status_code == 201
assert storage_quota() == 10737418240
r = c.get("/admin/settings")
csrf = token(r)


def save(amount="2.0", unit="MiB", password=PASSWORD, csrf_value=csrf, headers=None):
    return c.post(
        "/admin/settings",
        data={
            "csrf": csrf_value,
            "storage_amount": amount,
            "storage_unit": unit,
            "password": password,
        },
        headers=headers or {},
    )


assert save(csrf_value="forged").status_code == 403
assert save(headers={"Origin": "null"}).status_code == 403
assert save(password="wrong").status_code == 403
assert save(amount="NaN").status_code == 400
assert save(unit="GiB;DROP TABLE projects").status_code == 400
assert save(amount="1").status_code == 409
assert storage_quota() == 10737418240
assert save().status_code == 303
assert storage_quota() == 2097152
assert b"Settings saved" in c.get("/admin/settings").data
assert save().status_code == 403  # Old CSRF form cannot be replayed.
assert c.post("/api/projects", json={"html": "c" * 900000}).status_code == 507
r = c.post(
    "/mcp",
    json={
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "publish_html", "arguments": {"html": "d" * 900000}},
    },
    headers={
        "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": "2025-11-25",
    },
)
assert (
    r.json["result"]["isError"]
    and r.json["result"]["structuredContent"]["status"] == 507
)
# A fresh process with a different environment fallback must still read the saved quota.
env = dict(os.environ)
env["MAX_STORAGE_BYTES"] = "99999999999"
value = subprocess.check_output(
    [sys.executable, "-c", "from app import storage_quota; print(storage_quota())"],
    env=env,
    text=True,
).strip()
assert value == "2097152", value
csrf = token(c.get("/admin/settings"))
assert save(amount="9999999999999999999", unit="B", csrf_value=csrf).status_code == 400
assert save(amount="3", csrf_value=csrf).status_code == 429
assert storage_quota() == 2097152
with db() as d:
    assert d.execute("SELECT count(*) FROM projects").fetchone()[0] == 2
    assert d.execute("SELECT sum(bytes) FROM projects").fetchone()[0] == 1200000
# Standard and advertised favicon files must be publicly readable.
for path, mime in [
    ("/favicon.ico", "image/x-icon"),
    ("/favicon.png", "image/png"),
    ("/favicon.svg", "image/svg+xml"),
]:
    r = anon.get(path)
    assert r.status_code == 200 and r.mimetype == mime
rpc = anon.post(
    "/mcp",
    json={
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {"protocolVersion": "2025-11-25"},
    },
    headers={"Accept": "application/json, text/event-stream"},
)
icons = rpc.json["result"]["serverInfo"]["icons"]
assert icons[0]["mimeType"] == "image/png" and "?v=" in icons[0]["src"]
print(
    "PASS: owner-only settings, CSRF/origin/password checks, limits/validation, no lowering below usage, persistent quota across processes, REST/MCP enforcement, reauthentication throttling and current favicon metadata."
)
stop_workers()
os.unlink(os.environ["DATABASE"])
