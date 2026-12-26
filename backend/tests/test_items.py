"""v0.2 items API and legacy projection checks."""

from __future__ import annotations

from app.db import connect
from app.fixtures import seed


def test_fixture_projects_to_items_and_preserves_legacy(client):
    conn = connect(client.app.state.settings.db_path)
    seed(conn)
    conn.close()
    response = client.get("/api/items")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 1
    item = payload["items"][0]
    assert item["id"] == "item_legacy_fixture-event-001"
    assert item["revision"] == 1
    assert item["kind"] == "activity"
    assert item["due_at"] == "2026-12-01T18:00:00+08:00"
    assert item["source_ids"] == ["fixture-mail-001"]
    summaries = item["source_summaries"]
    assert len(summaries) == 1
    assert summaries[0]["source_id"] == "fixture-mail-001"
    assert summaries[0]["source_type"] == "email"
    assert set(summaries[0]) == {"source_id", "source_type", "sent_at"}
    assert client.get(f"/api/items/{item['id']}").json()["source_summaries"] == summaries
    assert client.get("/api/events").json()["total"] == 1


def test_items_filters_and_status_update_do_not_bump_revision(client):
    conn = connect(client.app.state.settings.db_path)
    seed(conn)
    conn.close()
    assert client.get("/api/items", params={"kind": "learning_task"}).json()["total"] == 0
    assert client.get("/api/items", params={"q": "创意讲座"}).json()["total"] == 1
    item_id = client.get("/api/items").json()["items"][0]["id"]
    response = client.patch(f"/api/items/{item_id}/user-status", json={"user_status": "interested"})
    assert response.status_code == 200
    assert response.json()["user_status"] == "interested"
    assert response.json()["revision"] == 1
    assert client.get(f"/api/events/fixture-event-001").json()["user_status"] == "interested"


def test_items_reject_invalid_filters_and_missing_status_target(client):
    assert client.get("/api/items", params={"kind": "bogus"}).status_code == 422
    invalid = client.get("/api/items", params={"from": "not-a-date"})
    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "INVALID_TIME_RANGE"
    assert client.get("/api/items", params={"from": "2026-12-02T00:00:00+08:00",
                                            "to": "2026-12-01T00:00:00+08:00"}).status_code == 422
    assert client.patch("/api/items/nope/user-status", json={"user_status": "interested"}).status_code == 404
    assert client.patch("/api/items/nope/user-status", json={"user_status": "bogus"}).status_code == 422


def test_shared_id_keeps_items_and_events_status_in_step(client):
    """A v0.2 activity shares its id with the legacy projection."""
    from app.item_store import save_items_for_source
    from app.store import upsert_source

    conn = connect(client.app.state.settings.db_path)
    row = upsert_source(
        conn, account="demo@example.com", folder="INBOX", uidvalidity=1, uid=9,
        subject="合成通知", sent_at="2026-12-01T09:00:00+08:00",
        received_at="2026-12-01T09:01:00+08:00",
        body_text="讲座 2026年12月5日19:00 在大礼堂。", links=[],
    )
    source_id = row["source_id"]
    save_items_for_source(conn, source_id, [{
        "kind": "activity", "relevance": "opportunity", "title": "合成讲座",
        "summary": "", "category": "讲座",
        "start_at": "2026-12-05T19:00:00+08:00", "end_at": None,
        "due_at": None, "venue": "大礼堂", "eligibility_text": None,
        "action_url": None, "review_status": "ready", "review_reasons": [],
        "evidence": [{"source_id": source_id, "field": "start_at", "quote": "2026年12月5日19:00"}],
        "change_info": None,
    }])
    conn.close()

    item = client.get("/api/items").json()["items"][0]
    response = client.patch(f"/api/items/{item['id']}/user-status", json={"user_status": "interested"})
    assert response.status_code == 200
    assert response.json()["user_status"] == "interested"
    legacy = client.get(f"/api/events/{item['id']}").json()
    assert legacy["user_status"] == "interested"
