"""SQLite v0.1 -> v0.2 backup, migration, and restart checks."""

from __future__ import annotations

import json
import sqlite3

from app.db import SCHEMA, connect, init_db
from app.fixtures import seed


def test_existing_legacy_db_is_backed_up_and_migrated(tmp_path):
    path = tmp_path / "legacy.db"
    conn = connect(path)
    conn.executescript(SCHEMA.split("CREATE TABLE IF NOT EXISTS items (")[0])
    conn.execute("INSERT INTO database_mode VALUES (1, 'fixture')")
    conn.commit()
    seed_source = {
        "id": "src_old", "event_id": "evt_old", "title": "Legacy activity",
    }
    conn.execute("INSERT INTO sources (source_id,account,folder,uidvalidity,uid,subject,body_text,imported_at) "
                 "VALUES (?, 'fixture','fixture',1,1,'subject','text','2026-12-01T00:00:00+08:00')",
                 (seed_source["id"],))
    conn.execute("INSERT INTO events (id,title,review_status,updated_at) "
                 "VALUES (?,?,'ready','2026-12-01T00:00:00+08:00')",
                 (seed_source["event_id"], seed_source["title"]))
    conn.execute("INSERT INTO event_sources (event_id,source_id) VALUES (?,?)",
                 (seed_source["event_id"], seed_source["id"]))
    conn.execute("UPDATE events SET evidence_json = ? WHERE id = ?",
                 (json.dumps([{"source_id": "forged", "field": "title", "quote": "text"}]),
                  seed_source["event_id"]))
    conn.commit()
    init_db(conn, "fixture")
    backup_path = tmp_path / "legacy.db.pre-items-v02.bak"
    assert backup_path.is_file()
    backup = sqlite3.connect(backup_path)
    assert backup.execute("SELECT title FROM events").fetchone()[0] == "Legacy activity"
    assert backup.execute("SELECT 1 FROM sqlite_master WHERE name='items'").fetchone() is None
    backup.close()
    item = conn.execute("SELECT id,revision FROM items").fetchone()
    assert tuple(item) == ("item_legacy_evt_old", 1)
    assert json.loads(conn.execute("SELECT evidence_json FROM items").fetchone()[0])[0]["source_id"] == "src_old"
    init_db(conn, "fixture")
    assert conn.execute("SELECT revision FROM items").fetchone()[0] == 1
    assert conn.execute("SELECT count(*) FROM items").fetchone()[0] == 1
    conn.close()


def test_fixture_reseed_and_legacy_change_keep_one_item(tmp_path):
    conn = connect(tmp_path / "fixture.db")
    seed(conn)
    assert conn.execute("SELECT count(*) FROM items").fetchone()[0] == 1
    seed(conn)
    assert conn.execute("SELECT count(*) FROM items").fetchone()[0] == 1
    conn.execute("UPDATE events SET title = 'Edited source title' WHERE id = 'fixture-event-001'")
    conn.commit()
    init_db(conn, "fixture")
    item = conn.execute("SELECT title,revision FROM items").fetchone()
    assert tuple(item) == ("Edited source title", 2)
    conn.close()
