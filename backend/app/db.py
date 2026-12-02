"""SQLite schema and connection helpers."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

SHANGHAI = ZoneInfo("Asia/Shanghai")

SCHEMA = """
CREATE TABLE IF NOT EXISTS sources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id TEXT NOT NULL UNIQUE,
    account TEXT NOT NULL,
    folder TEXT NOT NULL,
    uidvalidity INTEGER NOT NULL,
    uid INTEGER NOT NULL,
    subject TEXT NOT NULL,
    sent_at TEXT,
    received_at TEXT,
    body_text TEXT NOT NULL,
    links_json TEXT NOT NULL DEFAULT '[]',
    imported_at TEXT NOT NULL,
    extract_status TEXT NOT NULL DEFAULT 'pending',
    extract_error TEXT,
    extracted_at TEXT,
    UNIQUE (account, folder, uidvalidity, uid)
);

CREATE INDEX IF NOT EXISTS idx_sources_status ON sources (extract_status);

CREATE TABLE IF NOT EXISTS events (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    category TEXT,
    start_at TEXT,
    start_ts REAL,
    end_at TEXT,
    registration_deadline TEXT,
    venue TEXT,
    eligibility_text TEXT,
    registration_url TEXT,
    review_status TEXT NOT NULL DEFAULT 'ready',
    review_reasons_json TEXT NOT NULL DEFAULT '[]',
    lifecycle_status TEXT NOT NULL DEFAULT 'scheduled',
    user_status TEXT NOT NULL DEFAULT 'undecided',
    evidence_json TEXT NOT NULL DEFAULT '[]',
    match_info_json TEXT NOT NULL DEFAULT '{}',
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_events_start ON events (start_ts);
CREATE INDEX IF NOT EXISTS idx_events_category ON events (category);

CREATE TABLE IF NOT EXISTS event_sources (
    event_id TEXT NOT NULL,
    source_id TEXT NOT NULL,
    PRIMARY KEY (event_id, source_id),
    FOREIGN KEY (event_id) REFERENCES events (id) ON DELETE CASCADE,
    FOREIGN KEY (source_id) REFERENCES sources (source_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS sync_runs (
    id TEXT PRIMARY KEY,
    mode TEXT NOT NULL,
    status TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    error_code TEXT,
    error_message TEXT,
    sources_seen INTEGER NOT NULL DEFAULT 0,
    events_written INTEGER NOT NULL DEFAULT 0
);
"""


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).astimezone(SHANGHAI).isoformat(timespec="seconds")


def to_timestamp(value: str | None) -> float | None:
    """Parse an ISO 8601 string into an epoch second, or return None."""
    if not value:
        return None
    text = value.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=SHANGHAI)
    return parsed.timestamp()


def connect(db_path: Path | str) -> sqlite3.Connection:
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=30, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    conn.commit()
