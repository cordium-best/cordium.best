"""Public health exposes aggregate statistics without operational secrets."""

import os
import tempfile
import time
from unittest.mock import patch

os.environ["DATABASE"] = tempfile.mktemp(suffix=".sqlite3")
from app import app, db

client = app.test_client()
with db() as connection:
    connection.execute(
        "INSERT INTO projects VALUES(?,?,?,?,?)",
        ("statuspage01", "Private title marker", "<p>hello</p>", 12, int(time.time())),
    )
    connection.execute("INSERT INTO project_line_counts VALUES(?,?)", ("statuspage01", 1234567))
response = client.get("/status")
assert response.status_code == 200
assert b"Total lines" in response.data and b">1,234,567<" in response.data
assert response.headers["Cache-Control"] == "no-store"
assert "Access-Control-Allow-Origin" not in response.headers
assert b"Live projects" in response.data and b"HTML storage used" in response.data
assert b"Current checks are passing" in response.data
for private in [
    b"Private title marker",
    b"statuspage01",
    b"GiB available",
    b"Free on disk",
    os.environ["ADMIN_USERNAME"].encode(),
    os.environ["ADMIN_PASSWORD"].encode(),
]:
    assert private not in response.data
with db() as connection:
    connection.execute(
        "INSERT INTO publication_jobs(id,title,html,bytes,deletion_hash,created,request_hash) VALUES(?,?,?,?,?,?,?)",
        (
            "queuedstatus",
            "queued",
            "hi",
            2,
            "verifier",
            time.time() - 90,
            "request-hash",
        ),
    )
response = client.get("/status")
assert response.status_code == 503 and response.is_json is False
assert b"Delayed" in response.data
import sqlite3

with patch("app.db", side_effect=sqlite3.OperationalError("PRIVATE DATABASE PATH")):
    response = client.get("/status")
assert response.status_code == 503
assert b"Unavailable" in response.data and b"PRIVATE DATABASE PATH" not in response.data
assert client.get("/admin").status_code == 303
assert client.get("/admin/metrics").status_code in (303, 401)
print(
    "PASS: public aggregate status, no capacity/owner/title/ID disclosure, uncached healthy/degraded responses, database failure and private admin access"
)

response = client.get("/status.json")
assert response.status_code == 503 and response.is_json
assert set(response.json) == {
    "statistics",
    "publishing",
    "database_ok",
    "queue_delayed",
    "healthy",
    "checked_at",
}
assert response.json["statistics"]["lines"] == 1234567
with db() as connection:
    connection.execute("DELETE FROM projects WHERE id=?", ("statuspage01",))
assert client.get("/status.json").json["statistics"]["lines"] == 0
assert response.headers["Cache-Control"] == "no-store"
assert "Access-Control-Allow-Origin" not in response.headers
assert b"status-refresh" not in client.get("/status").data
print("PASS: aggregate polling JSON, degraded status and no manual refresh button")
