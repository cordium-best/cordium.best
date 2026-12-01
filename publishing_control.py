"""Persistent admission controls; accepted jobs and existing pages keep working."""

import json
import math
import time
from datetime import datetime, timezone
from flask import jsonify


def read_control(connection):
    row = connection.execute(
        "SELECT value FROM settings WHERE key='publishing_control'"
    ).fetchone()
    return (
        json.loads(row["value"])
        if row
        else {"mode": "open", "start": None, "end": None, "message": ""}
    )


def publishing_state(connection, now=None):
    now = time.time() if now is None else now
    control = read_control(connection)
    start, end = control["start"], control["end"]
    paused = (control["mode"] == "paused" and (end is None or now < end)) or (
        control["mode"] == "scheduled" and start <= now < end
    )

    def iso(value):
        return (
            datetime.fromtimestamp(value, timezone.utc)
            .isoformat()
            .replace("+00:00", "Z")
            if value is not None
            else None
        )

    return {
        "paused": bool(paused),
        "scheduled_start": iso(start) if control["mode"] == "scheduled" else None,
        "resume_at": iso(end) if control["mode"] != "open" else None,
        "message": (
            control["message"]
            if paused and control["message"]
            else (
                "Publishing is paused by the administrator."
                if paused
                else "Publishing is available."
            )
        ),
        "retry_after_seconds": (
            max(1, math.ceil(end - now))
            if paused and end is not None
            else (60 if paused else 0)
        ),
    }


def block_response(connection):
    state = publishing_state(connection)
    if not state["paused"]:
        return None
    return (
        jsonify(
            error=state["message"],
            error_code="publishing_paused",
            resume_at=state["resume_at"],
        ),
        503,
        {"Retry-After": str(state["retry_after_seconds"])},
    )


def parse_control(form, now=None):
    now = time.time() if now is None else now
    mode = form.get("publishing_mode", "")
    if mode not in ("open", "paused", "scheduled"):
        raise ValueError("Choose open, paused or scheduled publishing.")
    message = form.get("publishing_message", "").strip()
    if len(message) > 160:
        raise ValueError("The public message must be 160 characters or fewer.")

    def timestamp(name):
        text = form.get(name + "_utc") or form.get(name, "")
        if not text:
            return None
        try:
            value = datetime.fromisoformat(text.replace("Z", "+00:00"))
            return int(
                value.replace(tzinfo=timezone.utc).timestamp()
                if value.tzinfo is None
                else value.timestamp()
            )
        except (ValueError, OverflowError, OSError):
            raise ValueError("Enter a valid date and time.") from None

    start = timestamp("pause_start") if mode == "scheduled" else None
    end = timestamp("pause_end") if mode != "open" else None
    if mode == "scheduled" and (start is None or end is None or end <= start):
        raise ValueError("A schedule needs a start time and a later resume time.")
    if end is not None and end <= now:
        raise ValueError("Choose a resume time in the future.")
    return {"mode": mode, "start": start, "end": end, "message": message}
