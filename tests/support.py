"""Small worker harness for legacy request/response regression suites."""

import atexit
import threading
import time

from publication_queue import process_one
from flask.testing import FlaskClient


def start_workers(database, app):
    class WaitingClient(FlaskClient):
        def open(self, *args, **kwargs):
            kwargs.setdefault("headers", {}).setdefault("Prefer", "wait=1")
            return super().open(*args, **kwargs)

    app.test_client_class = WaitingClient
    stopped = threading.Event()

    def run():
        while not stopped.is_set():
            if not process_one(database):
                stopped.wait(0.01)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()

    def stop():
        stopped.set()
        thread.join(timeout=5)

    atexit.register(stop)
    return stop
