import threading
import os, sqlite3, secrets, re, time, hmac, hashlib, gzip, json, mimetypes
from decimal import Decimal
from html import escape
from urllib.parse import urlsplit
import ipaddress
from contextlib import contextmanager
from publishing_control import block_response, publishing_state
from service_limits import LIMIT_BY_KIND, LIMIT_FIELDS, read_limits
from flask import (
    Flask,
    g,
    request,
    jsonify,
    Response,
    abort,
    send_from_directory,
    render_template,
    has_request_context,
)

mimetypes.add_type("font/woff2", ".woff2")

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 65536
DB = os.getenv("DATABASE", "/data/cordium.sqlite3")
CONTACT = "cordium@inpriv.xyz"
BASE = os.getenv("PUBLIC_URL", "https://cordium.best").rstrip("/")
PROJECT_ID_ALPHABET = "abcdefghijklmnopqrstuvwxyz0123456789"
PROJECT_ID_LENGTH = 12
PROJECT_ID_COMBINATIONS = len(PROJECT_ID_ALPHABET) ** PROJECT_ID_LENGTH
PROJECT_ID_COMBINATIONS_LABEL = (
    f"{PROJECT_ID_COMBINATIONS / 10**18:.2f} quintillion"
)
ICON_VERSION = hashlib.sha256(
    open(os.path.join(app.static_folder, "icon-192.png"), "rb").read()
).hexdigest()[:12]
ICON_PNG = "/static/icon-192.png?v=" + ICON_VERSION
ICON_SVG = "/static/icon.svg?v=" + ICON_VERSION
USER = os.environ["ADMIN_USERNAME"]
PASSWORD = os.environ["ADMIN_PASSWORD"]
KEY = os.environ["SECRET_KEY"]
if len(KEY.encode()) < 32:
    raise RuntimeError("SECRET_KEY must contain at least 32 bytes")
app.config.update(
    TRUSTED_HOSTS=[urlsplit(BASE).hostname, "localhost", "127.0.0.1", "[::1]"],
    SECRET_KEY=KEY,
    SESSION_COOKIE_NAME="cordium_admin",
    SESSION_COOKIE_PATH="/admin",
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SECURE=BASE.startswith("https://"),
    SESSION_COOKIE_SAMESITE="Strict",
    PERMANENT_SESSION_LIFETIME=1800,
    SESSION_REFRESH_EACH_REQUEST=False,
    MAX_FORM_MEMORY_SIZE=65536,
    MAX_FORM_PARTS=10,
)


# Limit local contention on SQLite's single writer while other processes keep working.
database_lock = threading.RLock()


def open_database():
    connection = sqlite3.connect(DB, timeout=15)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA secure_delete=ON")
    return connection


@contextmanager
def db():
    request_scoped = has_request_context()
    if request_scoped:
        connection = getattr(g, "database_connection", None)
        if connection is None:
            connection = g.database_connection = open_database()
    else:
        connection = open_database()
    try:
        with database_lock:
            with connection:
                yield connection
    finally:
        if not request_scoped:
            connection.close()


@app.teardown_request
def close_request_database(error):
    connection = g.pop("database_connection", None)
    if connection is not None:
        connection.close()


with db() as c:
    c.execute("PRAGMA journal_mode=WAL")
    c.executescript("""
 CREATE TABLE IF NOT EXISTS projects(id TEXT PRIMARY KEY,title TEXT,html TEXT,bytes INTEGER,created INTEGER);
 CREATE TABLE IF NOT EXISTS project_line_counts(id TEXT PRIMARY KEY,lines INTEGER NOT NULL CHECK(lines >= 0));
 CREATE TRIGGER IF NOT EXISTS project_line_counts_delete AFTER DELETE ON projects BEGIN DELETE FROM project_line_counts WHERE id=OLD.id; END;
 CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT NOT NULL);
 CREATE TABLE IF NOT EXISTS limits(key TEXT PRIMARY KEY,count INTEGER,expires INTEGER);
 CREATE TABLE IF NOT EXISTS project_ids(id TEXT PRIMARY KEY);
 INSERT OR IGNORE INTO project_ids SELECT id FROM projects;
 CREATE INDEX IF NOT EXISTS projects_created ON projects(created DESC,id);
 CREATE TABLE IF NOT EXISTS admin_sessions(token_hash TEXT PRIMARY KEY,csrf TEXT NOT NULL,expires INTEGER NOT NULL,auth_tag TEXT NOT NULL);
 CREATE INDEX IF NOT EXISTS admin_sessions_expires ON admin_sessions(expires);
 CREATE TRIGGER IF NOT EXISTS projects_immutable BEFORE UPDATE ON projects BEGIN SELECT RAISE(ABORT,'Published projects cannot be modified'); END;
 CREATE TRIGGER IF NOT EXISTS projects_reserved BEFORE INSERT ON projects WHEN EXISTS(SELECT 1 FROM project_ids WHERE id=NEW.id) BEGIN SELECT RAISE(ABORT,'Project ID is permanently reserved'); END;
 CREATE TRIGGER IF NOT EXISTS projects_reserve AFTER INSERT ON projects BEGIN INSERT INTO project_ids(id) VALUES(NEW.id); END;
 CREATE TRIGGER IF NOT EXISTS project_ids_no_update BEFORE UPDATE ON project_ids BEGIN SELECT RAISE(ABORT,'Reserved IDs cannot be modified'); END;
 CREATE TRIGGER IF NOT EXISTS project_ids_no_delete BEFORE DELETE ON project_ids BEGIN SELECT RAISE(ABORT,'Reserved IDs cannot be removed'); END;
 """)


with db() as connection:
    connection.execute(
        "INSERT OR IGNORE INTO settings(key,value) VALUES('mcp_upload_split_bucket',?)",
        (str(int(time.time()) // 3600),),
    )


def storage_quota(connection=None):
    def read(c):
        row = c.execute(
            "SELECT value FROM settings WHERE key='max_storage_bytes'"
        ).fetchone()
        value = int(
            row["value"] if row else os.getenv("MAX_STORAGE_BYTES", "10737418240")
        )
        if not 1 <= value <= 9223372036854775807:
            raise RuntimeError("Storage quota is outside the supported range")
        return value

    if connection is not None:
        return read(connection)
    with db() as c:
        return read(c)


def configured_limits():
    with db() as connection:
        return read_limits(connection)


# Decoded HTML has a separate limit from JSON or multipart transport overhead.
MAX_HTML_SETTING = 32_000_000


def html_limit(connection=None):
    def read(c):
        row = c.execute(
            "SELECT value FROM settings WHERE key='max_html_bytes'"
        ).fetchone()
        value = int(row["value"] if row else os.getenv("MAX_HTML_BYTES", "10485760"))
        if not 1 <= value <= MAX_HTML_SETTING:
            raise RuntimeError("HTML limit must be between 1 byte and 32 MB")
        return value

    if connection is not None:
        return read(connection)
    with db() as c:
        return read(c)


from publication_queue import initialize_queue, enqueue_publication, publication_status

initialize_queue(db)
body_slots = threading.BoundedSemaphore(2)


@app.before_request
def upload_body_limits():
    g.request_started = time.monotonic()
    upload_path = request.path.rstrip("/")
    if request.method == "POST" and upload_path in (
        "/api/projects",
        "/publish",
        "/mcp",
    ):
        limit = html_limit()
        transport_multiplier = (
            6
            if request.is_json
            else (3 if request.mimetype == "application/x-www-form-urlencoded" else 1)
        )
        request.max_content_length = min(
            limit * transport_multiplier + 65536, 100 * 1048576
        )
        request.max_form_memory_size = limit + 65536
        if upload_path in ("/api/projects", "/publish"):
            with db() as connection:
                blocked = block_response(connection)
            if blocked is not None:
                return blocked
            limited(
                "uploads",
                60,
                3600,
                additional_limits=[
                    (
                        "upload-bytes",
                        100 * 1048576,
                        (
                            request.content_length
                            if request.content_length is not None
                            else request.max_content_length
                        ),
                    )
                ],
            )
        if upload_path == "/mcp":
            limited(
                "mcp-transport-bytes",
                100 * 1048576,
                3600,
                (
                    request.content_length
                    if request.content_length is not None
                    else request.max_content_length
                ),
            )
        # Waiting request threads provide backpressure without rejecting a busy parser.
        body_slots.acquire()
        g.body_slot = True


@app.teardown_request
def release_body_slot(error):
    if g.pop("body_slot", False):
        body_slots.release()


TRUSTED_PROXY_NETWORKS = tuple(
    ipaddress.ip_network(value.strip())
    for value in os.getenv(
        "TRUSTED_PROXY_CIDRS",
        "127.0.0.0/8,::1/128,172.16.0.0/12,10.0.0.0/8,192.168.0.0/16",
    ).split(",")
    if value.strip()
)


def limited(kind, maximum, window, amount=1, additional_limits=None):
    if kind in ("uploads", "mcp-uploads"):
        g.upload_attempt = True
    try:
        peer = ipaddress.ip_address(request.remote_addr)
    except ValueError:
        peer = None
    trusted = peer is not None and any(
        peer in network for network in TRUSTED_PROXY_NETWORKS
    )
    ip = (
        request.headers.get("CF-Connecting-IP", request.remote_addr)
        if os.getenv("TRUST_CLOUDFLARE") == "true" and trusted
        else request.remote_addr
    )
    try:
        ip = str(ipaddress.ip_address(ip))
    except ValueError:
        ip = str(request.remote_addr)
    g.rate_client = ip
    bucket = int(time.time()) // window
    exceeded = False
    with db() as connection:
        connection.execute("DELETE FROM limits WHERE expires < ?", (int(time.time()),))
        if kind in ("uploads", "mcp-uploads"):
            cutover = connection.execute(
                "SELECT value FROM settings WHERE key='mcp_upload_split_bucket'"
            ).fetchone()
            if cutover and int(cutover["value"]) == bucket:
                legacy_key = hmac.new(
                    KEY.encode(), f"uploads:{ip}:{bucket}".encode(), hashlib.sha256
                ).hexdigest()
                mcp_key = hmac.new(
                    KEY.encode(), f"mcp-uploads:{ip}:{bucket}".encode(), hashlib.sha256
                ).hexdigest()
                legacy = connection.execute(
                    "SELECT count FROM limits WHERE key=?", (legacy_key,)
                ).fetchone()
                connection.execute(
                    "INSERT OR IGNORE INTO limits VALUES(?,?,?)",
                    (mcp_key, legacy["count"] if legacy else 0, (bucket + 1) * window),
                )
        active_limits = (
            read_limits(connection)
            if kind in LIMIT_BY_KIND or additional_limits
            else {}
        )
        for category, ceiling, increment in [(kind, maximum, amount)] + (
            additional_limits or []
        ):
            if category in LIMIT_BY_KIND:
                ceiling = active_limits[LIMIT_BY_KIND[category]["key"]]
            limit_key = hmac.new(
                KEY.encode(), f"{category}:{ip}:{bucket}".encode(), hashlib.sha256
            ).hexdigest()
            connection.execute(
                "INSERT INTO limits VALUES(?,?,?) ON CONFLICT(key) DO UPDATE SET count=count+excluded.count",
                (limit_key, increment, (bucket + 1) * window),
            )
            count = connection.execute(
                "SELECT count FROM limits WHERE key=?", (limit_key,)
            ).fetchone()[0]
            if count > ceiling:
                g.rate_limit_kind = category
                exceeded = True
                break
    if exceeded:
        abort(429, description=str(max(1, (bucket + 1) * window - int(time.time()))))


# Published pages and the editor preview run in the same opaque-origin sandbox.
PUBLISHED_PAGE_POLICY = "sandbox allow-scripts allow-forms; default-src https: data: blob: 'unsafe-inline' 'unsafe-eval'; form-action 'none'; object-src 'none'; base-uri 'none'; frame-ancestors 'self'"


@app.after_request
def headers(r):
    is_admin_path = request.path == "/admin" or request.path.startswith("/admin/")
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers["Referrer-Policy"] = "no-referrer"
    r.headers["Cache-Control"] = "no-store"
    r.headers["Cross-Origin-Opener-Policy"] = "same-origin"
    r.headers["Permissions-Policy"] = (
        "camera=(), microphone=(), geolocation=(), payment=(), usb=()"
    )
    r.headers["X-Permitted-Cross-Domain-Policies"] = "none"
    if BASE.startswith("https://"):
        r.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    r.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'"
    )
    if request.path == "/preview" and r.status_code == 200:
        r.headers["Content-Security-Policy"] = PUBLISHED_PAGE_POLICY
        r.headers["X-Robots-Tag"] = "noindex, nofollow"
    if re.fullmatch("/[a-z0-9]{12}", request.path) and r.status_code in (200, 304):
        r.headers["Content-Security-Policy"] = PUBLISHED_PAGE_POLICY
        r.headers["Cache-Control"] = (
            "public, max-age=0, s-maxage=300, stale-while-revalidate=30, stale-if-error=0"
        )
        r.headers["Cloudflare-CDN-Cache-Control"] = (
            "public, max-age=300, stale-while-revalidate=30, stale-if-error=0"
        )
    if is_admin_path:
        r.headers["Referrer-Policy"] = "same-origin"
        from flask import g

        r.headers["Content-Security-Policy"] = (
            "default-src 'none'; script-src 'self' 'nonce-"
            + getattr(g, "admin_nonce", secrets.token_urlsafe(24))
            + "'; style-src 'self'; img-src 'self'; font-src 'self'; connect-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'"
        )
        r.headers["X-Frame-Options"] = "DENY"
        r.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    if request.path == "/api/projects":
        r.headers["Access-Control-Allow-Origin"] = "*"
        r.headers["Access-Control-Allow-Methods"] = "POST, OPTIONS"
        r.headers["Access-Control-Allow-Headers"] = (
            "Content-Type, X-Project-Title, Idempotency-Key, Prefer"
        )
    if request.path.startswith("/api/publications/") or request.path.startswith(
        "/api/projects/"
    ):
        r.headers["Access-Control-Allow-Origin"] = "*"
        r.headers["Access-Control-Allow-Methods"] = "GET, DELETE, OPTIONS"
        r.headers["Access-Control-Allow-Headers"] = "Authorization, Content-Type"
    if request.path.startswith("/api/"):
        r.headers["Access-Control-Expose-Headers"] = "Retry-After, Location"
    if is_admin_path or r.status_code >= 400 or request.path == "/healthz":
        r.headers["X-Robots-Tag"] = "noindex, nofollow"
    if (
        request.path in ("/favicon.ico", "/favicon.png", "/favicon.svg")
        and r.status_code == 200
    ):
        r.headers["Cache-Control"] = "public, max-age=3600"
    if request.path.startswith("/static/") and r.status_code == 200:
        r.headers["Cache-Control"] = (
            "public, max-age=31536000, immutable"
            if request.path in ("/static/site.min.css", "/static/site.min.js")
            and re.fullmatch("[a-f0-9]{12}", request.args.get("v", ""))
            else "public, max-age=86400"
        )
    elif (
        request.path
        in (
            "/",
            "/developers",
            "/policies",
            "/remove",
            "/.well-known/security.txt",
            "/robots.txt",
            "/sitemap.xml",
            "/llms.txt",
            "/openapi.json",
        )
        and r.status_code == 200
    ):
        r.headers["Cache-Control"] = "public, max-age=0, s-maxage=300"
    if (
        r.status_code == 200
        and r.mimetype == "text/html"
        and not r.direct_passthrough
        and (is_admin_path or request.path in ("/", "/policies", "/developers"))
    ):
        r.set_data(
            r.get_data()
            .replace(
                b'/favicon.ico"', ("/favicon.ico?v=" + ICON_VERSION + '"').encode()
            )
            .replace(
                b'/favicon.png"', ("/favicon.png?v=" + ICON_VERSION + '"').encode()
            )
            .replace(
                b'/static/icon.svg"',
                ("/static/icon.svg?v=" + ICON_VERSION + '"').encode(),
            )
            .replace(
                b'/static/apple-touch-icon.png"',
                ("/static/apple-touch-icon.png?v=" + ICON_VERSION + '"').encode(),
            )
        )
    if (
        not is_admin_path
        and r.status_code == 200
        and not r.direct_passthrough
        and r.mimetype
        in ("text/html", "text/plain", "application/json", "application/xml")
    ):
        r.vary.add("Accept-Encoding")
        if request.accept_encodings["gzip"] > 0 and len(r.get_data()) > 1024:
            r.set_data(gzip.compress(r.get_data(), compresslevel=6))
            r.headers["Content-Encoding"] = "gzip"
    record_metrics(r)
    record_analytics(r)
    return r


ERROR_PAGES = {
    400: (
        "That request needs another look.",
        "Something in the request could not be read. Check your input and try again.",
    ),
    401: ("Sign in to continue.", "This part of cordium is reserved for the owner."),
    403: ("This door is closed.", "You do not have permission to perform this action."),
    404: (
        "A little off the map.",
        "This link may be incomplete, or the page may have been removed. Check the address or make something new.",
    ),
    405: (
        "That action is unavailable here.",
        "This address does not accept that kind of request. Return to the editor to continue.",
    ),
    413: (
        "A little too much HTML.",
        "This upload exceeds the allowed size. Reduce your file size and try again.",
    ),
    429: (
        "Give it a little breathing room.",
        "You have reached a request limit. Wait before trying again; refreshing will not reset the allowance.",
    ),
    500: (
        "A small interruption.",
        "Something went wrong on our side. Please try again shortly. Keep a copy of any HTML you have not published.",
    ),
    502: (
        "The connection took a wrong turn.",
        "A service could not be reached. Please try again shortly.",
    ),
    503: (
        "Taking a short breather.",
        "Publishing is temporarily unavailable. Keep your HTML and try again shortly.",
    ),
    504: (
        "That took a little too long.",
        "The service did not respond in time. If you were publishing, check your saved publication status before retrying.",
    ),
    507: (
        "No room just yet.",
        "Publishing is paused because storage is full. Existing pages remain available. Please try again later.",
    ),
}

ERROR_EYEBROWS = {
    400: "A quick check",
    401: "Owner access",
    403: "Owner access",
    404: "A pause, not the end",
    405: "A different route",
    413: "A size check",
    429: "A rate limit",
    500: "A small interruption",
    502: "A small interruption",
    503: "A short break",
    504: "A slow moment",
    507: "A storage check",
}


def application_error(error):
    code = error.code or 500
    title, message = ERROR_PAGES.get(
        code,
        (
            "Something needs another look.",
            "This request could not be completed. Return to the editor or contact support.",
        ),
    )
    response = error.get_response()
    if code == 503:
        response.headers["Retry-After"] = "60"
    retry_after = None
    if code in (429, 503):
        description = str(getattr(error, "description", "") or "")
        retry_after = (
            response.headers.get("Retry-After")
            or (description if description.isdigit() else None)
            or "60"
        )
    if request.path.startswith("/api/") or request.path.rstrip("/") == "/mcp":
        response.set_data(json.dumps({"error": message}))
        response.content_type = "application/json"
    else:
        context = {
            "title": title,
            "message": message,
            "status": code,
            "eyebrow": ERROR_EYEBROWS.get(code, "An unexpected turn"),
            "requested_path": request.path,
            "retry_after": retry_after,
            "contact": CONTACT,
        }
        if code == 413:
            try:
                context["html_limit_mb"] = (
                    format(html_limit() / 1000000, ".6f").rstrip("0").rstrip(".")
                )
            except Exception:
                pass
        response.set_data(render_template("error.html", **context))
        response.content_type = "text/html; charset=utf-8"
    return response


from werkzeug.exceptions import HTTPException

app.register_error_handler(HTTPException, application_error)
app.register_error_handler(500, application_error)


@app.errorhandler(400)
def malformed(e):
    if request.path in ("/api/projects", "/publish"):
        return jsonify(error="Invalid request body or malformed JSON"), 400
    return application_error(e)


@app.errorhandler(413)
def large(e):
    if not (
        request.path.startswith("/api/")
        or request.path.rstrip("/") in ("/mcp", "/publish")
    ):
        return application_error(e)
    return jsonify(error="HTML exceeds upload limit"), 413


@app.errorhandler(429)
def rate(e):
    if not (
        request.path.startswith("/api/")
        or request.path.rstrip("/") in ("/mcp", "/publish")
    ):
        response = application_error(e)
        response.headers["Retry-After"] = (
            e.description if e.description.isdigit() else "900"
        )
        return response
    return (
        jsonify(
            error={
                "uploads": "Website/API upload limit reached for this IP address.",
                "mcp-uploads": "MCP upload limit reached for this IP address.",
                "upload-bytes": "Hourly upload traffic budget reached for this IP address.",
            }.get(
                getattr(g, "rate_limit_kind", ""),
                "Rate limit exceeded. Try again later.",
            ),
            error_code=getattr(g, "rate_limit_kind", "rate_limit"),
        ),
        429,
        {"Retry-After": e.description if e.description.isdigit() else "900"},
    )


@app.get("/favicon.ico")
def favicon_ico():
    return send_from_directory(
        app.static_folder, "favicon.ico", mimetype="image/x-icon"
    )


@app.get("/favicon.png")
def favicon_png():
    return send_from_directory(app.static_folder, "icon-192.png", mimetype="image/png")


@app.get("/favicon.svg")
def favicon_svg():
    return send_from_directory(app.static_folder, "icon.svg", mimetype="image/svg+xml")


def public_service_health():
    from datetime import datetime, timezone

    statistics = None
    queue_delayed = False
    database_ok = True
    current_publishing = {
        "paused": True,
        "message": "Publishing availability could not be checked.",
        "scheduled_start": None,
        "resume_at": None,
        "retry_after_seconds": 60,
    }
    try:
        with db() as connection:
            lines = connection.execute(
                "SELECT coalesce(sum(lines),0) FROM project_line_counts"
            ).fetchone()[0]
            live, html_bytes = connection.execute(
                "SELECT count(*), coalesce(sum(bytes), 0) FROM projects"
            ).fetchone()
            reserved = connection.execute(
                "SELECT count(*) FROM project_ids"
            ).fetchone()[0]
            current_publishing = publishing_state(connection)
            oldest = connection.execute(
                "SELECT min(created) FROM publication_jobs WHERE state = 'queued'"
            ).fetchone()[0]
        queue_delayed = oldest is not None and time.time() - oldest > 60
        statistics = {
            "live": live,
            "lines": lines,
            "reserved": reserved,
            "html_bytes": html_bytes,
        }
    except sqlite3.Error:
        database_ok = False
    healthy = database_ok and not queue_delayed
    return {
        "statistics": statistics,
        "publishing": current_publishing,
        "database_ok": database_ok,
        "queue_delayed": queue_delayed,
        "healthy": healthy,
        "checked_at": datetime.now(timezone.utc).strftime("%H:%M:%S UTC"),
    }


@app.get("/status")
def service_status():
    health = public_service_health()
    return render_template("status.html", title="Service status", **health), (
        200 if health["healthy"] else 503
    )


@app.get("/status.json")
def public_status_data():
    health = public_service_health()
    return jsonify(health), 200 if health["healthy"] else 503


@app.get("/healthz")
def health():
    with db() as c:
        c.execute("SELECT 1")
    return jsonify(status="ok")


def new_project_id():
    return "".join(
        secrets.choice(PROJECT_ID_ALPHABET) for _ in range(PROJECT_ID_LENGTH)
    )


@app.post("/api/projects")
def create():
    if any(k in request.args or k in request.form for k in ("id", "slug", "url")):
        return jsonify(error="Custom IDs and URLs are not supported"), 400
    if request.is_json:
        data = request.get_json()
        if isinstance(data, dict) and any(k in data for k in ("id", "slug", "url")):
            return jsonify(error="Custom IDs and URLs are not supported"), 400
        html = data.get("html") if isinstance(data, dict) else None
        title = data.get("title", "Untitled") if isinstance(data, dict) else ""
    elif request.mimetype == "text/html":
        try:
            html = request.get_data().decode("utf-8")
        except UnicodeDecodeError:
            return jsonify(error="Use UTF-8 HTML"), 400
        title = request.headers.get("X-Project-Title", "Untitled")
    elif "file" in request.files and request.files["file"].filename:
        try:
            html = request.files["file"].read().decode("utf-8")
        except UnicodeDecodeError:
            return jsonify(error="Use UTF-8 HTML"), 400
        title = request.form.get("title", "Untitled")
    elif request.mimetype in (
        "application/x-www-form-urlencoded",
        "multipart/form-data",
    ):
        html = request.form.get("html")
        title = request.form.get("title", "Untitled")
    else:
        return (
            jsonify(error="Send JSON {html,title}, text/html, or multipart file"),
            415,
        )
    return save_project(html, title)


def save_project(html, title="Untitled"):
    release_body_slot(None)
    return enqueue_publication(
        db,
        html,
        title,
        BASE,
        html_limit,
        storage_quota,
        int(os.getenv("MAX_PROJECTS", "10000")),
        new_project_id,
        KEY,
    )


@app.get("/api/publications/<slug>")
def publication_progress(slug):
    if not re.fullmatch("[a-z0-9]{12}", slug):
        abort(404)
    with db() as connection:
        result = publication_status(connection, slug, BASE)
    return jsonify(result), 200, {"Retry-After": "1"}


@app.route("/api/projects/<slug>", methods=["DELETE", "OPTIONS"])
def author_delete(slug, deletion_secret=None):
    if request.method == "OPTIONS":
        return Response(status=204)
    limited("author-delete", 30, 900)
    if not re.fullmatch("[a-z0-9]{12}", slug):
        abort(404)
    authorization = (
        "Bearer " + deletion_secret
        if deletion_secret is not None
        else request.headers.get("Authorization", "")
    )
    if (
        not authorization.startswith("Bearer ")
        or not 40 <= len(authorization[7:]) <= 128
    ):
        return (
            jsonify(
                error="A valid deletion secret is required. Older pages require administrator removal."
            ),
            403,
        )
    supplied_hash = hashlib.sha256(authorization[7:].encode()).hexdigest()
    with db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            "SELECT deletion_hash FROM project_authors WHERE id = ?", (slug,)
        ).fetchone()
        if row is None:
            row = connection.execute(
                "SELECT deletion_hash FROM publication_jobs WHERE id = ?", (slug,)
            ).fetchone()
        if row is None or not hmac.compare_digest(row["deletion_hash"], supplied_hash):
            return (
                jsonify(
                    error="The deletion secret is invalid. Older pages require administrator removal."
                ),
                403,
            )
        connection.execute("DELETE FROM projects WHERE id = ?", (slug,))
        connection.execute(
            "UPDATE publication_jobs SET state = 'deleted', html = NULL WHERE id = ?",
            (slug,),
        )
        connection.execute("INSERT OR IGNORE INTO project_ids VALUES(?)", (slug,))
        connection.execute(
            "INSERT OR IGNORE INTO cache_purges(id,created) VALUES(?,?)",
            (slug, time.time()),
        )
    return jsonify(
        id=slug,
        state="deleted",
        message="Removed at origin. Automatic cache purge is queued. Edge copies expire within 5 minutes plus up to 30 seconds of revalidation.",
    )


# The home page posts unpublished HTML into this frame. Nothing is sent to the server.
PREVIEW_PAGE = """<!doctype html><meta charset="utf-8"><title>Preview</title><script>addEventListener('message',function(e){if(e.source!==parent||typeof e.data!=='string')return;document.open();document.write(e.data);document.close()},{once:true});parent.postMessage('ready','*')</script>"""


@app.get("/preview")
def preview():
    return Response(PREVIEW_PAGE, content_type="text/html; charset=utf-8")


@app.get("/<slug>")
def project(slug):
    if not re.fullmatch("[a-z0-9]{12}", slug):
        abort(404)
    with db() as c:
        row = c.execute("SELECT html FROM projects WHERE id=?", (slug,)).fetchone()
    if not row:
        abort(404)
    response = Response(row["html"], content_type="text/html; charset=utf-8")
    response.set_etag(hashlib.sha256(row["html"].encode()).hexdigest(), weak=True)
    return response.make_conditional(request)


from admin_routes import register_admin

register_admin(
    app,
    db,
    limited,
    BASE,
    USER,
    PASSWORD,
    KEY,
    storage_quota,
    html_limit,
    MAX_HTML_SETTING,
    os.path.dirname(os.path.abspath(DB)),
)
from observability import initialize_metrics

record_metrics = initialize_metrics(app, db, storage_quota, KEY)
from analytics import initialize_analytics

record_analytics = initialize_analytics(app, db)


@app.context_processor
def public_template_context():
    try:
        limits = configured_limits()
    except sqlite3.Error:
        limits = {field["key"]: field["default"] for field in LIMIT_FIELDS}
    return {"public_base": BASE, "rate_limits": limits}


@app.get("/")
def home():
    with db() as connection:
        total_pages, total_lines = connection.execute(
            "SELECT count(*), coalesce(sum(lines), 0) FROM project_line_counts"
        ).fetchone()
    one_guess_denominator = (
        (PROJECT_ID_COMBINATIONS + total_pages // 2) // total_pages
        if total_pages
        else None
    )
    one_guess_percent = (
        f"{Decimal(total_pages) * 100 / Decimal(PROJECT_ID_COMBINATIONS):.18f}"
        .rstrip("0")
        .rstrip(".")
        if total_pages
        else None
    )
    return render_template(
        "home.html",
        title="A little HTML. A world to share",
        html_limit_mb=html_limit() / 1000000,
        total_pages=total_pages,
        total_lines=total_lines,
        url_combinations_label=PROJECT_ID_COMBINATIONS_LABEL,
        one_guess_denominator=one_guess_denominator,
        one_guess_percent=one_guess_percent,
    )


@app.get("/policies")
def policies():
    return render_template(
        "policies.html",
        title="Terms and privacy",
        html_limit_mb=html_limit() / 1000000,
        storage_bytes=storage_quota(),
        contact=CONTACT,
    )


@app.post("/publish")
def publish():
    response = app.make_response(create())
    if response.status_code in (201, 202):
        return (
            render_template(
                "publication.html",
                title="Your publication",
                publication=response.get_json(),
            ),
            response.status_code,
        )
    return (
        render_template(
            "error.html",
            title="Could not publish",
            message=(response.get_json(silent=True) or {}).get(
                "error", "Publishing could not complete."
            ),
            status=response.status_code,
            eyebrow=ERROR_EYEBROWS.get(response.status_code, "An unexpected turn"),
            requested_path=request.path,
            contact=CONTACT,
        ),
        response.status_code,
    )


@app.get("/remove")
def removal_page():
    return render_template("remove.html", title="Remove a page", contact=CONTACT)


@app.get("/.well-known/security.txt")
def security_contact():
    return Response(
        "Contact: mailto:"
        + CONTACT
        + "\nExpires: 2027-05-01T00:00:00Z\nCanonical: "
        + BASE
        + "/.well-known/security.txt\nPreferred-Languages: en\n",
        mimetype="text/plain",
    )


@app.get("/robots.txt")
def robots():
    return Response(
        "User-agent: *\nAllow: /\nDisallow: /admin\nDisallow: /publish\nSitemap: "
        + BASE
        + "/sitemap.xml\n",
        mimetype="text/plain",
    )


@app.get("/sitemap.xml")
def sitemap():
    urls = "".join(
        "<url><loc>" + escape(BASE + path) + "</loc></url>"
        for path in ("/", "/developers", "/policies")
    )
    return Response(
        '<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        + urls
        + "</urlset>",
        mimetype="application/xml",
    )


@app.get("/llms.txt")
def llms():
    return Response(
        render_template(
            "llms.txt",
            base=BASE,
            html_limit=html_limit(),
            storage_bytes=storage_quota(),
        ),
        mimetype="text/plain",
    )


@app.get("/developers")
def developers():
    return render_template(
        "developers.html",
        title="API and MCP",
        html_limit_mb=html_limit() / 1000000,
        storage_bytes=storage_quota(),
    )


@app.get("/openapi.json")
def openapi():
    from api_contract import specification

    return jsonify(
        specification(BASE, html_limit(), storage_quota(), configured_limits())
    )


from mcp_routes import register_mcp

register_mcp(
    app,
    db,
    limited,
    save_project,
    BASE,
    lambda: llms().get_data(as_text=True),
    lambda: openapi().get_json(),
    ICON_PNG,
    ICON_SVG,
    html_limit,
    publication_progress,
    author_delete,
    configured_limits,
)
