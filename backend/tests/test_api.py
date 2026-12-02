"""API behaviour: fixture mode, errors, ordering and filters."""

from __future__ import annotations

from datetime import datetime, timedelta

from app.db import SHANGHAI, connect
from app.fixtures import seed


def test_fixture_seed_provides_events_and_full_source(client):
    assert seed(connect(client.app.state.settings.db_path)).get("event_id")

    payload = client.get("/api/events").json()
    assert payload["total"] == 1
    assert payload["items"][0]["id"] == "fixture-event-001"
    assert payload["last_sync_at"] is None  # fixture data never fakes a sync time
    assert payload["mode"] == "fixture"

    detail = client.get("/api/events/fixture-event-001").json()
    assert detail["source_ids"] == ["fixture-mail-001"]
    assert detail["category"] == "讲座"

    source = client.get("/api/sources/fixture-mail-001").json()
    assert "body_text" in source and "合成开发数据" in source["body_text"]
    assert source["links"] == ["https://example.invalid/registration/demo-001"]
    assert source["sent_at"] == "2026-11-30T10:00:00+08:00"
    assert source["received_at"] == "2026-11-30T10:01:00+08:00"


def test_missing_records_return_404_with_error_body(client):
    event = client.get("/api/events/nope")
    assert event.status_code == 404
    assert event.json()["error"]["code"] == "EVENT_NOT_FOUND"

    source = client.get("/api/sources/nope")
    assert source.status_code == 404
    assert source.json()["error"]["code"] == "SOURCE_NOT_FOUND"


def test_sync_is_disabled_in_fixture_mode(client):
    response = client.post("/api/sync")
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "SYNC_DISABLED"


def test_sync_status_is_idle_before_any_run(client):
    payload = client.get("/api/sync/status").json()
    assert payload["status"] == "idle"
    assert payload["pending_count"] == 0
    assert payload["error"] is None


def _insert_event(conn, event_id, title, start_at, category="讲座"):
    from app.db import to_timestamp, utc_now_iso

    conn.execute(
        "INSERT INTO events (id, title, category, start_at, start_ts, review_status, updated_at) "
        "VALUES (?, ?, ?, ?, ?, 'ready', ?)",
        (event_id, title, category, start_at, to_timestamp(start_at), utc_now_iso()),
    )
    conn.commit()


def test_unknown_start_at_sorts_after_known_future_events(client):
    conn = connect(client.app.state.settings.db_path)
    future = (datetime.now(SHANGHAI) + timedelta(days=2)).isoformat(timespec="seconds")
    later = (datetime.now(SHANGHAI) + timedelta(days=9)).isoformat(timespec="seconds")
    _insert_event(conn, "evt_b", "B later", later)
    _insert_event(conn, "evt_a", "A sooner", future)
    _insert_event(conn, "evt_x", "X unknown", None, category="未知")
    conn.close()

    ids = [item["id"] for item in client.get("/api/events").json()["items"]]
    assert ids == ["evt_a", "evt_b", "evt_x"]


def test_explicit_range_skips_unknown_start(client):
    conn = connect(client.app.state.settings.db_path)
    _insert_event(conn, "evt_y", "Y known", "2026-12-10T10:00:00+08:00")
    _insert_event(conn, "evt_u", "U unknown", None)
    conn.close()

    payload = client.get("/api/events", params={"from": "2026-12-01T00:00:00+08:00"}).json()
    assert [item["id"] for item in payload["items"]] == ["evt_y"]
    assert payload["total"] == 1


def test_from_is_inclusive_and_to_is_exclusive(client):
    conn = connect(client.app.state.settings.db_path)
    _insert_event(conn, "evt_in", "in", "2026-12-10T10:00:00+08:00")
    _insert_event(conn, "evt_out", "out", "2026-12-11T10:00:00+08:00")
    conn.close()

    payload = client.get(
        "/api/events",
        params={"from": "2026-12-10T10:00:00+08:00", "to": "2026-12-11T10:00:00+08:00"},
    ).json()
    assert [item["id"] for item in payload["items"]] == ["evt_in"]


def test_search_and_category_filters(client):
    conn = connect(client.app.state.settings.db_path)
    _insert_event(conn, "evt_1", "摄影工作坊", "2026-12-20T10:00:00+08:00", category="工作坊")
    _insert_event(conn, "evt_2", "摄影比赛", "2026-12-21T10:00:00+08:00", category="比赛")
    conn.close()

    by_q = client.get("/api/events", params={"q": "摄影"}).json()
    assert by_q["total"] == 2
    by_category = client.get("/api/events", params={"category": "比赛"}).json()
    assert [item["id"] for item in by_category["items"]] == ["evt_2"]
    by_both = client.get("/api/events", params={"q": "摄影", "category": "工作坊"}).json()
    assert [item["id"] for item in by_both["items"]] == ["evt_1"]
