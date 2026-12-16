"""One-time upgrade of the legacy e-mail-only ``sources`` table."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from .sources import source_content_hash

NEW_TABLE_SQL = """
CREATE TABLE sources_new (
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
)
"""


def backup_before_multisource_upgrade(conn: sqlite3.Connection) -> Path | None:
    names = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "sources" not in names:
        return None
    columns = {row[1] for row in conn.execute("PRAGMA table_info(sources)")}
    if "source_type" in columns:
        return None
    db_file = conn.execute("PRAGMA database_list").fetchone()[2]
    if not db_file:
        raise ValueError("cannot upgrade in-memory database without backup")
    target = Path(db_file).with_name(Path(db_file).name + ".pre-multisource-v03.bak")
    if target.exists():
        raise ValueError(
            f"multi-source migration backup already exists: {target}; inspect manually"
        )
    backup = sqlite3.connect(str(target))
    try:
        conn.backup(backup)
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    finally:
        backup.close()
    _migrate(conn)
    return target


def _migrate(conn: sqlite3.Connection) -> None:
    if conn.in_transaction:
        conn.commit()
    old_rows = conn.execute("SELECT * FROM sources ORDER BY id").fetchall()
    conn.execute("PRAGMA foreign_keys=OFF")
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(NEW_TABLE_SQL)
        for row in old_rows:
            links = row["links_json"] or "[]"
            external_id = f"{row['uidvalidity']}:{row['uid']}"
            digest = source_content_hash(
                subject=row["subject"],
                sent_at=row["sent_at"],
                received_at=row["received_at"],
                body_text=row["body_text"],
                links=_links(links),
                channel_label=f"邮箱/{row['folder']}",
            )
            conn.execute(
                "INSERT INTO sources_new "
                "(id, source_id, account, folder, uidvalidity, uid, source_type, external_id, "
                "channel_label, subject, sent_at, received_at, synced_at, body_text, links_json, "
                "coverage_note, content_hash, imported_at, extract_status, extract_error, extracted_at) "
                "VALUES (?, ?, ?, ?, ?, ?, 'email', ?, ?, ?, ?, ?, NULL, ?, ?, '', ?, ?, ?, ?, ?)",
                (
                    row["id"], row["source_id"], row["account"], row["folder"],
                    row["uidvalidity"], row["uid"], external_id, f"邮箱/{row['folder']}",
                    row["subject"], row["sent_at"], row["received_at"], row["body_text"],
                    links, digest, row["imported_at"], row["extract_status"],
                    row["extract_error"], row["extracted_at"],
                ),
            )
        conn.execute("DROP TABLE sources")
        conn.execute("ALTER TABLE sources_new RENAME TO sources")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_sources_status ON sources (extract_status)")
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.execute("PRAGMA foreign_keys=ON")
    if conn.execute("PRAGMA foreign_key_check").fetchall():
        raise ValueError("multi-source migration left foreign-key violations")


def _links(raw: str) -> list[str]:
    import json

    try:
        value = json.loads(raw)
    except ValueError:
        return []
    return [item for item in value if isinstance(item, str)] if isinstance(value, list) else []


def backup_before_sync_connection_upgrade(conn: sqlite3.Connection) -> Path | None:
    names = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "sync_runs" not in names:
        return None
    columns = {row[1] for row in conn.execute("PRAGMA table_info(sync_runs)")}
    if "connection_id" in columns:
        return None
    db_file = conn.execute("PRAGMA database_list").fetchone()[2]
    if not db_file:
        raise ValueError("cannot upgrade in-memory database without backup")
    target = Path(db_file).with_name(Path(db_file).name + ".pre-sync-connections-v03.bak")
    if target.exists():
        raise ValueError(
            f"sync connection migration backup already exists: {target}; inspect manually"
        )
    backup = sqlite3.connect(str(target))
    try:
        conn.backup(backup)
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    finally:
        backup.close()
    if conn.in_transaction:
        conn.commit()
    conn.execute(
        "ALTER TABLE sync_runs ADD COLUMN connection_id TEXT NOT NULL DEFAULT 'email-primary'"
    )
    conn.commit()
    return target
