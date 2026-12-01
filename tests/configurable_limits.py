"""Operator limits are validated, durable, shared and truthfully advertised."""

import os
import tempfile
import re
import json
import io
from unittest.mock import patch, mock_open

os.environ["DATABASE"] = tempfile.mktemp(suffix=".sqlite3")
os.environ["TRUST_CLOUDFLARE"] = "true"
from app import app, db, USER, PASSWORD, configured_limits
from cache_invalidation import purge_pending

client = app.test_client()


def csrf(path):
    return re.findall('name="csrf" value="([^"]+)', client.get(path).text)[-1]


assert (
    client.post(
        "/admin/login",
        data={"csrf": csrf("/admin/login"), "username": USER, "password": PASSWORD},
    ).status_code
    == 303
)


def save(**changes):
    values = {
        "csrf": csrf("/admin/settings"),
        "storage_amount": "10",
        "storage_unit": "GiB",
        "html_amount": "10",
        "password": PASSWORD,
    }
    values.update(changes)
    return client.post("/admin/settings", data=values)


assert save(upload_attempts_per_hour="2", password="incorrect").status_code == 403
assert configured_limits()["upload_attempts_per_hour"] == 60
assert save(upload_attempts_per_hour="0").status_code == 400
assert (
    save(
        upload_attempts_per_hour="2",
        mcp_upload_attempts_per_hour="1",
        upload_bytes_per_hour="1",
        mcp_requests_per_minute="2",
        mcp_bytes_per_hour="1",
        author_deletes_per_window="1",
    ).status_code
    == 303
)
assert configured_limits()["upload_attempts_per_hour"] == 2
assert configured_limits()["upload_bytes_per_hour"] == 1048576
headers = {"CF-Connecting-IP": "198.51.100.21"}
assert (
    client.post("/api/projects", json={"html": ""}, headers=headers).status_code == 400
)
rpc = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "tools/call",
    "params": {"name": "publish_html", "arguments": {"html": ""}},
}
response = client.post(
    "/mcp",
    json=rpc,
    headers={**headers, "Accept": "application/json, text/event-stream"},
)
assert response.status_code == 200 and response.json["result"]["isError"]
response = client.post("/api/projects", json={"html": ""}, headers=headers)
assert response.status_code == 400
assert (
    client.post(
        "/mcp",
        json=rpc,
        headers={**headers, "Accept": "application/json, text/event-stream"},
    ).status_code
    == 429
)
response = client.post("/api/projects", json={"html": ""}, headers=headers)
assert response.status_code == 429 and int(response.headers["Retry-After"]) > 0
assert save(upload_attempts_per_hour="1").status_code == 303
assert (
    client.post("/api/projects", json={"html": ""}, headers=headers).status_code == 429
)
assert save(upload_attempts_per_hour="10").status_code == 303
assert (
    client.post("/api/projects", json={"html": ""}, headers=headers).status_code == 400
)
for path in ["/", "/developers", "/policies", "/llms.txt", "/openapi.json"]:
    text = client.get(path).text
    assert (
        "10 attempts" in text
        or "10 upload attempts" in text
        or "10 website" in text
        or "Website/REST: 10" in text
    )
assert (
    client.post(
        "/api/projects",
        data=b"x" * (1048576 + 1),
        content_type="text/html",
        headers={"CF-Connecting-IP": "198.51.100.22"},
    ).status_code
    == 429
)
ping = {"jsonrpc": "2.0", "id": 2, "method": "ping"}
for _ in range(2):
    assert (
        client.post(
            "/mcp",
            json=ping,
            headers={
                "CF-Connecting-IP": "198.51.100.23",
                "Accept": "application/json, text/event-stream",
            },
        ).status_code
        == 200
    )
assert (
    client.post(
        "/mcp",
        json=ping,
        headers={
            "CF-Connecting-IP": "198.51.100.23",
            "Accept": "application/json, text/event-stream",
        },
    ).status_code
    == 429
)
assert (
    client.post(
        "/mcp",
        data=b" " * (1048576 + 1),
        content_type="application/json",
        headers={
            "CF-Connecting-IP": "198.51.100.24",
            "Accept": "application/json, text/event-stream",
        },
    ).status_code
    == 429
)
for expected in (403, 429):
    assert (
        client.delete(
            "/api/projects/abcdefgh1234", headers={"CF-Connecting-IP": "198.51.100.25"}
        ).status_code
        == expected
    )
with db() as connection:
    assert (
        connection.execute(
            "SELECT count(*) FROM cache_purges WHERE id='@settings' AND completed IS NULL"
        ).fetchone()[0]
        == 1
    )
with patch("cache_invalidation.os.path.isfile", return_value=True), patch(
    "builtins.open", mock_open(read_data="test-only")
), patch(
    "cache_invalidation.urllib.request.urlopen",
    return_value=io.BytesIO(b'{"success":true}'),
) as purge:
    assert purge_pending(db, "https://cordium.best")
    assert json.loads(purge.call_args.args[0].data)["prefixes"] == ["cordium.best/"]
with db() as connection:
    assert (
        connection.execute(
            "SELECT completed FROM cache_purges WHERE id='@settings'"
        ).fetchone()[0]
        is not None
    )
print(
    "PASS: password/validation, independent configurable REST/MCP quotas, counter preservation, byte/MCP/deletion limits, current docs and durable root-host cache invalidation"
)

# Carry the old shared counter into the MCP counter during the cutover hour.
import hashlib, hmac, time
from app import KEY
bucket = int(time.time()) // 3600
legacy_ip = '198.51.100.26'
legacy_key = hmac.new(KEY.encode(), f'uploads:{legacy_ip}:{bucket}'.encode(), hashlib.sha256).hexdigest()
with db() as connection:
    connection.execute('INSERT INTO limits VALUES(?,?,?)', (legacy_key, 1, (bucket+1)*3600))
response = client.post('/mcp', json=rpc, headers={'CF-Connecting-IP':legacy_ip,'Accept':'application/json, text/event-stream'})
assert response.status_code == 429
assert client.post('/api/projects',json={'html':''},headers={'CF-Connecting-IP':legacy_ip}).status_code == 400
assert configured_limits()['mcp_upload_attempts_per_hour'] == 1
print('PASS: separate saved MCP allowance and conservative current-hour counter migration')
