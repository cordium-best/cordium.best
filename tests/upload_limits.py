import os, tempfile, re, io, subprocess, sys

os.environ["DATABASE"] = tempfile.mktemp(suffix=".sqlite3")
os.environ["MAX_HTML_BYTES"] = "10485760"
os.environ["TRUST_CLOUDFLARE"] = "true"
from app import app, db, USER, PASSWORD, html_limit
from support import start_workers

stop_workers = start_workers(db, app)
app.config["TESTING"] = True
c = app.test_client()


def token(r):
    return re.findall('name="csrf" value="([^"]+)', r.text)[-1]


assert html_limit() == 10485760
payload = b"x" * 10485760
for kwargs in (
    {"data": payload, "content_type": "text/html"},
    {"json": {"html": payload.decode()}},
    {"data": {"file": (io.BytesIO(payload), "index.html")}},
):
    r = c.post("/api/projects", **kwargs)
    assert r.status_code == 201, (r.status_code, r.status_code)
slug = r.json["id"]
assert (
    c.post("/api/projects", data=payload + b"x", content_type="text/html").status_code
    == 413
)
# JSON escaping overhead is distinct from the decoded UTF-8 HTML byte limit.
assert (
    c.post(
        "/api/projects",
        data=b'{"html":"' + b"\\u0078" * 10485760 + b'"}',
        content_type="application/json",
        headers={"CF-Connecting-IP": "203.0.113.99"},
    ).status_code
    == 201
)
assert c.get("/healthz").status_code == 200
r = c.get("/admin/login")
assert (
    c.post(
        "/admin/login", data={"csrf": token(r), "username": USER, "password": PASSWORD}
    ).status_code
    == 303
)
form = {
    "storage_amount": "10",
    "storage_unit": "GiB",
    "html_amount": "2",
    "password": PASSWORD,
}
form["csrf"] = token(c.get("/admin/settings"))
assert c.post("/admin/settings", data={**form, "password": "wrong"}).status_code == 403
assert html_limit() == 10485760
assert c.post("/admin/settings", data={**form, "html_amount": "33"}).status_code == 400
assert c.post("/admin/settings", data={**form, "html_amount": "NaN"}).status_code == 400
assert c.post("/admin/settings", data=form).status_code == 303
assert html_limit() == 2097152
assert c.get("/" + slug).status_code == 200
assert (
    c.post("/api/projects", data=b"x" * 2097153, content_type="text/html").status_code
    == 413
)
headers = {
    "Accept": "application/json, text/event-stream",
    "MCP-Protocol-Version": "2025-11-25",
}
r = c.post(
    "/mcp",
    headers=headers,
    json={
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "get_cordium_info"},
    },
)
assert r.json["result"]["structuredContent"]["max_html_bytes"] == 2097152
r = c.post(
    "/mcp",
    headers=headers,
    json={
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "publish_html", "arguments": {"html": "x" * 2097153}},
    },
)
assert (
    r.json["result"]["isError"]
    and r.json["result"]["structuredContent"]["status"] == 413
)
for path in ("/", "/developers", "/policies"):
    r = c.get(path)
    assert "%%HTML_LIMIT%%" not in r.text
    assert "2.097152 MB" in r.text
assert c.get("/openapi.json").json["paths"]
assert "2097152 bytes of decoded HTML" in c.get("/llms.txt").text
value = subprocess.check_output(
    [sys.executable, "-c", "from app import html_limit;print(html_limit())"],
    env=dict(os.environ, MAX_HTML_BYTES="1"),
    text=True,
).strip()
assert value == "2097152"
print(
    "PASS: exact 10 MiB raw/JSON/multipart uploads, escaped JSON, oversize rejection, password validation, persistent owner limit, immutable existing pages, dynamic docs, REST/MCP enforcement."
)
stop_workers()
os.unlink(os.environ["DATABASE"])
