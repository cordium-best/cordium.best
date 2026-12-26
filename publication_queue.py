"""Transactional publication work shared by independently scalable workers."""

import hashlib
import hmac
import secrets
import time

from flask import abort, g, jsonify, request

METADATA_RESERVATION_BYTES = 4096


def storage_usage(connection):
    projects, live_bytes = connection.execute(
        "SELECT count(*),coalesce(sum(bytes),0) FROM projects"
    ).fetchone()
    queued, queued_bytes = connection.execute(
        "SELECT count(*),coalesce(sum(bytes),0) FROM publication_jobs WHERE state='queued'"
    ).fetchone()
    reserved_ids = connection.execute("SELECT count(*) FROM project_ids").fetchone()[0]
    return {
        "projects": projects,
        "live_bytes": live_bytes,
        "queued": queued,
        "queued_bytes": queued_bytes,
        "allocated_ids": reserved_ids + queued,
        "charged_bytes": live_bytes
        + queued_bytes
        + (reserved_ids + queued) * METADATA_RESERVATION_BYTES,
    }


def initialize_queue(database):
    with database() as connection:
        connection.executescript("""
            CREATE TABLE IF NOT EXISTS publication_jobs (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                html TEXT,
                bytes INTEGER NOT NULL,
                deletion_hash TEXT NOT NULL,
                state TEXT NOT NULL DEFAULT 'queued',
                created REAL NOT NULL,
                completed REAL,
                idempotency_hash TEXT UNIQUE,
                request_hash TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS publication_jobs_pending
                ON publication_jobs(state, created);
            CREATE TABLE IF NOT EXISTS project_authors (
                id TEXT PRIMARY KEY,
                deletion_hash TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS write_budgets (
                bucket INTEGER PRIMARY KEY,
                bytes INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS cache_purges (
                id TEXT PRIMARY KEY,
                created REAL NOT NULL,
                completed REAL,
                attempts INTEGER NOT NULL DEFAULT 0,
                next_attempt REAL NOT NULL DEFAULT 0
            );
        """)


def publication_status(connection, project_id, base):
    row = connection.execute(
        "SELECT state, created FROM publication_jobs WHERE id = ?", (project_id,)
    ).fetchone()
    if row is None:
        abort(404)
    state = row["state"]
    if (
        state == "published"
        and not connection.execute(
            "SELECT 1 FROM projects WHERE id = ?", (project_id,)
        ).fetchone()
    ):
        state = "deleted"
    ahead = (
        connection.execute(
            "SELECT count(*) FROM publication_jobs WHERE state = 'queued' AND created < ?",
            (row["created"],),
        ).fetchone()[0]
        if state == "queued"
        else 0
    )
    return {
        "id": project_id,
        "url": base + "/" + project_id,
        "status_url": base + "/api/publications/" + project_id,
        "state": state,
        "queued_ahead": ahead,
    }


from publishing_control import block_response


def enqueue_publication(
    database,
    html,
    title,
    base,
    html_limit,
    storage_quota,
    maximum_projects,
    new_project_id,
    key,
):
    if not isinstance(html, str) or not html.strip() or not isinstance(title, str):
        return jsonify(error="HTML is required; title must be a string"), 400
    try:
        size = len(html.encode("utf-8"))
        title.encode("utf-8")
    except UnicodeEncodeError:
        return jsonify(error="Use valid UTF-8 HTML"), 400
    if size > html_limit():
        abort(413)
    title = title.strip()[:120] or "Untitled"
    idempotency_key = request.headers.get("Idempotency-Key")
    if idempotency_key is not None and not 16 <= len(idempotency_key) <= 128:
        return jsonify(error="Idempotency-Key must contain 16 to 128 characters"), 400
    idempotency_hash = (
        hmac.new(key.encode(), idempotency_key.encode(), hashlib.sha256).hexdigest()
        if idempotency_key
        else None
    )
    request_hash = hashlib.sha256((title + "\0" + html).encode()).hexdigest()
    deletion_secret = None
    with database() as connection:
        connection.execute("BEGIN IMMEDIATE")
        previous = (
            connection.execute(
                "SELECT id, request_hash FROM publication_jobs WHERE idempotency_hash = ?",
                (idempotency_hash,),
            ).fetchone()
            if idempotency_hash
            else None
        )
        if previous:
            if not hmac.compare_digest(previous["request_hash"], request_hash):
                return (
                    jsonify(
                        error="This Idempotency-Key was used for different content"
                    ),
                    409,
                )
            project_id = previous["id"]
        else:
            blocked = block_response(connection)
            if blocked is not None:
                return blocked
            if size > html_limit(connection):
                abort(413)
            usage = storage_usage(connection)
            quota = storage_quota(connection)
            if (
                usage["projects"] + usage["queued"] >= maximum_projects
                or usage["charged_bytes"] + size + METADATA_RESERVATION_BYTES > quota
            ):
                return (
                    jsonify(
                        error="Storage is full. Publishing is paused until space is freed."
                    ),
                    507,
                )
            day = int(time.time()) // 86400
            written = connection.execute(
                "SELECT bytes FROM write_budgets WHERE bucket = ?", (day,)
            ).fetchone()
            write_charge = size + METADATA_RESERVATION_BYTES
            if (written[0] if written else 0) + write_charge > quota:
                return (
                    jsonify(error="The global daily write budget is exhausted"),
                    429,
                    {"Retry-After": str((day + 1) * 86400 - int(time.time()))},
                )
            for _ in range(16):
                project_id = new_project_id()
                if not connection.execute(
                    "SELECT 1 FROM project_ids WHERE id = ? UNION ALL SELECT 1 FROM publication_jobs WHERE id = ?",
                    (project_id, project_id),
                ).fetchone():
                    break
            else:
                return (
                    jsonify(error="Could not allocate a new URL. Retry later."),
                    503,
                    {"Retry-After": "2"},
                )
            deletion_secret = secrets.token_urlsafe(32)
            deletion_hash = hashlib.sha256(deletion_secret.encode()).hexdigest()
            connection.execute(
                "INSERT INTO publication_jobs(id,title,html,bytes,deletion_hash,created,idempotency_hash,request_hash) VALUES(?,?,?,?,?,?,?,?)",
                (
                    project_id,
                    title,
                    html,
                    size,
                    deletion_hash,
                    time.time(),
                    idempotency_hash,
                    request_hash,
                ),
            )
            connection.execute(
                "INSERT INTO write_budgets VALUES(?,?) ON CONFLICT(bucket) DO UPDATE SET bytes = bytes + excluded.bytes",
                (day, write_charge),
            )
            connection.execute("DELETE FROM write_budgets WHERE bucket < ?", (day - 2,))
    # Default to prompt durable acceptance; clients can opt into a bounded wait.
    deadline = time.monotonic() + (
        1 if request.headers.get("Prefer") == "wait=1" else 0
    )
    while True:
        with database() as connection:
            result = publication_status(connection, project_id, base)
        if result["state"] != "queued" or time.monotonic() >= deadline:
            break
        time.sleep(0.01)
    if deletion_secret:
        g.new_publication = True
        result["deletion_secret"] = deletion_secret
        result["deletion_notice"] = (
            "Save this secret now. It is shown once and cannot be recovered. Keep it separate from your public link."
        )
    status = 201 if result["state"] == "published" else 202
    return (
        jsonify(result),
        status,
        {
            "Location": result["url"] if status == 201 else result["status_url"],
            "Retry-After": "1",
        },
    )


def process_one(database):
    """Claim, publish and acknowledge atomically; a killed worker rolls back."""
    with database() as connection:
        if not connection.execute(
            "SELECT 1 FROM publication_jobs WHERE state = 'queued' LIMIT 1"
        ).fetchone():
            return False
        connection.execute("BEGIN IMMEDIATE")
        job = connection.execute(
            "SELECT * FROM publication_jobs WHERE state = 'queued' ORDER BY created LIMIT 1"
        ).fetchone()
        if job is None:
            return False
        connection.execute(
            "INSERT INTO projects VALUES(?,?,?,?,?)",
            (job["id"], job["title"], job["html"], job["bytes"], int(job["created"])),
        )
        connection.execute(
            "INSERT INTO project_line_counts(id,lines) VALUES(?,?)",
            (job["id"], len(job["html"].splitlines())),
        )
        connection.execute(
            "INSERT INTO project_authors VALUES(?,?)", (job["id"], job["deletion_hash"])
        )
        connection.execute(
            "UPDATE publication_jobs SET state = 'published', html = NULL, completed = ? WHERE id = ?",
            (time.time(), job["id"]),
        )
    return True
