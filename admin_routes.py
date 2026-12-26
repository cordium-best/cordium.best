"""Owner-only administration. No project editing or ID reuse paths exist here."""

import hashlib, hmac, math, secrets, time, os, re, shutil
from decimal import Decimal, InvalidOperation, ROUND_CEILING
from datetime import datetime, timezone
from functools import wraps
from publication_queue import storage_usage
from publishing_control import read_control, publishing_state, parse_control
import json
from service_limits import LIMIT_FIELDS, read_limits
from flask import (
    Blueprint,
    abort,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)


def register_admin(
    app,
    db,
    limited,
    base,
    username,
    password,
    key,
    storage_quota,
    html_limit,
    max_html_setting,
    data_directory,
):
    bp = Blueprint("admin", __name__, url_prefix="/admin")
    auth_tag = hmac.new(
        key.encode(), (username + "\0" + password).encode(), hashlib.sha256
    ).hexdigest()

    def equal(a, b):
        return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))

    def token_hash(token):
        return hashlib.sha256(token.encode()).hexdigest()

    @app.before_request
    def admin_context():
        if not (request.path == "/admin" or request.path.startswith("/admin/")):
            return
        g.admin_nonce = secrets.token_urlsafe(24)
        g.owner = None
        if request.content_length is not None and request.content_length > 16384:
            abort(413)
        sid = session.get("sid")
        if isinstance(sid, str):
            with db() as c:
                c.execute(
                    "DELETE FROM admin_sessions WHERE expires<=?", (int(time.time()),)
                )
                row = c.execute(
                    "SELECT * FROM admin_sessions WHERE token_hash=?",
                    (token_hash(sid),),
                ).fetchone()
            if (
                row
                and equal(row["auth_tag"], auth_tag)
                and row["expires"] > time.time()
            ):
                g.owner = row
            else:
                session.clear()

    def owner_required(f):
        @wraps(f)
        def wrapped(*args, **kwargs):
            if not g.owner:
                if request.method != "GET":
                    abort(401)
                return redirect(url_for("admin.login"), 303)
            return f(*args, **kwargs)

        return wrapped

    def csrf(action):
        seed = (
            g.owner["csrf"]
            if g.owner
            else session.setdefault("login_csrf", secrets.token_urlsafe(32))
        )
        return hmac.new(
            key.encode(), (seed + ":" + action).encode(), hashlib.sha256
        ).hexdigest()

    @app.context_processor
    def admin_template_context():
        if request.path == "/admin" or request.path.startswith("/admin/"):
            return {
                "csrf": csrf,
                "nonce": getattr(g, "admin_nonce", ""),
                "owner": username,
            }
        return {}

    def verify(action):
        origin = request.headers.get("Origin")
        if origin is not None and origin != base:
            abort(403)
        if request.headers.get("Sec-Fetch-Site") == "cross-site":
            abort(403)
        if not equal(request.form.get("csrf", ""), csrf(action)):
            abort(403)

    def rotate(c):
        c.execute(
            "UPDATE admin_sessions SET csrf=? WHERE token_hash=?",
            (secrets.token_urlsafe(32), g.owner["token_hash"]),
        )

    def render(template, **context):
        return render_template(
            "admin/" + template,
            nonce=g.admin_nonce,
            owner=username,
            csrf=csrf,
            **context,
        )

    @bp.app_template_filter("filesize")
    def filesize(value):
        if value >= 1000000000000:
            return f"{value/1000000000000:.1f} TB"
        if value >= 1000000000:
            return f"{value/1000000000:.1f} GB"
        if value >= 1000000:
            return f"{value/1000000:.1f} MB"
        if value >= 1000:
            return f"{value/1000:.1f} KB"
        return f"{value:,} B"

    @bp.app_template_filter("megabytes")
    def megabytes(value):
        text = format(Decimal(value) / 1000000, "f")
        return text.rstrip("0").rstrip(".") if "." in text else text

    @bp.app_template_filter("utcdate")
    def utcdate(value):
        return datetime.fromtimestamp(value, timezone.utc).strftime(
            "%d %b %Y · %H:%M UTC"
        )

    def snapshot(c):
        ids = [r["id"] for r in c.execute("SELECT id FROM projects ORDER BY id")]
        return len(ids), hashlib.sha256("\n".join(ids).encode()).hexdigest()

    @bp.route("/login", methods=["GET", "POST"])
    def login():
        if g.owner:
            return redirect(url_for("admin.panel"), 303)
        error = None
        if request.method == "POST":
            limited("admin-login", 10, 900)
            verify("login")
            # Evaluate both comparisons without revealing which credential was wrong.
            valid_user = equal(request.form.get("username", ""), username)
            valid_password = equal(request.form.get("password", ""), password)
            if valid_user and valid_password:
                sid = secrets.token_urlsafe(32)
                with db() as c:
                    c.execute(
                        "DELETE FROM admin_sessions WHERE expires<=?",
                        (int(time.time()),),
                    )
                    c.execute(
                        "INSERT INTO admin_sessions VALUES(?,?,?,?)",
                        (
                            token_hash(sid),
                            secrets.token_urlsafe(32),
                            int(time.time()) + 1800,
                            auth_tag,
                        ),
                    )
                session.clear()
                session["sid"] = sid
                session.permanent = True
                return redirect(url_for("admin.panel"), 303)
            error = "The username or password is incorrect."
        return render("login.html", error=error), 401 if error else 200

    @bp.post("/logout")
    @owner_required
    def logout():
        verify("logout")
        with db() as c:
            c.execute(
                "DELETE FROM admin_sessions WHERE token_hash=?",
                (g.owner["token_hash"],),
            )
        session.clear()
        return redirect(url_for("admin.login"), 303)

    @bp.get("")
    @bp.get("/")
    @owner_required
    def panel():
        query = request.args.get("q", "").strip()[:120]
        order = request.args.get("sort", "newest")
        sorts = {
            "newest": "created DESC,id DESC",
            "oldest": "created ASC,id ASC",
            "largest": "bytes DESC,id",
            "title": "title COLLATE NOCASE,id",
        }
        if order not in sorts:
            order = "newest"
        pattern = (
            "%"
            + query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            + "%"
        )
        where = (
            " WHERE title LIKE ? ESCAPE '\\' OR id LIKE ? ESCAPE '\\'" if query else ""
        )
        args = (pattern, pattern) if query else ()
        with db() as c:
            total, size = c.execute(
                "SELECT count(*),coalesce(sum(bytes),0) FROM projects"
            ).fetchone()
            reserved = c.execute("SELECT count(*) FROM project_ids").fetchone()[0]
            matches = c.execute(
                "SELECT count(*) FROM projects" + where, args
            ).fetchone()[0]
            pages = max(1, math.ceil(matches / 20))
            page = min(max(1, request.args.get("page", 1, type=int)), pages)
            rows = c.execute(
                "SELECT id,title,bytes,created FROM projects"
                + where
                + " ORDER BY "
                + sorts[order]
                + " LIMIT 20 OFFSET ?",
                args + ((page - 1) * 20,),
            ).fetchall()
        return render(
            "panel.html",
            rows=rows,
            total=total,
            size=size,
            reserved=reserved,
            query=query,
            sort=order,
            page=page,
            pages=pages,
            matches=matches,
            quota=storage_quota(),
        )

    @bp.post("/publishing")
    @owner_required
    def publishing():
        verify("publishing")
        limited("admin-publishing", 20, 900)
        if not equal(request.form.get("password", ""), password):
            return (
                render(
                    "error.html",
                    title="Password required",
                    message="Your password is incorrect. Publishing availability was not changed.",
                    status=403,
                ),
                403,
            )
        try:
            control = parse_control(request.form)
        except ValueError as error:
            return (
                render(
                    "error.html",
                    title="Check the publishing schedule",
                    message=str(error),
                    status=400,
                ),
                400,
            )
        with db() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "INSERT INTO settings(key,value) VALUES('publishing_control',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (json.dumps(control),),
            )
            connection.execute(
                "INSERT INTO cache_purges(id,created) VALUES('@settings',?) ON CONFLICT(id) DO UPDATE SET created=excluded.created,completed=NULL,attempts=0,next_attempt=0",
                (time.time(),),
            )
            rotate(connection)
        flash(
            "Publishing availability saved. Existing pages and accepted uploads remain available.",
            "success",
        )
        return redirect(url_for("admin.settings"), 303)

    @bp.route("/settings", methods=["GET", "POST"])
    @owner_required
    def settings():
        error = None
        status = 200
        units = {
            "GB": 1000000000,
            "MB": 1000000,
            "TB": 1000000000000,
            "GiB": 1073741824,
            "MiB": 1048576,
            "TiB": 1099511627776,
            "B": 1,
        }
        if request.method == "POST":
            verify("settings")
            limited("admin-settings", 6, 900)
            amount = request.form.get("storage_amount", "").strip()
            unit = request.form.get("storage_unit", "")
            decimal_units = request.form.get("size_units") == "decimal"
            html_factor = 1000000 if decimal_units else 1048576
            html_amount = request.form.get(
                "html_amount",
                format(
                    (Decimal(html_limit()) / html_factor).quantize(
                        Decimal("0.000001"), rounding=ROUND_CEILING
                    ),
                    "f",
                ),
            ).strip()
            rate_changes = {}
            rate_error = None
            for field in LIMIT_FIELDS:
                if field["key"] not in request.form:
                    continue
                raw = request.form[field["key"]].strip()
                factor = (
                    1000000
                    if decimal_units and field["factor"] > 1
                    else field["factor"]
                )
                pattern = (
                    r"[0-9]{1,8}(?:\.[0-9]{1,6})?" if factor > 1 else r"[0-9]{1,8}"
                )
                value = Decimal(raw) * factor if re.fullmatch(pattern, raw) else None
                if (
                    value is None
                    or value != int(value)
                    or not field["minimum"] * field["factor"]
                    <= value
                    <= field["maximum"] * field["factor"]
                ):
                    rate_error = (
                        f"{field['label']}: enter a value within the displayed range."
                    )
                    break
                rate_changes["rate_" + field["key"]] = int(value)
            if not equal(request.form.get("password", ""), password):
                error = "Your password is incorrect. Settings were not changed."
                status = 403
            elif rate_error:
                error = rate_error
                status = 400
            elif unit not in units or not re.fullmatch(
                r"[0-9]{1,19}(?:\.[0-9]{1,12})?", amount
            ):
                error = (
                    "Enter a positive storage amount with up to twelve decimal places."
                )
                status = 400
            elif (
                not re.fullmatch(r"[0-9]{1,9}(?:\.[0-9]{1,6})?", html_amount)
                or not 1 <= Decimal(html_amount) * html_factor <= max_html_setting
            ):
                error = "Choose a per-page limit between 1 byte and 32 MB."
                status = 400
            else:
                html_value = int(Decimal(html_amount) * html_factor)
                try:
                    value = int(Decimal(amount) * units[unit])
                except (InvalidOperation, ValueError, OverflowError):
                    value = 0
                if not 1 <= value <= 9223372036854775807:
                    error = "Choose a quota between 1 byte and the supported 64-bit storage limit."
                    status = 400
                else:
                    with db() as c:
                        c.execute("BEGIN IMMEDIATE")
                        used = storage_usage(c)["charged_bytes"]
                        if value < used:
                            error = "The quota cannot be lower than live and queued HTML. No publications were removed."
                            status = 409
                        else:
                            c.execute(
                                "INSERT INTO settings(key,value) VALUES('max_storage_bytes',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                                (str(value),),
                            )
                            c.execute(
                                "INSERT INTO settings(key,value) VALUES('max_html_bytes',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                                (str(html_value),),
                            )
                            c.executemany(
                                "INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                                [
                                    (name, str(amount))
                                    for name, amount in rate_changes.items()
                                ],
                            )
                            c.execute(
                                "INSERT INTO cache_purges(id,created) VALUES('@settings',?) ON CONFLICT(id) DO UPDATE SET created=excluded.created,completed=NULL,attempts=0,next_attempt=0",
                                (time.time(),),
                            )
                            rotate(c)
                    if error is None:
                        flash(
                            "Settings saved. Limits are active immediately; public documentation refreshes as edge caches are purged.",
                            "success",
                        )
                        return redirect(url_for("admin.settings"), 303)
        quota = storage_quota()
        with db() as c:
            used = storage_usage(c)["charged_bytes"]
            active_limits = read_limits(c)
            availability = read_control(c)
            availability_state = publishing_state(c)
        selected = "B"
        display = str(quota)
        for name in ("TB", "GB", "MB"):
            factor = units[name]
            if quota < factor:
                continue
            candidate = Decimal(quota) / factor
            if int(candidate * factor) == quota:
                selected = name
                text = format(candidate, "f")
                display = text.rstrip("0").rstrip(".") if "." in text else text
                break
        return (
            render(
                "settings.html",
                error=error,
                quota=quota,
                used=used,
                free=shutil.disk_usage(data_directory).free,
                storage_amount=display,
                storage_unit=selected,
                availability=availability,
                availability_state=availability_state,
                rate_fields=LIMIT_FIELDS,
                active_limits=active_limits,
                html_amount=megabytes(html_limit()),
            ),
            status,
        )

    @bp.route("/delete/<slug>", methods=["GET", "POST"])
    @owner_required
    def delete(slug):
        if (
            len(slug) != 12
            or not slug.isascii()
            or not slug.isalnum()
            or slug.lower() != slug
        ):
            abort(404)
        with db() as c:
            row = c.execute(
                "SELECT id,title,bytes,created FROM projects WHERE id=?", (slug,)
            ).fetchone()
        if not row:
            abort(404)
        if request.method == "POST":
            verify("delete:" + slug)
            if request.form.get("confirm") != "delete":
                abort(400)
            with db() as c:
                c.execute("BEGIN IMMEDIATE")
                c.execute("DELETE FROM projects WHERE id=?", (slug,))
                c.execute(
                    "INSERT OR IGNORE INTO cache_purges(id,created) VALUES(?,?)",
                    (slug, time.time()),
                )
                rotate(c)
            flash("Project deleted. Its link remains permanently reserved.", "success")
            return redirect(url_for("admin.panel"), 303)
        return render("delete.html", project=row)

    @bp.route("/delete-all", methods=["GET", "POST"])
    @owner_required
    def delete_all():
        error = None
        status = 200
        if request.method == "POST":
            limited("admin-reauth", 6, 900)
            submitted = request.form.get("snapshot", "")
            verify("delete-all:" + submitted)
            if not equal(request.form.get("password", ""), password):
                error = "Your password is incorrect. Nothing was deleted."
                status = 403
            elif request.form.get("confirmation") != "DELETE ALL":
                error = "Type DELETE ALL exactly to confirm. Nothing was deleted."
                status = 400
            else:
                with db() as c:
                    c.execute("BEGIN IMMEDIATE")
                    count, current = snapshot(c)
                    if not equal(submitted, current):
                        error = "The project list changed. Review the new total and confirm again."
                        status = 409
                    else:
                        c.execute(
                            "INSERT OR IGNORE INTO cache_purges(id,created) SELECT id,? FROM projects",
                            (time.time(),),
                        )
                        c.execute("DELETE FROM projects")
                        rotate(c)
                        # Revoke any other owner sessions after a bulk destructive operation.
                        c.execute(
                            "DELETE FROM admin_sessions WHERE token_hash<>?",
                            (g.owner["token_hash"],),
                        )
                if error is None:
                    flash(
                        f"{count:,} projects deleted. All previous links remain reserved.",
                        "success",
                    )
                    return redirect(url_for("admin.panel"), 303)
        with db() as c:
            count, current = snapshot(c)
        return (
            render("delete_all.html", count=count, snapshot=current, error=error),
            status,
        )

    @bp.errorhandler(400)
    @bp.errorhandler(401)
    @bp.errorhandler(403)
    @bp.errorhandler(404)
    @bp.errorhandler(429)
    def admin_error(error):
        messages = {
            400: (
                "Check your confirmation",
                "The request was not valid. Return to projects and try again.",
            ),
            401: ("Sign in again", "Your owner session is missing or has expired."),
            403: (
                "Request not verified",
                "This form could not be verified. Refresh the page before trying again.",
            ),
            404: (
                "Project unavailable",
                "This project does not exist or has already been deleted.",
            ),
            429: (
                "Please wait",
                "Too many attempts. Try again after the rate limit resets.",
            ),
        }
        title, message = messages[error.code]
        response = app.make_response(
            (
                render(
                    "error.html",
                    title=title,
                    message=message,
                    status=error.code,
                ),
                error.code,
            )
        )
        if error.code == 429:
            response.headers["Retry-After"] = (
                error.description if error.description.isdigit() else "900"
            )
        return response

    app.register_blueprint(bp)
