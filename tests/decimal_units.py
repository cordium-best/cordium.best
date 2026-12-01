"""Decimal size controls round-trip exact existing byte limits."""

import os, tempfile, re

os.environ["DATABASE"] = tempfile.mktemp(suffix=".sqlite3")
from app import app, BASE, USER, PASSWORD, configured_limits, html_limit, storage_quota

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
response = client.get("/admin/settings")
assert "MiB" not in response.text and "GiB" not in response.text
assert 'value="10.48576"' in response.text and 'value="104.8576"' in response.text
values = {
    "csrf": csrf("/admin/settings"),
    "size_units": "decimal",
    "storage_amount": "10.73741824",
    "storage_unit": "GB",
    "html_amount": "10.48576",
    "upload_bytes_per_hour": "104.8576",
    "mcp_bytes_per_hour": "104.8576",
    "password": PASSWORD,
}
assert client.post("/admin/settings", data=values).status_code == 303
assert storage_quota() == 10737418240 and html_limit() == 10485760
assert configured_limits()["upload_bytes_per_hour"] == 104857600
values.update(
    csrf=csrf("/admin/settings"),
    storage_amount="10",
    html_amount="2",
    upload_bytes_per_hour="100",
    mcp_bytes_per_hour="100",
)
assert client.post("/admin/settings", data=values).status_code == 303
assert storage_quota() == 10000000000 and html_limit() == 2000000
assert configured_limits()["upload_bytes_per_hour"] == 100000000
for path in ["/", "/developers", "/policies"]:
    response = client.get(path)
    assert "MiB" not in response.text and "2.0 MB" in response.text
assert app.jinja_env.filters["filesize"](1000000) == "1.0 MB"
assert app.jinja_env.filters["filesize"](1000000000) == "1.0 GB"
print(
    "PASS: decimal MB/GB rendering, exact unchanged-limit round trip, actual decimal saves, docs and aggregate size formatting"
)
