"""Bounded, persistent origin metrics available only to the administrator."""

import hashlib
import hmac
import time

from flask import Response, abort, g, jsonify, request

from publication_queue import storage_usage

BUCKETS = (0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10, 30)


def initialize_metrics(app, database, storage_quota, key):
    with database() as connection:
        connection.executescript("""
            CREATE TABLE IF NOT EXISTS origin_metrics (
                minute INTEGER NOT NULL, path TEXT NOT NULL, status INTEGER NOT NULL,
                requests INTEGER NOT NULL, bytes INTEGER NOT NULL,
                PRIMARY KEY(minute, path, status)
            );
            CREATE TABLE IF NOT EXISTS upload_latency (
                minute INTEGER NOT NULL, bucket REAL NOT NULL, count INTEGER NOT NULL,
                PRIMARY KEY(minute, bucket)
            );
            CREATE TABLE IF NOT EXISTS throttle_metrics (
                minute INTEGER NOT NULL, client TEXT NOT NULL, count INTEGER NOT NULL,
                PRIMARY KEY(minute, client)
            );
            CREATE TABLE IF NOT EXISTS storage_history (
                minute INTEGER PRIMARY KEY, bytes INTEGER NOT NULL, projects INTEGER NOT NULL
            );
        """)

    @app.before_request
    def start_timer():
        if not hasattr(g, "request_started"):
            g.request_started = time.monotonic()

    def snapshot():
        minute = int(time.time()) // 60
        with database() as connection:
            projects, used = connection.execute(
                "SELECT count(*), coalesce(sum(bytes),0) FROM projects"
            ).fetchone()
            usage = storage_usage(connection)
            queued, oldest = connection.execute(
                "SELECT count(*),min(created) FROM publication_jobs WHERE state='queued'"
            ).fetchone()
            latency = connection.execute(
                "SELECT bucket,sum(count) FROM upload_latency WHERE minute>=? GROUP BY bucket ORDER BY bucket",
                (minute - 60,),
            ).fetchall()
            total = sum(row[1] for row in latency)

            def quantile(fraction):
                cumulative = 0
                for row in latency:
                    cumulative += row[1]
                    if cumulative >= total * fraction:
                        return row[0]
                return None

            paths = [
                dict(row)
                for row in connection.execute(
                    "SELECT path,sum(requests) AS requests,sum(bytes) AS bytes FROM origin_metrics WHERE minute>=? GROUP BY path ORDER BY bytes DESC LIMIT 50",
                    (minute - 60,),
                )
            ]
            throttled = [
                dict(row)
                for row in connection.execute(
                    "SELECT client,sum(count) AS responses FROM throttle_metrics WHERE minute>=? GROUP BY client ORDER BY responses DESC LIMIT 50",
                    (minute - 60,),
                )
            ]
            busy = connection.execute(
                "SELECT coalesce(sum(requests),0) FROM origin_metrics WHERE minute>=? AND status=503",
                (minute - 5,),
            ).fetchone()[0]
            previous = connection.execute(
                "SELECT bytes,minute FROM storage_history WHERE minute<=? ORDER BY minute DESC LIMIT 1",
                (minute - 60,),
            ).fetchone()
            pending_purges = connection.execute(
                "SELECT count(*) FROM cache_purges WHERE completed IS NULL"
            ).fetchone()[0]
            connection.execute(
                "INSERT OR REPLACE INTO storage_history VALUES(?,?,?)",
                (minute, used, projects),
            )
        quota = storage_quota()
        age = time.time() - oldest if oldest else 0
        alerts = []
        if usage["charged_bytes"] >= quota * 0.8:
            alerts.append("Storage exceeds 80% of its configured ceiling.")
        if age > 30:
            alerts.append(
                "The oldest queued publication has waited more than 30 seconds."
            )
        if busy:
            alerts.append("Origin 503 responses occurred in the last five minutes.")
        if pending_purges:
            alerts.append(
                "Cache invalidation is pending; removal propagation is bounded by cache TTL."
            )
        if total and quantile(0.95) > 1:
            alerts.append("Upload p95 exceeded one second in the last hour.")
        return {
            "projects": projects,
            "storage_bytes": used,
            "storage_charged_bytes": usage["charged_bytes"],
            "queued_bytes": usage["queued_bytes"],
            "allocated_ids": usage["allocated_ids"],
            "storage_ceiling_bytes": quota,
            "storage_growth_bytes_per_hour": (
                round((used - previous[0]) * 60 / max(1, minute - previous[1]))
                if previous
                else None
            ),
            "queue_depth": queued,
            "oldest_queue_seconds": round(age, 3),
            "pending_cache_purges": pending_purges,
            "upload_latency_p95_upper_bound_seconds": quantile(0.95) if total else None,
            "upload_latency_p99_upper_bound_seconds": quantile(0.99) if total else None,
            "origin_503_last_five_minutes": busy,
            "html_and_api_paths_last_hour": paths,
            "throttled_clients_last_hour": throttled,
            "alerts": alerts,
            "window_seconds": 3600,
        }

    @app.get("/admin/metrics")
    def metrics():
        if not getattr(g, "owner", None):
            abort(401)
        return jsonify(snapshot())

    @app.get("/admin/observability")
    def dashboard():
        if not getattr(g, "owner", None):
            abort(401)
        from flask import render_template

        return render_template(
            "admin/observability.html", metrics=snapshot(), nonce=g.admin_nonce
        )

    def record(response):
        if (
            request.path.startswith("/admin")
            or request.path.startswith("/static")
            or request.path == "/healthz"
        ):
            return
        minute = int(time.time()) // 60
        path = (
            request.path
            if request.path
            in ("/", "/developers", "/policies", "/mcp", "/api/projects")
            or len(request.path) == 13
            else "/other"
        )
        duration = time.monotonic() - getattr(g, "request_started", time.monotonic())
        with database() as connection:
            # Telemetry can lag after power loss; publication and quota commits stay FULL.
            connection.execute("PRAGMA synchronous=NORMAL")
            connection.execute(
                "INSERT INTO origin_metrics VALUES(?,?,?,?,?) ON CONFLICT(minute,path,status) DO UPDATE SET requests=requests+1,bytes=bytes+excluded.bytes",
                (
                    minute,
                    path,
                    response.status_code,
                    1,
                    (
                        0
                        if request.method == "HEAD"
                        or response.status_code in (204, 304)
                        else (response.calculate_content_length() or 0)
                    ),
                ),
            )
            if getattr(g, "upload_attempt", False):
                bucket = next((value for value in BUCKETS if duration <= value), 60)
                connection.execute(
                    "INSERT INTO upload_latency VALUES(?,?,1) ON CONFLICT(minute,bucket) DO UPDATE SET count=count+1",
                    (minute, bucket),
                )
            if response.status_code == 429:
                # Use the limiter's validated client identity, never a raw address.
                identity = getattr(g, "rate_client", request.remote_addr) or ""
                client = hmac.new(
                    key.encode(),
                    ("metrics:" + str(minute // 60) + ":" + identity).encode(),
                    hashlib.sha256,
                ).hexdigest()[:16]
                connection.execute(
                    "INSERT INTO throttle_metrics VALUES(?,?,1) ON CONFLICT(minute,client) DO UPDATE SET count=count+1",
                    (minute, client),
                )
            if not connection.execute(
                "SELECT 1 FROM storage_history WHERE minute=?", (minute,)
            ).fetchone():
                count, used = connection.execute(
                    "SELECT count(*),coalesce(sum(bytes),0) FROM projects"
                ).fetchone()
                connection.execute(
                    "INSERT OR IGNORE INTO storage_history VALUES(?,?,?)",
                    (minute, used, count),
                )
            for table in (
                "origin_metrics",
                "upload_latency",
                "throttle_metrics",
                "storage_history",
            ):
                connection.execute(
                    "DELETE FROM " + table + " WHERE minute<?", (minute - 1440,)
                )

    return record
