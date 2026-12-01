#!/usr/bin/env python3
"""Backfill line counts for live pages without printing or interpreting HTML."""

import os
import sqlite3


database = os.getenv("DATABASE", "/data/cordium.sqlite3")
connection = sqlite3.connect(database, timeout=60)
pages = 0

try:
    connection.execute("BEGIN IMMEDIATE")
    connection.execute(
        "CREATE TABLE IF NOT EXISTS project_line_counts ("
        "id TEXT PRIMARY KEY, lines INTEGER NOT NULL CHECK(lines >= 0))"
    )
    connection.execute(
        "CREATE TRIGGER IF NOT EXISTS project_line_counts_delete "
        "AFTER DELETE ON projects BEGIN "
        "DELETE FROM project_line_counts WHERE id=OLD.id; END"
    )

    cursor = connection.execute(
        "SELECT projects.id, projects.html FROM projects "
        "LEFT JOIN project_line_counts USING(id) "
        "WHERE project_line_counts.id IS NULL"
    )
    while batch := cursor.fetchmany(250):
        counts = []
        for project_id, html in batch:
            count = len((html or "").splitlines())
            counts.append((project_id, count))
            pages += 1
        connection.executemany(
            "INSERT OR IGNORE INTO project_line_counts(id, lines) VALUES(?, ?)",
            counts,
        )

    connection.commit()
    total_pages, total_lines = connection.execute(
        "SELECT count(*), coalesce(sum(lines), 0) FROM project_line_counts"
    ).fetchone()
except BaseException:
    connection.rollback()
    raise
finally:
    connection.close()

print(
    f"Backfilled {pages:,} pages; the live total is "
    f"{total_lines:,} lines across {total_pages:,} pages."
)
