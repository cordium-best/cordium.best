"""Durable publication worker. Scale with docker compose --scale worker=N."""

import signal
import time

from app import db, BASE
from cache_invalidation import purge_pending
from publication_queue import process_one

running = True


def stop(signum, frame):
    global running
    running = False


signal.signal(signal.SIGTERM, stop)
signal.signal(signal.SIGINT, stop)

next_purge_check = 0
while running:
    processed = process_one(db)
    if time.monotonic() >= next_purge_check:
        purge_pending(db, BASE)
        next_purge_check = time.monotonic() + 1
    if not processed:
        time.sleep(0.05)
