"""Usage totals: correct counts, owner only, no visitor details stored."""

import os, re, tempfile, time

os.environ["DATABASE"] = tempfile.mktemp(suffix=".sqlite3")
from app import app, db, USER, PASSWORD
from analytics import nice_ceiling
from support import start_workers

stop = start_workers(db, app)
c = app.test_client()
person = {"User-Agent": "Mozilla/5.0 PRIVATE-BROWSER-MARK", "X-Forwarded-For": "203.0.113.77"}


def totals():
    with db() as d:
        return dict(d.execute("SELECT metric,sum(count) FROM analytics_hours GROUP BY metric").fetchall())


def publish(title, **headers):
    r = c.post("/api/projects", json={"title": title, "html": "<h1>x</h1>"}, headers={**person, "Prefer": "wait=1", **headers})
    assert r.status_code == 201
    return r.json


assert c.get("/admin/analytics").status_code == 401
assert c.get("/admin/analytics.csv").status_code == 401
first = publish("<b>First</b>", **{"Sec-Fetch-Site": "same-origin", "Idempotency-Key": "a" * 20})
c.post("/api/projects", json={"title": "<b>First</b>", "html": "<h1>x</h1>"}, headers={"Idempotency-Key": "a" * 20, "Sec-Fetch-Site": "same-origin"})
second = publish("Second")
assert c.post("/publish", data={"title": "Form", "html": "<p>f</p>"}).status_code in (201, 202)
rpc = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "publish_html", "arguments": {"html": "<p>ai</p>"}}}
assert not c.post("/mcp", json=rpc, headers={"Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2025-11-25"}).json["result"]["isError"]
for _ in range(3):
    c.get("/" + first["id"], headers=person)
c.get("/" + second["id"], headers=person)
c.head("/" + second["id"], headers=person)
c.get("/" + second["id"], headers={"User-Agent": "Googlebot/2.1"})
c.get("/", headers=person)
c.get("/developers", headers=person)
c.get("/zzzzzzzzzzzz", headers=person)
c.post("/api/projects", json={"html": ""})
assert totals() == {
    "from_website": 2, "from_api": 1, "from_ai": 1, "opens": 4, "bot_opens": 1,
    "home": 1, "developers": 1, "not_found": 1, "refused": 1,
}, totals()

# Older pages, from before the queue, still belong in the history.
now = int(time.time())
with db() as d:
    d.execute("INSERT INTO projects VALUES('oldpage00001','Old','<p>o</p>',8,?)", (now - 10 * 86400,))
    dump = "\n".join(d.iterdump())
stored = "\n".join(line for line in dump.splitlines() if "analytics_" in line)
assert "PRIVATE-BROWSER-MARK" not in dump and "203.0.113.77" not in stored

page = c.get("/admin/login")
csrf = re.findall('name="csrf" value="([^"]+)', page.text)[-1]
assert c.post("/admin/login", data={"csrf": csrf, "username": USER, "password": PASSWORD}).status_code == 303
before = totals()
for days in (7, 30, 90, 365, 12345):
    for metric in ("published", "opens", "home", "deleted", "nonsense"):
        r = c.get(f"/admin/analytics?days={days}&show={metric}")
        assert r.status_code == 200 and "style=" not in r.text
        assert "font-src 'self'" in r.headers["Content-Security-Policy"] and r.headers["Cache-Control"] == "no-store"
assert totals() == before, "looking at analytics is not counted"
week = c.get("/admin/analytics").text
assert "4 pages published in the last 7 days" in week
assert "5 pages published in the last 30 days" in c.get("/admin/analytics?days=30").text
assert "&lt;b&gt;First&lt;/b&gt;" in week and "<b>First</b>" not in week
assert week.index("First&lt;") < week.index(">Second<"), "most opened first"
rows = c.get("/admin/analytics.csv?days=30")
assert rows.mimetype == "text/csv" and len(rows.text.strip().splitlines()) == 31
assert rows.text.strip().splitlines()[-1].split(",")[1:5] == ["4", "4", "1", "0"]

assert c.delete("/api/projects/" + first["id"], headers={"Authorization": "Bearer " + first["deletion_secret"]}).status_code == 200
with db() as d:
    assert not d.execute("SELECT 1 FROM analytics_pages WHERE id=?", (first["id"],)).fetchone()
week = c.get("/admin/analytics?show=deleted").text
assert "First" not in week and "4 pages published" in week, "a deleted page still counts as published"
for value in (0, 1, 2, 3, 9, 10, 11, 47, 99, 136, 1000, 54321):
    top = nice_ceiling(value)
    assert top >= value and top % 2 == 0 and top <= max(2, value * 2.5), (value, top)

# Old totals are removed.
with db() as d:
    d.execute("INSERT INTO analytics_hours VALUES(?,'opens',9)", (now // 3600 - 366 * 24,))
    d.execute("INSERT INTO analytics_pages VALUES(?,'oldpage00001',9)", (now // 86400 - 366,))
c.get("/", headers=person)
with db() as d:
    assert not d.execute("SELECT 1 FROM analytics_hours WHERE count=9").fetchone()
    assert not d.execute("SELECT 1 FROM analytics_pages WHERE opens=9").fetchone()
stop()
os.unlink(os.environ["DATABASE"])
print("PASS: usage totals, sources, bots apart, replays once, owner only, nothing about visitors stored, deletion, one-year limit and CSV")
