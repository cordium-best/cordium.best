"""Simple usage totals for the administrator. Counts only: no visitors are identified."""

import csv
import io
import re
import time
from datetime import datetime, timezone

from flask import Response, abort, g, render_template, request

HOUR = 3600
DAY = 86400
KEEP_DAYS = 365
PERIODS = {7: "7 days", 30: "30 days", 90: "90 days", 365: "1 year"}
METRICS = {
    "published": ("Pages published", "page", "pages"),
    "opens": ("Page opens", "open", "opens"),
    "home": ("Home page visits", "visit", "visits"),
    "deleted": ("Pages deleted", "page", "pages"),
}
SOURCES = (
    ("from_website", "Website"),
    ("from_api", "API or terminal"),
    ("from_ai", "AI assistants (MCP)"),
)
# The browser name is only compared here. It is never stored.
BOTS = re.compile(
    r"bot|crawl|spider|slurp|preview|facebookexternalhit|curl|wget|python|headless|monitor|^$",
    re.I,
)


def nice_ceiling(value):
    """The next round number that splits evenly into two grid lines."""
    if value <= 2:
        return 2
    size = 10 ** (len(str(value)) - 1)
    for step in (1, 2, 4, 6, 8, 10):
        if step * size >= value and step * size % 2 == 0:
            return step * size
    return 20 * size


def initialize_analytics(app, database):
    with database() as connection:
        connection.executescript("""
            CREATE TABLE IF NOT EXISTS analytics_hours (
                hour INTEGER NOT NULL, metric TEXT NOT NULL, count INTEGER NOT NULL,
                PRIMARY KEY(hour, metric)
            ) WITHOUT ROWID;
            CREATE TABLE IF NOT EXISTS analytics_pages (
                day INTEGER NOT NULL, id TEXT NOT NULL, opens INTEGER NOT NULL,
                PRIMARY KEY(day, id)
            ) WITHOUT ROWID;
            CREATE INDEX IF NOT EXISTS analytics_pages_id ON analytics_pages(id);
            CREATE TRIGGER IF NOT EXISTS analytics_pages_delete AFTER DELETE ON projects
                BEGIN DELETE FROM analytics_pages WHERE id=OLD.id; END;
        """)
        connection.execute(
            "INSERT OR IGNORE INTO settings(key,value) VALUES('analytics_since',?)",
            (str(int(time.time())),),
        )

    def record(response):
        path, status = request.path, response.status_code
        if path.startswith(("/admin", "/static")) or path == "/healthz":
            return
        metrics, page = [], None
        if request.method == "GET" and status in (200, 304):
            bot = bool(BOTS.search(request.headers.get("User-Agent", "")))
            if re.fullmatch("/[a-z0-9]{12}", path):
                metrics.append("bot_opens" if bot else "opens")
                page = None if bot else path[1:]
            elif path == "/" and not bot:
                metrics.append("home")
            elif path == "/developers" and not bot:
                metrics.append("developers")
        if getattr(g, "new_publication", False):
            website = path == "/publish" or (
                request.headers.get("Sec-Fetch-Site") == "same-origin"
            )
            metrics.append(
                "from_ai"
                if path.rstrip("/") == "/mcp"
                else "from_website" if website else "from_api"
            )
        elif path.rstrip("/") in ("/api/projects", "/publish") and status >= 400:
            metrics.append("refused")
        if status == 404:
            metrics.append("not_found")
        if status >= 500:
            metrics.append("server_errors")
        if not metrics:
            return
        now = int(time.time())
        with database() as connection:
            connection.execute("PRAGMA synchronous=NORMAL")
            connection.executemany(
                "INSERT INTO analytics_hours VALUES(?,?,1) ON CONFLICT(hour,metric) DO UPDATE SET count=count+1",
                [(now // HOUR, metric) for metric in metrics],
            )
            if page:
                connection.execute(
                    "INSERT INTO analytics_pages VALUES(?,?,1) ON CONFLICT(day,id) DO UPDATE SET opens=opens+1",
                    (now // DAY, page),
                )
            connection.execute(
                "DELETE FROM analytics_hours WHERE hour<?", (now // HOUR - KEEP_DAYS * 24,)
            )
            connection.execute(
                "DELETE FROM analytics_pages WHERE day<?", (now // DAY - KEEP_DAYS,)
            )

    def hourly(connection, first_hour):
        """{metric: {hour: count}}. Publishing and deleting use the permanent records."""
        result = {}
        for hour, metric, count in connection.execute(
            "SELECT hour,metric,count FROM analytics_hours WHERE hour>=?", (first_hour,)
        ):
            result.setdefault(metric, {})[hour] = count
        start = first_hour * HOUR
        published = result["published"] = {}
        for query in (
            "SELECT CAST(created AS INTEGER)/3600,count(*) FROM publication_jobs WHERE created>=? AND completed IS NOT NULL GROUP BY 1",
            # Pages from before the queue existed.
            "SELECT p.created/3600,count(*) FROM projects p WHERE p.created>=? AND NOT EXISTS(SELECT 1 FROM publication_jobs j WHERE j.id=p.id) GROUP BY 1",
        ):
            for hour, count in connection.execute(query, (start,)):
                published[hour] = published.get(hour, 0) + count
        result["deleted"] = dict(
            connection.execute(
                "SELECT CAST(created AS INTEGER)/3600,count(*) FROM cache_purges WHERE created>=? AND id NOT LIKE '@%' GROUP BY 1",
                (start,),
            ).fetchall()
        )
        return result

    def report(days, metric):
        now = int(time.time())
        today = now // DAY
        first_day = today - days + 1
        first_hour = first_day * 24
        shift = days * 24
        with database() as connection:
            series = hourly(connection, first_hour - shift)
            since = int(
                connection.execute(
                    "SELECT value FROM settings WHERE key='analytics_since'"
                ).fetchone()[0]
            )
            top = [
                dict(row)
                for row in connection.execute(
                    "SELECT a.id,p.title,sum(a.opens) AS opens FROM analytics_pages a JOIN projects p ON p.id=a.id WHERE a.day>=? GROUP BY a.id ORDER BY opens DESC,a.id LIMIT 10",
                    (first_day,),
                )
            ]
            size = connection.execute(
                "SELECT avg(bytes),max(bytes) FROM publication_jobs WHERE created>=? AND completed IS NOT NULL",
                (first_day * DAY,),
            ).fetchone()
        this_hour = now // HOUR

        def total(name, first=first_hour, last=this_hour):
            return sum(
                count
                for hour, count in series.get(name, {}).items()
                if first <= hour <= last
            )

        cards = []
        for name, (label, one, many) in METRICS.items():
            counted_since = since if name in ("opens", "home") else 0
            value = total(name)
            before = total(name, first_hour - shift, this_hour - shift)
            if counted_since > (first_hour - shift) * HOUR:
                note = "Counted since " + datetime.fromtimestamp(
                    counted_since, timezone.utc
                ).strftime("%d %b").lstrip("0")
            elif not before:
                note = "None in the period before"
            else:
                change = round((value - before) * 100 / before)
                note = (
                    "Same as the period before"
                    if not change
                    else f"{abs(change)}% {'more' if change > 0 else 'fewer'} than before"
                )
            cards.append({"key": name, "label": label, "value": value, "note": note})

        weekly = days > 31
        width = 7 if weekly else 1
        bars, end = [], today
        while end >= first_day:
            start = max(first_day, end - width + 1)
            name = lambda day: datetime.fromtimestamp(day * DAY, timezone.utc)
            label = name(start).strftime("%a %d %b") if start == end else (
                name(start).strftime("%d %b") + " to " + name(end).strftime("%d %b")
            )
            bars.append(
                {
                    "label": label,
                    "short": name(start).strftime("%d %b").lstrip("0"),
                    "value": total(metric, start * 24, end * 24 + 23),
                }
            )
            end = start - 1
        bars.reverse()
        ceiling = nice_ceiling(max(bar["value"] for bar in bars))
        # A small value still gets a visible bar.
        height = lambda value, top: max(1, round(value * 100 / top)) if value else 0
        for bar in bars:
            bar["height"] = height(bar["value"], ceiling)

        sources = [
            {"label": label, "value": total(name)} for name, label in SOURCES
        ]
        source_total = sum(item["value"] for item in sources)
        for item in sources:
            item["percent"] = height(item["value"], source_total or 1)
        clock = [0] * 24
        for hour, count in series.get(metric, {}).items():
            if hour >= first_hour:
                clock[hour % 24] += count
        busiest = max(clock)
        return {
            "days": days,
            "metric": metric,
            "cards": cards,
            "bars": bars,
            "weekly": weekly,
            "ceiling": ceiling,
            "top": top,
            "sources": sources,
            "source_total": source_total,
            "since": datetime.fromtimestamp(since, timezone.utc).strftime("%d %B %Y").lstrip("0"),
            "clock": [
                {"hour": hour, "value": count, "height": height(count, busiest or 1)}
                for hour, count in enumerate(clock)
            ],
            "busiest": clock.index(busiest) if busiest else None,
            "details": {
                "average_bytes": round(size[0] or 0),
                "largest_bytes": size[1] or 0,
                "developers": total("developers"),
                "bot_opens": total("bot_opens"),
                "refused": total("refused"),
                "not_found": total("not_found"),
                "server_errors": total("server_errors"),
            },
        }

    def owner_only():
        if not getattr(g, "owner", None):
            abort(401)

    def chosen_days():
        days = request.args.get("days", 7, type=int)
        return days if days in PERIODS else 7

    @app.get("/admin/analytics")
    def analytics():
        owner_only()
        metric = request.args.get("show", "published")
        metric = metric if metric in METRICS else "published"
        return render_template(
            "admin/analytics.html",
            report=report(chosen_days(), metric),
            periods=PERIODS,
            metrics=METRICS,
            nonce=g.admin_nonce,
        )

    @app.get("/admin/analytics.csv")
    def analytics_csv():
        owner_only()
        days = chosen_days()
        today = int(time.time()) // DAY
        with database() as connection:
            series = hourly(connection, (today - days + 1) * 24)
        names = [
            *METRICS, *(name for name, _ in SOURCES),
            "developers", "bot_opens", "refused", "not_found", "server_errors",
        ]
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(["date_utc", *names])
        for day in range(today - days + 1, today + 1):
            writer.writerow(
                [datetime.fromtimestamp(day * DAY, timezone.utc).strftime("%Y-%m-%d")]
                + [
                    sum(series.get(name, {}).get(day * 24 + hour, 0) for hour in range(24))
                    for name in names
                ]
            )
        return Response(
            output.getvalue(),
            mimetype="text/csv",
            headers={
                "Content-Disposition": f"attachment; filename=cordium-analytics-{days}-days.csv"
            },
        )

    return record
