"""Seed the demo database from the shared synthetic fixtures.

Usage (from backend/):
    python -m app.fixtures            # import the two sample files
    python -m app.fixtures --reset    # remove only fixture rows, then import

Fixture rows are tagged ``account='fixture'``. They are for API demos only and
never count as a real mailbox sync or as C's extraction result, so no real
``sync_runs`` success time is written.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

from .db import connect, init_db, to_timestamp, utc_now_iso
from .config import load_settings
from .sources import source_content_hash

FIXTURE_ACCOUNT = "fixture"
FIXTURE_FOLDER = "fixture"


def repo_fixtures_dir() -> Path:
    return Path(__file__).resolve().parents[2] / "fixtures"


def _remove_fixture_rows(conn: sqlite3.Connection) -> None:
    conn.execute(
        "DELETE FROM event_sources WHERE source_id IN "
        "(SELECT source_id FROM sources WHERE account = ?)",
        (FIXTURE_ACCOUNT,),
    )
    conn.execute("DELETE FROM sources WHERE account = ?", (FIXTURE_ACCOUNT,))
    conn.execute("DELETE FROM items WHERE id LIKE 'item_legacy_fixture-%' "
                 "AND id NOT IN (SELECT item_id FROM schedule_entries WHERE item_id IS NOT NULL)")
    conn.execute("DELETE FROM events WHERE id LIKE 'fixture-%' AND id NOT IN (SELECT event_id FROM event_sources)")
    conn.commit()


def seed(conn: sqlite3.Connection, fixtures_dir: Path | None = None) -> dict[str, str]:
    init_db(conn, "fixture")
    directory = fixtures_dir or repo_fixtures_dir()
    mail = json.loads((directory / "mail.sample.json").read_text(encoding="utf-8"))
    event = json.loads((directory / "event.sample.json").read_text(encoding="utf-8"))

    _remove_fixture_rows(conn)
    fixture_links = list(mail.get("links", []))
    digest = source_content_hash(
        subject=mail["subject"], sent_at=mail.get("sent_at"),
        received_at=mail.get("received_at"), body_text=mail["body_text"],
        links=fixture_links, channel_label="邮箱/fixture",
    )
    conn.execute(
        """
        INSERT INTO sources (source_id, account, folder, uidvalidity, uid, source_type,
                             external_id, channel_label, subject,
                             sent_at, received_at, body_text, links_json, content_hash,
                             imported_at, extract_status, extracted_at)
        VALUES (?, ?, ?, 1, 1, 'email', '1:1', '邮箱/fixture', ?, ?, ?, ?, ?, ?, ?, 'fixture', ?)
        """,
        (
            mail["source_id"],
            FIXTURE_ACCOUNT,
            FIXTURE_FOLDER,
            mail["subject"],
            mail.get("sent_at"),
            mail.get("received_at"),
            mail["body_text"],
            json.dumps(fixture_links, ensure_ascii=False),
            digest,
            utc_now_iso(),
            utc_now_iso(),
        ),
    )
    conn.execute(
        """
        INSERT INTO events (id, title, category, start_at, start_ts, end_at,
                            registration_deadline, venue, eligibility_text, registration_url,
                            review_status, review_reasons_json, lifecycle_status,
                            evidence_json, match_info_json, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            event["id"],
            event["title"],
            event.get("category"),
            event.get("start_at"),
            to_timestamp(event.get("start_at")),
            event.get("end_at"),
            event.get("registration_deadline"),
            event.get("venue"),
            event.get("eligibility_text"),
            event.get("registration_url"),
            event.get("review_status", "ready"),
            json.dumps(event.get("review_reasons", []), ensure_ascii=False),
            event.get("lifecycle_status", "scheduled"),
            json.dumps(event.get("evidence", []), ensure_ascii=False),
            json.dumps(event.get("match_info", {}), ensure_ascii=False),
            event.get("updated_at") or utc_now_iso(),
        ),
    )
    conn.execute(
        "INSERT OR IGNORE INTO event_sources (event_id, source_id) VALUES (?, ?)",
        (event["id"], mail["source_id"]),
    )
    conn.commit()
    from .item_migration import migrate_legacy_events

    migrate_legacy_events(conn)
    return {"source_id": mail["source_id"], "event_id": event["id"]}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Import the synthetic fixtures")
    parser.add_argument("--reset", action="store_true", help="delete fixture rows first")
    parser.add_argument("--db", default=None, help="override the database path")
    parser.add_argument("--fixtures", default=None, help="override the fixtures directory")
    args = parser.parse_args(argv)

    settings = load_settings(args.db)
    if not settings.fixture_mode:
        parser.error("set CAMPUS_RADAR_MODE=fixture before importing demo data")
    conn = connect(settings.db_path)
    init_db(conn, "fixture")
    if args.reset:
        _remove_fixture_rows(conn)
    result = seed(conn, Path(args.fixtures) if args.fixtures else None)
    print(f"fixture rows imported into {settings.db_path}")
    print(f"  source_id = {result['source_id']}")
    print(f"  event_id  = {result['event_id']}")
    print("note: these rows are demo data, not a real sync or extraction result")
    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
