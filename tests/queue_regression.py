"""Publication, quotas, crash recovery and authorization on an isolated database."""

import concurrent.futures
import hashlib
import io
import os
import pathlib
import re
import secrets
import sqlite3
import subprocess
import sys
import tempfile
import time

os.environ["DATABASE"] = tempfile.mktemp(suffix=".sqlite3")
os.environ["TRUST_CLOUDFLARE"] = "true"
from app import app, db, KEY, BASE, USER, PASSWORD
from publication_queue import process_one

app.config["TESTING"] = True
from flask import request


@app.before_request
def verify_durable_write_mode():
    if request.method in ("POST", "DELETE"):
        with db() as connection:
            assert connection.execute("PRAGMA synchronous").fetchone()[0] == 2


with app.test_request_context("/"):
    with db() as first_connection:
        assert first_connection.execute("PRAGMA synchronous").fetchone()[0] == 2
    with db() as reused_connection:
        assert reused_connection is first_connection
with db() as worker_connection:
    assert worker_connection.execute("PRAGMA synchronous").fetchone()[0] == 2
print(
    "PASS: per-request connection reuse; publication, quota, admin and worker writes retain FULL synchronization"
)

client = app.test_client()
headers = {
    "Accept": "application/json, text/event-stream",
    "MCP-Protocol-Version": "2025-11-25",
}


def rpc(name, arguments=None, address="203.0.113.10"):
    return client.post(
        "/mcp",
        headers={**headers, "CF-Connecting-IP": address},
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments or {}},
        },
    )


def upload(index):
    started = time.monotonic()
    with app.test_client() as request_client:
        response = request_client.post(
            "/api/projects",
            data=f"<h1>Concurrent {index}</h1>",
            content_type="text/html",
            headers={"CF-Connecting-IP": "203.0.113.1"},
        )
        assert response.status_code == 202, response.status_code
        return response.json, time.monotonic() - started


with concurrent.futures.ThreadPoolExecutor(max_workers=50) as executor:
    uploads = list(executor.map(upload, range(50)))
durations = sorted(duration for _, duration in uploads)
assert len({publication["id"] for publication, _ in uploads}) == 50
assert durations[47] < 1, round(durations[47], 3)
print(
    "PASS: 50 concurrent uploads durably queued; no busy 503; p95 acceptance seconds:",
    round(durations[47], 3),
)
for _ in range(10):
    assert (
        client.post(
            "/api/projects",
            json={"html": ""},
            headers={"CF-Connecting-IP": "203.0.113.1"},
        ).status_code
        == 400
    )
response = client.post(
    "/api/projects", json={"html": "61st"}, headers={"CF-Connecting-IP": "203.0.113.1"}
)
assert response.status_code == 429 and 1 <= int(response.headers["Retry-After"]) <= 3600
with db() as connection:
    assert (
        connection.execute(
            "SELECT count(*) FROM publication_jobs WHERE state='queued'"
        ).fetchone()[0]
        == 50
    )

# Kill a real process_one transaction after its project insert but before acknowledgement.
marker = tempfile.mktemp()
crash_program = """
import os,time
from contextlib import contextmanager
from app import db
from publication_queue import process_one
class InterruptedConnection:
    def __init__(self, connection): self.connection=connection
    def execute(self, sql, values=()):
        result=self.connection.execute(sql, values)
        if sql.startswith('INSERT INTO projects'):
            open(os.environ['CRASH_MARKER'],'w').close()
            time.sleep(30)
        return result
@contextmanager
def interrupted_database():
    with db() as connection: yield InterruptedConnection(connection)
process_one(interrupted_database)
"""
process = subprocess.Popen(
    [sys.executable, "-c", crash_program],
    env={**os.environ, "CRASH_MARKER": marker},
    stdout=subprocess.DEVNULL,
    stderr=subprocess.DEVNULL,
)
try:
    deadline = time.monotonic() + 10
    while not pathlib.Path(marker).exists() and time.monotonic() < deadline:
        time.sleep(0.02)
    assert pathlib.Path(marker).exists()
finally:
    process.kill()
    process.wait()
with db() as connection:
    assert connection.execute("SELECT count(*) FROM projects").fetchone()[0] == 0
    assert (
        connection.execute(
            "SELECT count(*) FROM publication_jobs WHERE state='queued'"
        ).fetchone()[0]
        == 50
    )
subprocess.run(
    [
        sys.executable,
        "-c",
        'from app import db;\nwith db() as c: assert c.execute("select count(*) from publication_jobs").fetchone()[0]==50',
    ],
    check=True,
)
workers = [
    subprocess.Popen(
        [sys.executable, "worker.py"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    for _ in range(4)
]
try:
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        with db() as connection:
            if connection.execute("SELECT count(*) FROM projects").fetchone()[0] == 50:
                break
        time.sleep(0.02)
    with db() as connection:
        assert connection.execute("SELECT count(*) FROM projects").fetchone()[0] == 50
        assert (
            connection.execute(
                "SELECT count(*) FROM publication_jobs WHERE state='published' AND html IS NULL"
            ).fetchone()[0]
            == 50
        )
        assert (
            connection.execute("SELECT count(*) FROM project_ids").fetchone()[0] == 50
        )
finally:
    for worker in workers:
        worker.terminate()
    for worker in workers:
        worker.wait(timeout=10)
print(
    "PASS: app reimport and SIGKILL during worker transaction; four independent workers recovered all 50 jobs without lost or duplicated publications"
)

publication = uploads[0][0]
secret = publication["deletion_secret"]
project_id = publication["id"]
response = client.get("/" + project_id)
assert response.status_code == 200
policy = response.headers["Content-Security-Policy"]
assert (
    "sandbox allow-scripts allow-forms;" in policy
    and "allow-same-origin" not in policy
    and "form-action 'none'" in policy
)
assert "s-maxage=300" in response.headers["Cache-Control"]
conditional = client.get(
    "/" + project_id, headers={"If-None-Match": response.headers["ETag"]}
)
assert conditional.status_code == 304
assert conditional.headers["Content-Security-Policy"] == policy
with db() as connection:
    before_bytes = connection.execute(
        "SELECT sum(bytes) FROM origin_metrics WHERE path=?", ("/" + project_id,)
    ).fetchone()[0]
head = client.head("/" + project_id)
not_modified = client.get(
    "/" + project_id, headers={"If-None-Match": response.headers["ETag"]}
)
assert head.data == not_modified.data == b""
with db() as connection:
    assert (
        connection.execute(
            "SELECT sum(bytes) FROM origin_metrics WHERE path=?", ("/" + project_id,)
        ).fetchone()[0]
        == before_bytes
    )

for authorization in (None, "Bearer " + secrets.token_urlsafe(32)):
    response = client.delete(
        "/api/projects/" + project_id,
        headers={"Authorization": authorization} if authorization else {},
    )
    assert response.status_code == 403
with db() as connection:
    verifier = connection.execute(
        "SELECT deletion_hash FROM project_authors WHERE id=?", (project_id,)
    ).fetchone()[0]
    assert verifier == hashlib.sha256(secret.encode()).hexdigest()
    assert secret.encode() not in pathlib.Path(os.environ["DATABASE"]).read_bytes()
assert (
    client.delete(
        "/api/projects/" + project_id, headers={"Authorization": "Bearer " + secret}
    ).status_code
    == 200
)
assert (
    client.delete(
        "/api/projects/" + project_id, headers={"Authorization": "Bearer " + secret}
    ).status_code
    == 200
)
assert client.get("/" + project_id).status_code == 404
with db() as connection:
    assert connection.execute(
        "SELECT 1 FROM project_ids WHERE id=?", (project_id,)
    ).fetchone()
    try:
        connection.execute(
            "INSERT INTO projects VALUES(?,?,?,?,?)", (project_id, "Reuse", "No", 2, 1)
        )
        raise AssertionError("Deleted ID reused")
    except sqlite3.IntegrityError:
        pass
    connection.execute(
        "INSERT INTO projects VALUES(?,?,?,?,?)",
        ("legacypage01", "Legacy", "<p>Original</p>", 15, 1),
    )
assert (
    client.delete(
        "/api/projects/legacypage01", headers={"Authorization": "Bearer " + secret}
    ).status_code
    == 403
)
assert client.get("/legacypage01").data == b"<p>Original</p>"
assert (
    "deletion_secret" not in client.get("/api/publications/" + publication["id"]).json
)
print(
    "PASS: sandbox/form CSP, verifier-only storage, missing/wrong/correct deletion secrets, repeated deletion, reserved IDs and legacy preservation"
)

for index in range(60):
    response = client.post(
        "/api/projects", json={"html": ""}, headers={"CF-Connecting-IP": "203.0.113.10"}
    )
    assert response.status_code == 400
for _ in range(60):
    response = rpc("publish_html", {"html": ""})
    assert response.status_code == 200 and response.json["result"]["isError"]
response = rpc("publish_html", {"html": "61st"})
assert response.status_code == 429 and int(response.headers["Retry-After"]) > 0
assert (
    client.post(
        "/api/projects",
        json={"html": "62nd"},
        headers={"CF-Connecting-IP": "203.0.113.10"},
    ).status_code
    == 429
)
print(
    "PASS: 61st attempt returns 429 with Retry-After independently for REST and MCP; invalid attempts count"
)

bucket = int(time.time()) // 3600
byte_key = (
    __import__("hmac")
    .new(KEY.encode(), f"upload-bytes:203.0.113.11:{bucket}".encode(), hashlib.sha256)
    .hexdigest()
)
with db() as connection:
    connection.execute(
        "INSERT INTO limits VALUES(?,?,?)",
        (byte_key, 100 * 1048576 - 1, (bucket + 1) * 3600),
    )
assert (
    client.post(
        "/api/projects",
        data="xx",
        content_type="text/html",
        headers={"CF-Connecting-IP": "203.0.113.11"},
    ).status_code
    == 429
)
day = int(time.time()) // 86400
with db() as connection:
    from app import storage_quota

    connection.execute(
        "UPDATE write_budgets SET bytes=? WHERE bucket=?", (storage_quota(), day)
    )
assert (
    client.post(
        "/api/projects",
        json={"html": "daily budget"},
        headers={"CF-Connecting-IP": "203.0.113.12"},
    ).status_code
    == 429
)
with db() as connection:
    connection.execute("UPDATE write_budgets SET bytes=0 WHERE bucket=?", (day,))
    used = connection.execute("SELECT sum(bytes) FROM projects").fetchone()[0]
    connection.execute(
        "INSERT INTO settings VALUES('max_storage_bytes',?)", (str(used + 1),)
    )
assert (
    client.post(
        "/api/projects",
        json={"html": "too much"},
        headers={"CF-Connecting-IP": "203.0.113.13"},
    ).status_code
    == 507
)
with db() as connection:
    connection.execute("DELETE FROM settings WHERE key='max_storage_bytes'")
print(
    "PASS: per-IP transport byte budget, global daily write ceiling and explicit storage-full 507"
)

idempotency = secrets.token_hex(16)
request_headers = {"CF-Connecting-IP": "203.0.113.14", "Idempotency-Key": idempotency}
first = client.post(
    "/api/projects", json={"html": "<p>Idempotent</p>"}, headers=request_headers
)
second = client.post(
    "/api/projects", json={"html": "<p>Idempotent</p>"}, headers=request_headers
)
assert first.status_code == second.status_code == 202
assert first.json["id"] == second.json["id"] and "deletion_secret" not in second.json
assert (
    client.post(
        "/api/projects", json={"html": "changed"}, headers=request_headers
    ).status_code
    == 409
)
assert (
    client.delete(
        "/api/projects/" + first.json["id"],
        headers={"Authorization": "Bearer " + first.json["deletion_secret"]},
    ).status_code
    == 200
)
assert not process_one(db)
print(
    "PASS: idempotent retries, mismatched retry rejection, one-time secret and queued cancellation"
)

for version in ("2025-03-26", "2025-06-18", "2025-11-25"):
    protocol_headers = {
        **headers,
        "MCP-Protocol-Version": version,
        "CF-Connecting-IP": "203.0.113.15",
    }

    def protocol(method, params=None):
        return client.post(
            "/mcp",
            headers=protocol_headers,
            json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
        )

    assert (
        protocol("initialize", {"protocolVersion": version}).json["result"][
            "protocolVersion"
        ]
        == version
    )
    names = {tool["name"] for tool in protocol("tools/list").json["result"]["tools"]}
    assert {
        "publish_html",
        "get_project_info",
        "get_cordium_info",
        "get_publication_status",
        "delete_project",
    } <= names
    assert protocol("prompts/get", {"name": "publish_preview"}).status_code == 200
    response = protocol(
        "tools/call",
        {"name": "publish_html", "arguments": {"html": "<h1>Protocol check</h1>"}},
    )
    content = __import__("json").loads(response.json["result"]["content"][0]["text"])
    assert content["state"] == "queued"
    assert process_one(db)
    assert (
        protocol(
            "tools/call",
            {"name": "get_project_info", "arguments": {"id": content["id"]}},
        ).status_code
        == 200
    )
    response = protocol(
        "tools/call",
        {
            "name": "delete_project",
            "arguments": {
                "id": content["id"],
                "deletion_secret": content["deletion_secret"],
            },
        },
    )
    assert not response.json["result"]["isError"]
print(
    "PASS: all three advertised MCP revisions, required tools/prompt, queued publication and authorized MCP deletion"
)

for path in ("/", "/developers", "/policies", "/remove"):
    response = client.get(path)
    assert response.status_code == 200
    assert "script-src 'self';" in response.headers["Content-Security-Policy"]
    assert not re.search(r"<script(?![^>]*src=)", response.text)
    assert not re.search(r"\son\w+=", response.text)
    assert response.headers.get("Set-Cookie") is None
assert (
    client.options(
        "/api/projects", headers={"Origin": "https://client.example"}
    ).headers["Access-Control-Allow-Origin"]
    == "*"
)
assert (
    client.options("/api/projects/" + project_id).headers["Access-Control-Allow-Origin"]
    == "*"
)
assert client.get("/admin/metrics").status_code == 401
response = client.get("/admin/login")
csrf = re.findall(r'name="csrf" value="([^"]+)"', response.text)[-1]
assert (
    client.post(
        "/admin/login", data={"username": USER, "password": PASSWORD, "csrf": csrf}
    ).status_code
    == 303
)
metrics = client.get("/admin/metrics")
assert metrics.status_code == 200 and metrics.json["projects"] >= 49
assert client.get("/admin/observability").status_code == 200
assert "Access-Control-Allow-Origin" not in metrics.headers
assert "'unsafe-inline'" not in metrics.headers["Content-Security-Policy"]
assert client.get("/.well-known/security.txt").status_code == 200
assert client.get("/openapi.json").json["paths"]["/api/projects/{id}"]["delete"]
print(
    "PASS: application script CSP, CORS separation, authenticated operator dashboard/metrics and published documentation"
)
