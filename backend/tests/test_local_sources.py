"""Synthetic normalized exports exercise local configuration, scheduling and stop."""

import json
import threading
import time
from pathlib import Path
from dataclasses import replace
from datetime import datetime, timedelta

import pytest

from app.db import SHANGHAI, connect
from app.extraction_adapter import set_extractor
from app.local_sources import account_id, read_rows
from app.periodic import sync_tick
from app.source_groups import list_groups, save_groups
from app.store import create_run, finish_run


def message(index=1, source_type="wechat", **extra):
    return {"container_id": "notice@chatroom" if source_type == "wechat" else "R:notice",
            "external_id": str(index), "channel_label": "合成通知群", "body_text": f"合成通知 {index}",
            "sent_at": datetime.now(SHANGHAI).isoformat(), "links": [], **extra}


def config(tmp_path, entries=None, source_type="wechat"):
    path = tmp_path / (source_type + ".json")
    path.write_text(json.dumps({"messages": entries if entries is not None else [message(source_type=source_type)]}), encoding="utf-8")
    return {"import_path": str(path), "account_alias": "synthetic-account", "lookback_hours": 72}


def owner(client):
    assert client.post('/api/account/register', json={'display_name': '合成用户', 'password': 'synthetic-password'}).status_code == 200


def save(client, cfg, source_type="wechat", **changes):
    payload = {"config": cfg, "automatic": False, "interval_seconds": 300, "revision": 0, "consent": True, **changes}
    return client.put('/api/local-sources/' + source_type, json=payload)


def wait_run(client, connection="wechat-file"):
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        response = client.get('/api/sync/status', params={'connection_id': connection})
        assert response.status_code == 200
        payload = response.json()
        if payload['status'] != 'running':
            return payload
        time.sleep(.02)
    raise AssertionError('sync did not finish')


def test_config_requires_owner_and_preserves_optimistic_revision(real_client, tmp_path):
    cfg = config(tmp_path)
    assert real_client.get('/api/local-sources').status_code == 401
    assert save(real_client, cfg).status_code == 401
    owner(real_client)
    assert save(real_client, cfg).status_code == 200
    assert save(real_client, cfg).status_code == 409
    assert save(real_client, cfg, revision=1, consent=False).status_code == 422
    assert save(real_client, {**cfg, 'api_key': 'MUST_NOT_SAVE'}, revision=1).status_code == 422
    assert save(real_client, cfg, revision=1, interval_seconds=59).status_code == 422
    assert save(real_client, cfg, revision=1, automatic=True).json()['revision'] == 2
    assert save(real_client, cfg, revision=2, headers={}).status_code == 422
    snapshot = real_client.get('/api/connections').json()
    assert str(tmp_path) not in json.dumps(snapshot)
    rows = {entry['id']: entry for entry in snapshot['items']}
    assert rows['wechat-file']['status'] == 'disconnected'
    features = real_client.get('/api/capabilities').json()['features']
    assert features['wechat_import'] == 'ready'
    assert features['wechat'] == 'not_implemented'


@pytest.mark.parametrize('source_type', ['wechat', 'wecom'])
def test_export_ingestion_is_scoped_and_idempotent(real_client, tmp_path, source_type):
    owner(real_client)
    cfg = config(tmp_path, [message(i, source_type) for i in range(205)], source_type)
    assert save(real_client, cfg, source_type).status_code == 200
    calls = []
    def extract(mail):
        calls.append(mail['source_id'])
        return {'is_activity': False, 'events': []}
    set_extractor(extract)
    connection = source_type + '-file'
    assert real_client.post('/api/sync', json={'connection_id': connection}).status_code == 202
    result = wait_run(real_client, connection)
    assert result['status'] == 'succeeded' and result['sources_seen'] == 205
    assert len(calls) == 205
    assert real_client.post('/api/sync', json={'connection_id': connection}).status_code == 202
    assert wait_run(real_client, connection)['status'] == 'succeeded'
    assert len(calls) == 205
    conn = connect(real_client.app.state.settings.db_path)
    assert conn.execute('SELECT COUNT(*) FROM sources').fetchone()[0] == 205
    assert conn.execute('SELECT DISTINCT account FROM sources').fetchone()[0] == account_id(source_type, cfg)
    groups = list_groups(conn)
    assert len(groups) == 1
    save_groups(conn, [])
    Path(cfg['import_path']).write_text(json.dumps({'messages': [message(300, source_type, container_id='new@chatroom' if source_type == 'wechat' else 'R:new')]}), encoding='utf-8')
    real_client.post('/api/sync', json={'connection_id': connection})
    assert wait_run(real_client, connection)['sources_seen'] == 0
    assert len(list_groups(conn)) == 2
    assert conn.execute('SELECT COUNT(*) FROM sources').fetchone()[0] == 205
    conn.close()


def test_export_rejects_private_groups_bad_dates_and_unknown_fields(tmp_path):
    cfg = config(tmp_path, [message(container_id='private-user')])
    with pytest.raises(ValueError):
        read_rows('wechat', cfg)
    cfg = config(tmp_path, [message(sent_at='not-a-date')])
    with pytest.raises(ValueError):
        read_rows('wechat', cfg)
    cfg = config(tmp_path, [message(extra_field='unexpected')])
    with pytest.raises(ValueError):
        read_rows('wechat', cfg)
    cfg = config(tmp_path, [message(sent_at=(datetime.now(SHANGHAI)-timedelta(days=5)).isoformat())])
    assert read_rows('wechat', cfg)[0] == []


def test_whole_file_is_validated_before_any_source_write(real_client, tmp_path):
    owner(real_client)
    cfg = config(tmp_path, [message(1), message(2, container_id='private')])
    save(real_client, cfg)
    real_client.post('/api/sync', json={'connection_id': 'wechat-file'})
    result = wait_run(real_client)
    assert result['error']['code'] == 'LOCAL_SOURCE_READ_FAILED'
    assert cfg['import_path'] not in json.dumps(result)
    conn = connect(real_client.app.state.settings.db_path)
    assert conn.execute('SELECT COUNT(*) FROM sources').fetchone()[0] == 0
    conn.close()


def test_stop_preserves_finished_sources_and_does_not_stop_another_job(real_client, tmp_path):
    owner(real_client)
    cfg = config(tmp_path, [message(1), message(2)])
    save(real_client, cfg, automatic=True)
    entered, release = threading.Event(), threading.Event()
    def extract(mail):
        entered.set()
        assert release.wait(5)
        return {'is_activity': False, 'events': []}
    set_extractor(extract)
    reply = real_client.post('/api/sync', json={'connection_id': 'wechat-file'}).json()
    assert entered.wait(3)
    try:
        assert save(real_client, cfg, revision=1).status_code == 409
        assert real_client.post('/api/local-sources/wechat/stop', json={'job_id':'wrong'}).status_code == 409
        stopped = real_client.post('/api/local-sources/wechat/stop', json={'job_id':reply['job_id']})
        assert stopped.status_code == 200 and stopped.json()['stopping'] is True
    finally:
        release.set()
    result = wait_run(real_client)
    assert result['error']['code'] == 'SYNC_CANCELLED'
    assert real_client.get('/api/local-sources').json()['items'][0]['automatic'] is False
    conn = connect(real_client.app.state.settings.db_path)
    statuses = [row[0] for row in conn.execute('SELECT extract_status FROM sources ORDER BY id')]
    assert statuses == ['not_activity', 'pending']
    conn.close()


def test_scheduler_obeys_per_source_intervals_and_pause(real_client, tmp_path, monkeypatch):
    owner(real_client)
    cfg = config(tmp_path)
    save(real_client, cfg, automatic=True, interval_seconds=60)
    settings = replace(real_client.app.state.settings, mail_address=None, mail_password=None, sync_seconds=0)
    calls = []
    monkeypatch.setattr('app.periodic.start_sync', lambda settings, connection_id, **kwargs: calls.append((connection_id,kwargs)) or 'synthetic-job')
    assert sync_tick(settings, scheduled=True)['started'] is True
    assert calls == [('wechat-file', {'scheduled': True})]
    conn = connect(settings.db_path)
    run = create_run(conn, 'real', 'wechat-file')
    finish_run(conn, run, status='succeeded')
    assert sync_tick(settings, scheduled=True)['reason'] == 'not_due'
    conn.execute("UPDATE local_source_connections SET automatic=0")
    conn.commit();conn.close()
    assert sync_tick(settings, scheduled=True)['reason'] == 'not_due'


def test_fixture_never_enables_file_sync(client):
    assert client.post('/api/sync', json={'connection_id':'wechat-file'}).status_code in (401,409)
    assert client.get('/api/capabilities').json()['features']['wechat_import'] == 'not_implemented'


def test_changing_account_separates_sources_and_requires_fresh_success(real_client, tmp_path):
    owner(real_client)
    cfg = config(tmp_path)
    save(real_client, cfg)
    set_extractor(lambda mail: {'is_activity': False, 'events': []})
    real_client.post('/api/sync', json={'connection_id': 'wechat-file'})
    assert wait_run(real_client)['status'] == 'succeeded'
    newer = {**cfg, 'account_alias': 'another-owner'}
    response = save(real_client, newer, revision=1)
    assert response.status_code == 200
    assert account_id('wechat', cfg) != account_id('wechat', newer)
    # Ensure a prior account's success cannot certify this new configuration,
    # even when both writes happen during the same wall-clock second.
    assert real_client.get('/api/sync/status?connection_id=wechat-file').json()['status'] == 'idle'
    assert real_client.get('/api/sync/status?connection_id=wechat-file').json()['last_success_at'] is None
    real_client.post('/api/sync', json={'connection_id': 'wechat-file'})
    assert wait_run(real_client)['status'] == 'succeeded'
    conn = connect(real_client.app.state.settings.db_path)
    assert conn.execute('SELECT COUNT(DISTINCT account) FROM sources').fetchone()[0] == 2
    conn.close()


def test_missing_file_can_be_retried_after_export_appears(real_client, tmp_path):
    owner(real_client)
    cfg = config(tmp_path)
    path = Path(cfg['import_path']);path.unlink()
    save(real_client, cfg)
    real_client.post('/api/sync', json={'connection_id': 'wechat-file'})
    assert wait_run(real_client)['error']['code'] == 'LOCAL_SOURCE_READ_FAILED'
    path.write_text(json.dumps([message()]), encoding='utf-8-sig')
    set_extractor(lambda mail: {'is_activity': False, 'events': []})
    real_client.post('/api/sync', json={'connection_id': 'wechat-file'})
    assert wait_run(real_client)['status'] == 'succeeded'


def test_restart_preserves_pause_and_recovers_interrupted_file_run(real_client, tmp_path):
    from fastapi.testclient import TestClient
    from app.main import create_app

    owner(real_client)
    cfg = config(tmp_path)
    save(real_client, cfg)
    settings = real_client.app.state.settings
    conn = connect(settings.db_path)
    job = create_run(conn, 'real', 'wechat-file')
    conn.close()
    with TestClient(create_app(settings)) as restarted:
        assert restarted.post('/api/account/login', json={'password':'synthetic-password'}).status_code == 200
        snapshot = restarted.get('/api/sync/status?connection_id=wechat-file').json()
        assert snapshot['job_id'] == job and snapshot['error']['code'] == 'SYNC_INTERRUPTED'
        stored = restarted.get('/api/local-sources').json()['items'][0]
        assert stored['config'] == cfg and stored['automatic'] is False
        assert stored['revision'] == 1


def test_catalog_allows_group_selection_before_ingestion_or_model_calls(real_client, tmp_path):
    owner(real_client)
    cfg = config(tmp_path)
    save(real_client, cfg)
    set_extractor(lambda mail: pytest.fail('Catalog discovery must not extract messages'))
    response = real_client.post('/api/local-sources/wechat/catalog')
    assert response.status_code == 200 and response.json()['groups'] == 1
    conn = connect(real_client.app.state.settings.db_path)
    assert conn.execute('SELECT COUNT(*) FROM sources').fetchone()[0] == 0
    assert len(list_groups(conn)) == 1
    save_groups(conn, [])
    conn.close()
    real_client.post('/api/sync', json={'connection_id':'wechat-file'})
    assert wait_run(real_client)['sources_seen'] == 0
