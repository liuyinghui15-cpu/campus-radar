"""Synthetic auto-source lifecycle: config, scope, scheduling, pause and fail-closed."""

import time
from datetime import datetime

from app.auto_sources import reset_auto_reader, set_auto_reader
from app.db import SHANGHAI, connect
from app.extraction_adapter import reset_extractor, set_extractor
from app.periodic import sync_tick
from app.store import create_run, finish_run


def _cfg(tmp_path, source_type="wechat"):
    if source_type == "wechat":
        return {
            "wechat_dir": str(tmp_path), "self_wxid": "wxid_synthetic",
            "lookback_hours": 72, "poster_ocr_conversations": ["*"], "node": "node",
        }
    return {
        "account_dir": str(tmp_path), "expected_self_id": "synthetic-self",
        "expected_corp_id": "synthetic-corp", "expected_corp_name": "Synthetic Corp",
        "groups_only": True, "allowed_conversations": ["*"],
        "lookback_hours": 72, "poster_ocr_conversations": ["*"],
    }


def _owner(client):
    assert client.post('/api/account/register', json={
        'display_name': '合成用户', 'password': 'synthetic-password',
    }).status_code == 200


def _save(client, tmp_path, source_type="wechat", **changes):
    payload = {
        "config": _cfg(tmp_path, source_type), "automatic": False,
        "interval_seconds": 300, "revision": 0, "consent": True, **changes,
    }
    return client.put('/api/auto-sources/' + source_type, json=payload)


def _message(index, folder="notice@chatroom"):
    return {
        "folder": folder, "external_id": str(index), "channel_label": "合成通知群",
        "subject": "", "sent_at": datetime.now(SHANGHAI).isoformat(), "received_at": None,
        "body_text": f"合成自动通知 {index}", "links": [], "coverage_note": "合成自动读取",
    }


def _wait(client, connection="wechat-auto"):
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        payload = client.get('/api/sync/status', params={'connection_id': connection}).json()
        if payload['status'] != 'running':
            return payload
        time.sleep(.02)
    raise AssertionError('auto sync did not finish')


def test_auto_config_requires_owner_revision_and_keeps_capability_closed(real_client, tmp_path):
    cfg = _cfg(tmp_path)
    assert real_client.get('/api/auto-sources').status_code == 401
    assert _save(real_client, tmp_path).status_code == 401
    _owner(real_client)
    assert _save(real_client, tmp_path).status_code == 200
    assert _save(real_client, tmp_path).status_code == 409
    assert _save(real_client, tmp_path, revision=1, consent=False).status_code == 422
    assert _save(real_client, tmp_path, revision=1, interval_seconds=59).status_code == 422
    assert _save(real_client, tmp_path, revision=1, config={**cfg, 'api_key': 'NO'}).status_code == 422
    assert _save(real_client, tmp_path, revision=1, automatic=True).status_code == 409
    saved = _save(real_client, tmp_path, revision=1, automatic=False).json()
    assert saved['revision'] == 2 and saved['automatic'] is False
    assert saved['readiness'] == 'adapter_unavailable'
    assert saved['access']['requires_admin'] is True
    wecom = _save(real_client, tmp_path, 'wecom').json()
    assert wecom['access']['requires_admin'] is True
    assert wecom['readiness'] == 'adapter_unavailable'
    features = real_client.get('/api/capabilities').json()['features']
    assert features['wechat'] == 'not_implemented' and features['wecom'] == 'not_implemented'


def test_auto_catalog_scope_sync_and_status_with_fake_reader(real_client, tmp_path):
    _owner(real_client)
    assert _save(real_client, tmp_path).status_code == 200
    rows = [_message(1), _message(2, 'other@chatroom')]
    scope_calls = []

    def reader(source_type, config, settings, allowed_folders=None):
        scope_calls.append(allowed_folders)
        selected_rows = rows if allowed_folders is None else [
            row for row in rows if row['folder'] in allowed_folders
        ]
        return selected_rows, {'messages_seen': len(selected_rows)}, {
            'notice@chatroom': '合成通知群', 'other@chatroom': '合成旁听群',
        }

    set_auto_reader(reader)
    try:
        catalog = real_client.post('/api/auto-sources/wechat/catalog')
        assert catalog.status_code == 200
        assert catalog.json()['groups'] == 2
        groups = real_client.get('/api/source-groups').json()['items']
        chosen = next(item['id'] for item in groups if item['label'] == '合成通知群')
        assert real_client.put('/api/source-groups', json={'selected_ids': [chosen]}).status_code == 200
        set_extractor(lambda mail: {'is_activity': False, 'events': []})
        assert real_client.post('/api/sync', json={'connection_id': 'wechat-auto'}).status_code == 202
        status = _wait(real_client)
        assert status['status'] == 'succeeded' and status['sources_seen'] == 1
        assert status['schedule']['automatic'] is False
        assert status['connection_id'] == 'wechat-auto'
        connection = real_client.get('/api/auto-sources').json()['items'][0]
        assert connection['group_scope'] == {'total': 2, 'selected': 1, 'saved': True}
        assert connection['readiness'] == 'paused'
        assert connection['access']['adapter_available'] is True
        assert scope_calls[-1] == ['notice@chatroom']
    finally:
        reset_auto_reader()
        reset_extractor()


def test_auto_readiness_needs_admin_then_recovers_interrupted_run(real_client, tmp_path):
    _owner(real_client)

    def reader(source_type, config, settings, allowed_folders=None):
        return [], {'messages_seen': 0}, {}

    set_auto_reader(reader)
    try:
        assert _save(real_client, tmp_path, automatic=True).status_code == 200
        assert real_client.get('/api/auto-sources').json()['items'][0]['readiness'] == 'needs_admin'
        conn = connect(real_client.app.state.settings.db_path)
        try:
            job_id = create_run(conn, 'real', 'wechat-auto')
            finish_run(conn, job_id, status='failed', error_code='SYNC_INTERRUPTED',
                       error_message='sync interrupted by process restart; retry is available')
        finally:
            conn.close()
        connection = real_client.get('/api/auto-sources').json()['items'][0]
        assert connection['readiness'] == 'recovering'
        assert connection['run']['error_code'] == 'SYNC_INTERRUPTED'
    finally:
        reset_auto_reader()


def test_auto_without_reader_rejects_automatic_and_scheduler_skips(real_client, tmp_path):
    _owner(real_client)
    assert _save(real_client, tmp_path, automatic=True).status_code == 409
    assert _save(real_client, tmp_path, automatic=False).status_code == 200
    conn = connect(real_client.app.state.settings.db_path)
    try:
        conn.execute("UPDATE auto_source_connections SET automatic=1 WHERE source_type='wechat'")
        conn.commit()
    finally:
        conn.close()
    tick = sync_tick(real_client.app.state.settings, scheduled=True)
    assert tick['started'] is False
    connection = real_client.get('/api/auto-sources').json()['items'][0]
    assert connection['readiness'] == 'adapter_unavailable'


def test_auto_scheduler_pause_and_missing_adapter_fail_closed(real_client, tmp_path):
    _owner(real_client)
    assert _save(real_client, tmp_path, automatic=False).status_code == 200
    assert real_client.post('/api/auto-sources/wechat/catalog').status_code == 503
    set_extractor(lambda mail: {'is_activity': False, 'events': []})
    try:
        # No adapter: manual sync still starts but fails closed.
        assert real_client.post('/api/sync', json={'connection_id': 'wechat-auto'}).status_code == 202
        failed = _wait(real_client)
        assert failed['status'] == 'failed'
        assert failed['error']['code'] == 'AUTO_SOURCE_ADAPTER_UNAVAILABLE'

        assert _save(real_client, tmp_path, revision=1, automatic=True).status_code == 409
        set_auto_reader(lambda source_type, config, settings, allowed_folders=None: (
            [_message(1)], {'messages_seen': 1}, {'notice@chatroom': '合成通知群'},
        ))
        assert _save(real_client, tmp_path, revision=1, automatic=True).status_code == 200
        assert real_client.post('/api/sync', json={'connection_id': 'wechat-auto'}).status_code == 202
        succeeded = _wait(real_client)
        assert succeeded['status'] == 'succeeded'
        assert succeeded['schedule']['automatic'] is True
        assert real_client.get('/api/auto-sources').json()['items'][0]['readiness'] == 'connected'
        stopped = real_client.post('/api/auto-sources/wechat/stop', json={'job_id': None}).json()
        assert stopped['automatic'] is False and stopped['stopping'] is False
        current = real_client.get('/api/auto-sources').json()['items'][0]
        assert current['automatic'] is False and current['readiness'] == 'paused'
    finally:
        reset_auto_reader()
        reset_extractor()
