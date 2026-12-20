"""SQLite schema and connection helpers."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

SHANGHAI = ZoneInfo("Asia/Shanghai")

SCHEMA = """
CREATE TABLE IF NOT EXISTS local_source_connections (
    source_type TEXT PRIMARY KEY CHECK(source_type IN ('wechat','wecom')),
    config_json TEXT NOT NULL,
    automatic INTEGER NOT NULL DEFAULT 0,
    interval_seconds INTEGER NOT NULL DEFAULT 300,
    revision INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT NOT NULL DEFAULT '',
    run_floor INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS auto_source_connections (
    source_type TEXT PRIMARY KEY CHECK(source_type IN ('wechat','wecom')),
    config_json TEXT NOT NULL,
    automatic INTEGER NOT NULL DEFAULT 0,
    interval_seconds INTEGER NOT NULL DEFAULT 300,
    revision INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT NOT NULL DEFAULT '',
    run_floor INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS database_mode (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    mode TEXT NOT NULL CHECK (mode IN ('fixture', 'real'))
);
CREATE TABLE IF NOT EXISTS mail_attachments (
    source_id TEXT NOT NULL REFERENCES sources(source_id) ON DELETE CASCADE,
    attachment_id TEXT NOT NULL,
    metadata_json TEXT NOT NULL,
    PRIMARY KEY(source_id, attachment_id)
);
CREATE TABLE IF NOT EXISTS group_scopes (
    source_type TEXT NOT NULL,
    account TEXT NOT NULL,
    PRIMARY KEY(source_type,account)
);
CREATE TABLE IF NOT EXISTS source_groups (
    id TEXT PRIMARY KEY,
    source_type TEXT NOT NULL,
    account TEXT NOT NULL,
    folder TEXT NOT NULL,
    label TEXT NOT NULL,
    selected INTEGER NOT NULL DEFAULT 1,
    UNIQUE(source_type,account,folder)
);
CREATE TABLE IF NOT EXISTS sources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id TEXT NOT NULL UNIQUE,
    account TEXT NOT NULL,
    folder TEXT NOT NULL,
    uidvalidity INTEGER NOT NULL DEFAULT 0,
    uid INTEGER NOT NULL DEFAULT 0,
    source_type TEXT NOT NULL DEFAULT 'email',
    external_id TEXT NOT NULL DEFAULT '',
    channel_label TEXT NOT NULL DEFAULT '',
    subject TEXT NOT NULL DEFAULT '',
    sent_at TEXT,
    received_at TEXT,
    synced_at TEXT,
    body_text TEXT NOT NULL,
    links_json TEXT NOT NULL DEFAULT '[]',
    coverage_note TEXT NOT NULL DEFAULT '',
    content_hash TEXT,
    imported_at TEXT NOT NULL,
    extract_status TEXT NOT NULL DEFAULT 'pending',
    extract_error TEXT,
    extracted_at TEXT,
    UNIQUE (source_type, account, folder, external_id)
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
    connection_id TEXT NOT NULL DEFAULT 'email-primary',
    status TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    error_code TEXT,
    error_message TEXT,
    sources_seen INTEGER NOT NULL DEFAULT 0,
    events_written INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS items (
    id TEXT PRIMARY KEY,
    revision INTEGER NOT NULL DEFAULT 1 CHECK (revision > 0),
    kind TEXT NOT NULL,
    relevance TEXT NOT NULL,
    title TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    category TEXT,
    start_at TEXT,
    start_ts REAL,
    end_at TEXT,
    due_at TEXT,
    due_ts REAL,
    venue TEXT,
    eligibility_text TEXT,
    action_url TEXT,
    lifecycle_status TEXT NOT NULL DEFAULT 'active',
    review_status TEXT NOT NULL DEFAULT 'ready',
    review_reasons_json TEXT NOT NULL DEFAULT '[]',
    user_status TEXT NOT NULL DEFAULT 'undecided',
    evidence_json TEXT NOT NULL DEFAULT '[]',
    change_info_json TEXT,
    match_info_json TEXT NOT NULL DEFAULT '{}',
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_items_start ON items (start_ts);
CREATE INDEX IF NOT EXISTS idx_items_due ON items (due_ts);
CREATE INDEX IF NOT EXISTS idx_items_kind ON items (kind);
CREATE INDEX IF NOT EXISTS idx_items_user_status ON items (user_status);

CREATE TABLE IF NOT EXISTS item_sources (
    item_id TEXT NOT NULL,
    source_id TEXT NOT NULL,
    PRIMARY KEY (item_id, source_id),
    FOREIGN KEY (item_id) REFERENCES items(id) ON DELETE CASCADE,
    FOREIGN KEY (source_id) REFERENCES sources(source_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS preferences (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    interests_json TEXT NOT NULL DEFAULT '[]',
    goals_json TEXT NOT NULL DEFAULT '[]',
    background_text TEXT NOT NULL DEFAULT '',
    available_intervals_json TEXT NOT NULL DEFAULT '[]',
    quiet_hours_json TEXT NOT NULL DEFAULT '{"enabled":false,"start":"22:00","end":"08:00"}',
    commute_buffer_minutes INTEGER NOT NULL DEFAULT 15 CHECK (commute_buffer_minutes >= 0),
    timezone TEXT NOT NULL DEFAULT 'Asia/Shanghai',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS schedule_entries (
    id TEXT PRIMARY KEY,
    item_id TEXT,
    item_revision INTEGER,
    entry_type TEXT NOT NULL,
    title TEXT NOT NULL,
    start_at TEXT NOT NULL,
    start_ts REAL NOT NULL,
    end_at TEXT NOT NULL,
    end_ts REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'confirmed',
    review_reasons_json TEXT NOT NULL DEFAULT '[]',
    updated_at TEXT NOT NULL,
    FOREIGN KEY (item_id) REFERENCES items(id) ON DELETE RESTRICT
);
CREATE INDEX IF NOT EXISTS idx_schedule_start ON schedule_entries (start_ts);
CREATE INDEX IF NOT EXISTS idx_schedule_end ON schedule_entries (end_ts);

CREATE TABLE IF NOT EXISTS reminders (
    id TEXT PRIMARY KEY,
    item_id TEXT NOT NULL,
    schedule_id TEXT,
    item_revision INTEGER NOT NULL,
    channel TEXT NOT NULL,
    due_at TEXT NOT NULL,
    due_ts REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    delivery_status TEXT NOT NULL DEFAULT 'unknown',
    attempts INTEGER NOT NULL DEFAULT 0,
    next_attempt_at TEXT,
    last_error TEXT,
    idempotency_key TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_reminders_due ON reminders (status, next_attempt_at);
CREATE INDEX IF NOT EXISTS idx_reminders_item ON reminders (item_id);

CREATE TABLE IF NOT EXISTS notifications (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    item_id TEXT,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    created_at TEXT NOT NULL,
    read_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_notifications_created ON notifications (created_at);

CREATE TABLE IF NOT EXISTS change_candidates (
    id TEXT PRIMARY KEY,
    item_id TEXT NOT NULL,
    notice_item_revision INTEGER NOT NULL,
    change_type TEXT NOT NULL,
    related_item_ids_json TEXT NOT NULL DEFAULT '[]',
    reasons_json TEXT NOT NULL DEFAULT '[]',
    review_status TEXT NOT NULL DEFAULT 'needs_review',
    status TEXT NOT NULL DEFAULT 'pending',
    result_json TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    decided_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_change_candidates_item ON change_candidates (item_id);

CREATE TABLE IF NOT EXISTS web_push_subscriptions (
    id TEXT PRIMARY KEY,
    endpoint TEXT NOT NULL UNIQUE,
    p256dh TEXT NOT NULL,
    auth TEXT NOT NULL,
    expiration_time TEXT,
    status TEXT NOT NULL DEFAULT 'active',
    failure_count INTEGER NOT NULL DEFAULT 0,
    last_success_at TEXT,
    last_failure_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_web_push_subscriptions_status ON web_push_subscriptions (status);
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


def init_db(conn: sqlite3.Connection, mode: str | None = None) -> None:
    if mode is not None:
        if mode not in ("fixture", "real"):
            raise ValueError("database mode must be fixture or real")
        existing = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='database_mode'"
        ).fetchone()
        recorded = (
            conn.execute("SELECT mode FROM database_mode WHERE singleton = 1").fetchone()
            if existing else None
        )
        if recorded is not None and recorded["mode"] != mode:
            raise ValueError(f"database belongs to {recorded['mode']} mode; cannot open in {mode} mode")
        if recorded is None:
            tables = ("sources", "events", "event_sources", "sync_runs", "items", "item_sources")
            for table in tables:
                found = conn.execute(
                    f"SELECT name FROM sqlite_master WHERE type='table' AND name='{table}'"
                ).fetchone()
                if found and conn.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone():
                    raise ValueError(
                        "unmarked legacy database contains data; back it up and migrate "
                        "explicitly instead of mixing fixture and real records"
                    )
    from .item_migration import backup_before_items_upgrade, migrate_legacy_events
    from .personal_time import backup_before_personal_time_upgrade
    from .reminders import backup_before_reminders_upgrade
    from .change_candidates import backup_before_change_candidates_upgrade
    from .web_push import backup_before_web_push_upgrade
    from .source_migration import (
        backup_before_multisource_upgrade,
        backup_before_sync_connection_upgrade,
    )

    backup_before_items_upgrade(conn)
    backup_before_personal_time_upgrade(conn)
    backup_before_reminders_upgrade(conn)
    backup_before_change_candidates_upgrade(conn)
    backup_before_web_push_upgrade(conn)
    backup_before_multisource_upgrade(conn)
    backup_before_sync_connection_upgrade(conn)
    conn.executescript(SCHEMA)
    if mode is not None:
        row = conn.execute("SELECT mode FROM database_mode WHERE singleton = 1").fetchone()
        if row is None:
            conn.execute("INSERT INTO database_mode (singleton, mode) VALUES (1, ?)", (mode,))
        elif row["mode"] != mode:
            raise ValueError(
                f"database belongs to {row['mode']} mode; cannot open in {mode} mode"
            )
    conn.commit()
    migrate_legacy_events(conn)


def check_db_mode(conn: sqlite3.Connection, mode: str) -> None:
    """Fail closed on every request, including after a mode switch at runtime."""
    row = conn.execute("SELECT mode FROM database_mode WHERE singleton = 1").fetchone()
    if row is None or row["mode"] != mode:
        raise ValueError("database mode mismatch; do not mix fixture and real data")
