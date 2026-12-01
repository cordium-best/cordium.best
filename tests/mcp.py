import os, tempfile, json, re

os.environ["DATABASE"] = tempfile.mktemp(suffix=".sqlite3")
os.environ["UPLOADS_PER_HOUR"] = "4"
from app import app, db, BASE
from support import start_workers

stop_workers = start_workers(db, app)
app.config["TESTING"] = True
c = app.test_client()
headers = {
    "Accept": "application/json, text/event-stream",
    "MCP-Protocol-Version": "2025-11-25",
}


def rpc(method, params=None, extra_headers=None):
    return c.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
        headers={**headers, **(extra_headers or {})},
    )


def call(name, args=None, **kw):
    return rpc("tools/call", {"name": name, "arguments": args or {}}, **kw)


r = rpc(
    "initialize",
    {
        "protocolVersion": "2025-11-25",
        "clientInfo": {"name": "test", "version": "1"},
        "capabilities": {},
    },
)
assert r.status_code == 200 and r.json["result"]["protocolVersion"] == "2025-11-25"
assert "Mcp-Session-Id" not in r.headers and "Set-Cookie" not in r.headers
assert (
    r.headers["Cache-Control"] == "no-store"
    and r.headers["X-Robots-Tag"] == "noindex, nofollow"
)
assert (
    c.post(
        "/mcp",
        json={"jsonrpc": "2.0", "method": "notifications/initialized"},
        headers=headers,
    ).status_code
    == 202
)
assert c.get("/mcp").status_code == 405 and c.delete("/mcp").status_code == 405
for origin in ("null", "https://evil.example"):
    assert rpc("tools/list", extra_headers={"Origin": origin}).status_code == 403
r = rpc("tools/list", extra_headers={"Origin": BASE})
assert (
    r.headers["Access-Control-Allow-Origin"] == BASE
    and "Access-Control-Allow-Credentials" not in r.headers
)
assert c.options("/mcp", headers={"Origin": BASE}).status_code == 204
assert (
    rpc("tools/list", extra_headers={"MCP-Protocol-Version": "wrong"}).status_code
    == 400
)
assert (
    rpc("initialize", {"protocolVersion": "future"}).json["result"]["protocolVersion"]
    == "2025-11-25"
)
assert (
    c.post("/mcp", data="{", content_type="application/json", headers=headers).json[
        "error"
    ]["code"]
    == -32700
)
assert (
    c.post(
        "/mcp",
        json=[{"jsonrpc": "2.0", "method": "tools/list", "id": 1}],
        headers=headers,
    ).status_code
    == 400
)
names = [tool["name"] for tool in rpc("tools/list").json["result"]["tools"]]
assert set(names) == {
    "publish_html",
    "get_project_info",
    "get_cordium_info",
    "get_publication_status",
    "delete_project",
}
assert rpc("admin.delete").json["error"]["code"] == -32601
assert call("delete_project", {"id": "abcdefghijkl"}).json["error"]["code"] == -32602
assert (
    call("publish_html", {"html": "bad", "id": "abcdefghijkl"}).json["error"]["code"]
    == -32602
)
assert (
    call("get_project_info", {"id": "https://example.com"}).json["error"]["code"]
    == -32602
)
assert call("get_cordium_info").json["result"]["structuredContent"][
    "possible_url_ids"
] == str(36**12)
assert (
    rpc("resources/read", {"uri": "file:///etc/passwd"}).json["error"]["code"] == -32602
)
assert (
    "/mcp"
    in rpc("resources/read", {"uri": "cordium://guide"}).json["result"]["contents"][0][
        "text"
    ]
)
assert (
    json.loads(
        rpc("resources/read", {"uri": "cordium://openapi"}).json["result"]["contents"][
            0
        ]["text"]
    )["openapi"]
    == "3.1.0"
)
assert rpc("prompts/list").json["result"]["prompts"][0]["name"] == "publish_preview"
assert (
    rpc("prompts/get", {"name": "publish_preview"}).json["result"]["messages"][0][
        "role"
    ]
    == "user"
)
assert c.post("/api/projects", json={"html": "<h1>REST first</h1>"}).status_code == 201
r = call("publish_html", {"html": "<h1>MCP preview</h1>", "title": "A page"})
assert r.status_code == 200 and not r.json["result"]["isError"]
data = r.json["result"]["structuredContent"]
slug = data["id"]
assert re.fullmatch("[a-z0-9]{12}", slug) and data["preview_url"] == BASE + "/" + slug
assert c.get("/" + slug).data == b"<h1>MCP preview</h1>"
assert any(
    x["type"] == "resource_link" and x["uri"] == data["url"]
    for x in r.json["result"]["content"]
)
metadata = call("get_project_info", {"id": slug}).json["result"]["structuredContent"]
assert (
    metadata["preview_url"] == data["url"]
    and "html" not in metadata
    and "title" not in metadata
)
# Calls without an ID are ignored; they must never create a page.
assert (
    c.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {"name": "publish_html", "arguments": {"html": "SILENT WRITE"}},
        },
        headers=headers,
    ).status_code
    == 202
)
assert call("publish_html", {"html": ""}).json["result"]["isError"]
assert call("publish_html", {"html": "valid", "title": "\ud800"}).json["result"][
    "isError"
]
for _ in range(59):
    assert c.post("/api/projects", json={"html": ""}).status_code == 400
for _ in range(56):
    assert call("publish_html", {"html": ""}).json["result"]["isError"]
r = call("publish_html", {"html": "Over quota"})
assert r.status_code == 429 and int(r.headers["Retry-After"]) > 0
assert c.post("/api/projects", json={"html": "Fifth attempt"}).status_code == 429
with db() as d:
    assert d.execute("SELECT count(*) FROM projects").fetchone()[0] == 2
    d.execute("DELETE FROM projects WHERE id=?", (slug,))
assert call("get_project_info", {"id": slug}).json["result"]["isError"]
with db() as d:
    assert d.execute("SELECT 1 FROM project_ids WHERE id=?", (slug,)).fetchone()
print(
    "PASS: MCP negotiation, discovery, resources/prompts, publication/preview, independent upload quotas, origin validation, no notifications writes, no owner tools, no URL reuse and no arbitrary resource fetching."
)
stop_workers()
os.unlink(os.environ["DATABASE"])
