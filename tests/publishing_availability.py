"""Persistent publishing admission controls do not interrupt accepted work."""

import os, tempfile, re, json, time, sqlite3
from datetime import datetime, timezone

os.environ["DATABASE"] = tempfile.mktemp(suffix=".sqlite3")
from app import app, db, BASE, USER, PASSWORD, save_project
from publishing_control import publishing_state, parse_control
from publication_queue import process_one

client = app.test_client()
response = client.get("/admin/login")
csrf = re.findall('name="csrf" value="([^"]+)', response.text)[-1]
assert (
    client.post(
        "/admin/login", data={"csrf": csrf, "username": USER, "password": PASSWORD}
    ).status_code
    == 303
)


def availability_token():
    text = client.get("/admin/settings").text.split('action="/admin/publishing"', 1)[1]
    return re.findall('name="csrf" value="([^"]+)', text)[0]


def change(mode, **values):
    data = {"csrf": availability_token(), "password": PASSWORD, "publishing_mode": mode}
    data.update(values)
    return client.post("/admin/publishing", data=data)


assert app.test_client().post("/admin/publishing", data={}).status_code == 401
assert (
    client.post(
        "/admin/publishing",
        data={"csrf": "wrong", "password": PASSWORD, "publishing_mode": "paused"},
    ).status_code
    == 403
)
assert change("paused", password="wrong").status_code == 403
assert change("scheduled", pause_start="bad").status_code == 400
assert change("paused", publishing_message="x" * 161).status_code == 400
response = client.post("/api/projects", json={"html": "<p>Accepted before pause</p>"})
assert response.status_code == 202
publication = response.json
with db() as connection:
    before = connection.execute("SELECT count(*) FROM limits").fetchone()[0]
assert (
    change("paused", publishing_message="<script>maintenance</script>").status_code
    == 303
)
response = client.post("/api/projects", json={"html": "<p>Blocked</p>"})
assert (
    response.status_code == 503 and response.json["error_code"] == "publishing_paused"
)
assert response.headers["Retry-After"] == "60"
assert response.headers["Access-Control-Allow-Origin"] == "*"
rpc = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "tools/call",
    "params": {"name": "publish_html", "arguments": {"html": "<p>Blocked</p>"}},
}
response = client.post(
    "/mcp", json=rpc, headers={"Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2025-11-25"}
)
assert response.status_code == 503 and response.json["result"]["isError"]
assert response.json["result"]["structuredContent"]["error_code"] == "publishing_paused"
with app.test_request_context("/api/projects"):
    response = save_project("<p>Race protection</p>")
    assert response[1] == 503
assert process_one(db)
assert client.get("/" + publication["id"]).data == b"<p>Accepted before pause</p>"
assert client.get("/api/publications/" + publication["id"]).status_code == 200
assert (
    client.delete(
        "/api/projects/" + publication["id"],
        headers={"Authorization": "Bearer " + publication["deletion_secret"]},
    ).status_code
    == 200
)
response = client.get("/status")
assert response.status_code == 200 and b"Publishing is paused" in response.data
assert b"<script>maintenance</script>" not in response.data
assert client.get("/status.json").json["publishing"]["paused"]
rpc["params"]["name"] = "get_cordium_info"
rpc["params"]["arguments"] = {}
response = client.post(
    "/mcp", json=rpc, headers={"Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2025-11-25"}
)
assert (
    response.status_code == 200
    and response.json["result"]["structuredContent"]["publishing"]["paused"]
)
# A new connection observes the saved pause; no process-local timer controls admission.
with sqlite3.connect(os.environ["DATABASE"]) as connection:
    assert (
        json.loads(
            connection.execute(
                "SELECT value FROM settings WHERE key='publishing_control'"
            ).fetchone()[0]
        )["mode"]
        == "paused"
    )
assert change("open").status_code == 303
assert client.post("/api/projects", json={"html": ""}).status_code == 400
now = int(time.time())
start = now + 60
end = now + 120
iso = lambda value: datetime.fromtimestamp(value, timezone.utc).isoformat()
assert (
    change("scheduled", pause_start_utc=iso(start), pause_end_utc=iso(end)).status_code
    == 303
)
with db() as connection:
    assert not publishing_state(connection, now=start - 1)["paused"]
    assert publishing_state(connection, now=start)["paused"]
    assert publishing_state(connection, now=end - 1)["retry_after_seconds"] == 1
    assert not publishing_state(connection, now=end)["paused"]
assert (
    parse_control(
        {"publishing_mode": "paused", "pause_end_utc": iso(now + 60)}, now=now
    )["end"]
    == now + 60
)
print(
    "PASS: authenticated manual pause/resume, scheduling boundaries, UTC timestamps, persisted state, REST/MCP/race admission, accepted jobs, deletion, escaped message and live availability metadata"
)
