"""Validated operator limits, shared by enforcement and published documentation."""

LIMIT_FIELDS = (
    {
        "key": "mcp_upload_attempts_per_hour",
        "kind": "mcp-uploads",
        "label": "MCP upload attempts per IP per hour",
        "default": 60,
        "minimum": 1,
        "maximum": 10000,
        "factor": 1,
        "unit": "attempts",
    },
    {
        "key": "upload_attempts_per_hour",
        "kind": "uploads",
        "label": "Upload attempts per IP per hour",
        "default": 60,
        "minimum": 1,
        "maximum": 10000,
        "factor": 1,
        "unit": "attempts",
    },
    {
        "key": "upload_bytes_per_hour",
        "kind": "upload-bytes",
        "label": "Upload request bodies per IP per hour",
        "default": 100 * 1048576,
        "minimum": 1,
        "maximum": 10240,
        "factor": 1048576,
        "unit": "MiB",
    },
    {
        "key": "mcp_requests_per_minute",
        "kind": "mcp-requests",
        "label": "MCP requests per IP per minute",
        "default": 180,
        "minimum": 1,
        "maximum": 10000,
        "factor": 1,
        "unit": "requests",
    },
    {
        "key": "mcp_bytes_per_hour",
        "kind": "mcp-transport-bytes",
        "label": "All MCP request bodies per IP per hour",
        "default": 100 * 1048576,
        "minimum": 1,
        "maximum": 10240,
        "factor": 1048576,
        "unit": "MiB",
    },
    {
        "key": "author_deletes_per_window",
        "kind": "author-delete",
        "label": "Author deletion attempts per IP per 15 minutes",
        "default": 30,
        "minimum": 1,
        "maximum": 1000,
        "factor": 1,
        "unit": "attempts",
    },
)
LIMIT_BY_KIND = {field["kind"]: field for field in LIMIT_FIELDS}


def read_limits(connection):
    defaults = {field["key"]: field["default"] for field in LIMIT_FIELDS}
    saved_keys = set()
    for row in connection.execute(
        "SELECT key,value FROM settings WHERE key LIKE 'rate_%'"
    ):
        key = row["key"][5:]
        if key in defaults:
            defaults[key] = int(row["value"])
            saved_keys.add(key)
    if "mcp_upload_attempts_per_hour" not in saved_keys:
        defaults["mcp_upload_attempts_per_hour"] = defaults["upload_attempts_per_hour"]
    for field in LIMIT_FIELDS:
        value = defaults[field["key"]]
        if (
            not field["minimum"] * field["factor"]
            <= value
            <= field["maximum"] * field["factor"]
        ):
            raise RuntimeError("Configured rate limit is outside its supported range")
    return defaults
