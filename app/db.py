"""Tiny SQLite log of every review, so you can show real usage numbers in your README."""
import sqlite3
from contextlib import closing

from .config import settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    repo TEXT NOT NULL,
    pr_number INTEGER NOT NULL,
    status TEXT NOT NULL,
    num_comments INTEGER DEFAULT 0,
    steps INTEGER DEFAULT 0,
    input_tokens INTEGER DEFAULT 0,
    output_tokens INTEGER DEFAULT 0,
    duration_s REAL DEFAULT 0,
    error TEXT
);
"""


def _connect():
    conn = sqlite3.connect(settings.db_path)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with closing(_connect()) as conn, conn:
        conn.executescript(SCHEMA)


def log_review(repo, pr_number, status, num_comments=0, steps=0,
               input_tokens=0, output_tokens=0, duration_s=0.0, error=None) -> None:
    with closing(_connect()) as conn, conn:
        conn.execute(
            "INSERT INTO reviews (repo, pr_number, status, num_comments, steps, input_tokens,"
            " output_tokens, duration_s, error) VALUES (?,?,?,?,?,?,?,?,?)",
            (repo, pr_number, status, num_comments, steps, input_tokens, output_tokens, duration_s, error),
        )


def get_stats() -> dict:
    with closing(_connect()) as conn:
        totals = conn.execute(
            "SELECT COUNT(*) AS reviews, COUNT(DISTINCT repo) AS repos,"
            " COALESCE(SUM(num_comments),0) AS comments,"
            " ROUND(COALESCE(AVG(duration_s),0),1) AS avg_seconds,"
            " COALESCE(SUM(input_tokens),0) AS input_tokens,"
            " COALESCE(SUM(output_tokens),0) AS output_tokens"
            " FROM reviews WHERE status='ok'"
        ).fetchone()
        recent = conn.execute(
            "SELECT created_at, repo, pr_number, status, num_comments, duration_s"
            " FROM reviews ORDER BY id DESC LIMIT 10"
        ).fetchall()
    return {"totals": dict(totals), "recent": [dict(r) for r in recent]}
