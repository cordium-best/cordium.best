"""Branded browser errors keep status codes and API security boundaries."""

import os
import tempfile
from werkzeug.exceptions import HTTPException

os.environ["DATABASE"] = tempfile.mktemp(suffix=".sqlite3")
from app import app, application_error

@app.get("/test-failure")
def test_failure():
    raise RuntimeError("PRIVATE INTERNAL DETAIL")


app.config["PROPAGATE_EXCEPTIONS"] = False

client = app.test_client()
for path in ["/missing-page", "/not/a/real/path", "/static/missing.css"]:
    response = client.get(path)
    assert response.status_code == 404
    assert b"A little off the map." in response.data
    assert response.headers["Cache-Control"] == "no-store"
    assert "noindex" in response.headers["X-Robots-Tag"]
    assert "script-src 'self';" in response.headers["Content-Security-Policy"]
    assert b"support@cordium.best" in response.data
response = client.post("/developers")
assert response.status_code == 405 and "GET" in response.headers["Allow"]
assert b"That action is unavailable here." in response.data
response = client.get("/api/publications/bad")
assert response.status_code == 404 and response.is_json
assert "Access-Control-Allow-Credentials" not in response.headers
assert response.headers["Access-Control-Allow-Origin"] == "*"
response = client.get("/missing-%3Cscript%3E")
assert b"<script>" not in response.data
for code in [400, 401, 403, 404, 405, 413, 429, 500, 502, 503, 504, 507]:
    with app.test_request_context("/browser-error"):
        from werkzeug.exceptions import default_exceptions

        error = default_exceptions.get(code, HTTPException)(description="PRIVATE INTERNAL DETAIL")
        error.code = code
        response = application_error(error)
        assert response.status_code == code
        assert b"PRIVATE INTERNAL DETAIL" not in response.data
        assert str(code).encode() in response.data
        if code == 503:
            assert response.headers["Retry-After"] == "60"


response = client.get("/test-failure")
assert response.status_code == 500 and b"A small interruption." in response.data
assert b"PRIVATE INTERNAL DETAIL" not in response.data
print(
    "PASS: custom HTML errors, original status/Allow headers, private noindex responses, generic 500, no reflected details and JSON/CORS API errors"
)
