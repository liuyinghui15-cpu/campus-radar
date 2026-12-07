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
