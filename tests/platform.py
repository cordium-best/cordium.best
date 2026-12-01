import os, tempfile, json, gzip, io, xml.etree.ElementTree as ET, re

os.environ["DATABASE"] = tempfile.mktemp(suffix=".sqlite3")
from app import app, db
from support import start_workers

stop_workers = start_workers(db, app)
c = app.test_client()
r = c.get("/")
html = r.text
assert r.status_code == 200 and "<head>" in html and "</html>" in html
assert 'name="html"' in html and 'action="/publish"' in html
assert html.count('rel="canonical"') == 1 and html.count('name="description"') == 1
assert not re.search(r"<script(?![^>]*src=)", html)
compressed = c.get("/", headers={"Accept-Encoding": "gzip"})
assert (
    compressed.headers["Content-Encoding"] == "gzip"
    and gzip.decompress(compressed.data).decode() == html
)
assert (
    c.get("/", headers={"Accept-Encoding": "gzip;q=0"}).headers.get("Content-Encoding")
    is None
)
for path in ("/developers", "/policies"):
    r = c.get(path)
    assert r.status_code == 200 and f'{path}">' in r.text
assert c.get("/robots.txt").text.count("Disallow:") == 2
root = ET.fromstring(c.get("/sitemap.xml").data)
assert len(root) == 3
assert "/openapi.json" in c.get("/llms.txt").text
spec = c.get("/openapi.json").json
assert spec["openapi"] == "3.1.0" and "post" in spec["paths"]["/api/projects"]
assert (
    c.options("/api/projects", headers={"Origin": "https://example.com"}).headers[
        "Access-Control-Allow-Origin"
    ]
    == "*"
)
assert (
    c.post("/api/projects", data="{", content_type="application/json").status_code
    == 400
)
assert c.post("/api/projects", data="{", content_type="application/json").is_json
for data in (
    {"title": "No JS", "html": "<h1>Plain form</h1>"},
    {"title": "No JS file", "file": (io.BytesIO(b"<h1>File form</h1>"), "page.html")},
):
    r = c.post("/publish", data=data, content_type="multipart/form-data")
    assert r.status_code == 201
    assert "Save your private deletion secret" in r.text
assert c.post("/publish", data={"html": ""}).status_code == 400
for path in ("/admin", "/healthz", "/missing"):
    assert c.get(path).headers["X-Robots-Tag"] == "noindex, nofollow"
assert c.get("/static/site.min.css").headers["Cache-Control"] == "public, max-age=86400"
with db() as d:
    assert d.execute("select count(*) from projects").fetchone()[0] == 2
stop_workers()
os.unlink(os.environ["DATABASE"])
print(
    "PASS: metadata, external-script CSP, compression negotiation, sitemap, robots, AI docs, OpenAPI, CORS, errors, no-JS uploads, private/error indexing and asset caching."
)
print("Homepage bytes:", len(html.encode()), "gzip:", len(compressed.data))
