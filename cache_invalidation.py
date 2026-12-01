"""Retryable deletion invalidation with a zone-scoped purge credential."""

import json
import os
import random
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

ZONE_ID = "6c747e657d37c08e71c461705bd46088"


def purge_pending(database, base):
    credential_path = "/run/secrets/cache-purge-token"
    if not os.path.isfile(credential_path):
        return False
    with database() as connection:
        connection.execute("BEGIN IMMEDIATE")
        jobs = connection.execute(
            "SELECT id, attempts, created FROM cache_purges WHERE completed IS NULL AND next_attempt <= ? LIMIT 30",
            (time.time(),),
        ).fetchall()
        connection.executemany(
            "UPDATE cache_purges SET next_attempt=? WHERE id=?",
            [(time.time() + 30, job["id"]) for job in jobs],
        )
    if not jobs:
        return False
    with open(credential_path) as credential_file:
        credential = credential_file.read().strip()
    request = urllib.request.Request(
        "https://api.cloudflare.com/client/v4/zones/" + ZONE_ID + "/purge_cache",
        data=json.dumps(
            {
                "prefixes": [
                    urlsplit(base).netloc
                    + "/"
                    + ("" if job["id"] == "@settings" else job["id"])
                    for job in jobs
                ]
            }
        ).encode(),
        headers={
            "Authorization": "Bearer " + credential,
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            if not json.load(response).get("success"):
                raise ValueError("Cache invalidation was not acknowledged")
    except (urllib.error.URLError, ValueError, TimeoutError):
        with database() as connection:
            for job in jobs:
                delay = min(300, 2 ** min(job["attempts"] + 1, 9)) + random.random()
                connection.execute(
                    "UPDATE cache_purges SET attempts=attempts+1,next_attempt=? WHERE id=? AND created=? AND completed IS NULL",
                    (time.time() + delay, job["id"], job["created"]),
                )
        return False
    with database() as connection:
        connection.executemany(
            "UPDATE cache_purges SET completed=? WHERE id=? AND created=?",
            [(time.time(), job["id"], job["created"]) for job in jobs],
        )
    return True
