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
from app.source_groups import list_groups, register_group, save_groups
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


def test_agent_folder_flow_requires_confirmation_and_discovers_new_exports(real_client, tmp_path):
    owner(real_client)
    folder = tmp_path / 'wechat-exports'
    folder.mkdir()
    first = [message(1), message(2, container_id='course@chatroom')]
    (folder / 'export-001.json').write_text(json.dumps({'messages': first}), encoding='utf-8')
    assert real_client.get('/api/agent/wechat/status').json()['configured'] is False
    saved = real_client.put('/api/agent/wechat/config', json={
        'config': {'import_path': str(folder), 'account_alias': 'agent-account', 'lookback_hours': 72},
        'automatic': True, 'interval_seconds': 60, 'revision': 0, 'consent': True,
    })
    assert saved.status_code == 200 and saved.json()['next_action'] == 'read_catalog_then_select_groups'
    state = real_client.get('/api/agent/wechat/status').json()
    assert state['configured'] is True
    assert state['discovery']['files_seen'] == 1 and state['discovery']['messages_seen'] == 2
    catalog = real_client.post('/api/agent/wechat/catalog')
    assert catalog.status_code == 200 and catalog.json()['groups'] == 2
    groups = catalog.json()['groups_detail']
    selected = [groups[0]['id']]
    saved_scope = real_client.put('/api/agent/wechat/groups', json={'selected_ids': selected, 'revision': 1})
    assert saved_scope.status_code == 200 and saved_scope.json()['revision'] == 2
    assert real_client.post('/api/agent/wechat/sync', json={'confirmed': False, 'revision': 2}).status_code == 422
    set_extractor(lambda mail: {'is_activity': False, 'events': []})
    started = real_client.post('/api/agent/wechat/sync', json={'confirmed': True, 'revision': 2})
    assert started.status_code == 200 and started.json()['connection_id'] == 'wechat-file'
    assert wait_run(real_client)['status'] == 'succeeded'
    conn = connect(real_client.app.state.settings.db_path)
    assert conn.execute('SELECT COUNT(*) FROM sources').fetchone()[0] == 1
    conn.close()

    (folder / 'export-002.json').write_text(json.dumps({'messages': [message(3)]}), encoding='utf-8')
    assert real_client.post('/api/agent/wechat/sync', json={'confirmed': True, 'revision': 2}).status_code == 200
    assert wait_run(real_client)['status'] == 'succeeded'
    conn = connect(real_client.app.state.settings.db_path)
    assert conn.execute('SELECT COUNT(*) FROM sources').fetchone()[0] == 1
    conn.close()
    groups = real_client.post('/api/agent/wechat/catalog').json()['groups_detail']
    all_selected = [group['id'] for group in groups]
    saved_scope = real_client.put('/api/agent/wechat/groups', json={'selected_ids': all_selected, 'revision': 2})
    assert saved_scope.status_code == 200 and saved_scope.json()['revision'] == 3
    assert real_client.post('/api/agent/wechat/sync', json={'confirmed': True, 'revision': 3}).status_code == 200
    assert wait_run(real_client)['status'] == 'succeeded'
    conn = connect(real_client.app.state.settings.db_path)
    assert conn.execute('SELECT COUNT(*) FROM sources').fetchone()[0] == 3
    conn.close()


def test_agent_folder_errors_are_understandable(real_client, tmp_path):
    owner(real_client)
    folder = tmp_path / 'empty-exports'
    folder.mkdir()
    config_payload = {
        'config': {'import_path': str(folder), 'account_alias': 'agent-account', 'lookback_hours': 72},
        'automatic': False, 'interval_seconds': 60, 'revision': 0, 'consent': True,
    }
    assert real_client.put('/api/agent/wechat/config', json=config_payload).status_code == 200
    response = real_client.post('/api/agent/wechat/catalog')
    assert response.status_code == 422 and '没有 .json 文件' in response.json()['error']['message']
    bad = folder / 'bad.json'
    bad.write_text('{unfinished', encoding='utf-8')
    response = real_client.post('/api/agent/wechat/catalog')
    assert response.status_code == 422 and '不是有效的 UTF-8 JSON' in response.json()['error']['message']


def test_agent_group_scope_isolated_from_auto_account(real_client, tmp_path):
    owner(real_client)
    folder = tmp_path / 'exports'
    folder.mkdir()
    (folder / 'one.json').write_text(json.dumps({'messages': [message(1)]}), encoding='utf-8')
    save(real_client, {'import_path': str(folder), 'account_alias': 'file-account', 'lookback_hours': 72})
    conn = connect(real_client.app.state.settings.db_path)
    register_group(conn, 'wechat', 'wechat-local', 'auto@chatroom', '自动账号群')
    conn.commit()
    auto_row = conn.execute("SELECT selected FROM source_groups WHERE account='wechat-local'").fetchone()
    assert auto_row['selected'] == 1
    conn.close()
    real_client.post('/api/agent/wechat/catalog')
    groups = real_client.post('/api/agent/wechat/catalog').json()['groups_detail']
    saved_scope = real_client.put('/api/agent/wechat/groups', json={'selected_ids':[groups[0]['id']], 'revision': 1})
    assert saved_scope.status_code == 200 and saved_scope.json()['revision'] == 2
    conn = connect(real_client.app.state.settings.db_path)
    assert conn.execute("SELECT selected FROM source_groups WHERE account='wechat-local'").fetchone()['selected'] == 1
    conn.close()


def test_agent_running_sync_returns_conflict(real_client, tmp_path):
    owner(real_client)
    cfg = config(tmp_path)
    save(real_client, cfg)
    entered, release = threading.Event(), threading.Event()
    def extract(_mail):
        entered.set()
        assert release.wait(5)
        return {'is_activity': False, 'events': []}
    set_extractor(extract)
    started = real_client.post('/api/agent/wechat/sync', json={'confirmed': True, 'revision': 1})
    assert started.status_code == 200 and entered.wait(3)
    try:
        conflict = real_client.post('/api/agent/wechat/sync', json={'confirmed': True, 'revision': 1})
        assert conflict.status_code == 409 and conflict.json()['error']['code'] == 'SYNC_CONFLICT'
    finally:
        release.set()
    assert wait_run(real_client)['status'] == 'succeeded'


def test_agent_group_scope_revision_is_locked_and_advanced(real_client, tmp_path):
    owner(real_client)
    cfg = config(tmp_path)
    save(real_client, cfg)
    catalog = real_client.post('/api/agent/wechat/catalog').json()
    selected = [catalog['groups_detail'][0]['id']]
    stale = real_client.put('/api/agent/wechat/groups', json={'selected_ids': selected, 'revision': 0})
    assert stale.status_code == 409 and stale.json()['error']['code'] == 'GROUPS_CHANGED'
    saved_scope = real_client.put('/api/agent/wechat/groups', json={'selected_ids': selected, 'revision': 1})
    assert saved_scope.status_code == 200 and saved_scope.json()['revision'] == 2
    assert real_client.get('/api/agent/wechat/status').json()['revision'] == 2
    old_sync = real_client.post('/api/agent/wechat/sync', json={'confirmed': True, 'revision': 1})
    assert old_sync.status_code == 409 and old_sync.json()['error']['code'] == 'LOCAL_SOURCE_CHANGED'


def test_folder_limits_fail_closed_without_large_fixtures(tmp_path, monkeypatch):
    from app import local_sources
    folder = tmp_path / 'limits'
    folder.mkdir()
    for index in range(2):
        (folder / f'{index}.json').write_text(json.dumps({'messages': [message(index+1)]}), encoding='utf-8')
    cfg = {'import_path': str(folder), 'account_alias': 'limits', 'lookback_hours': 72}
    monkeypatch.setattr(local_sources, 'MAX_EXPORT_FILES', 1)
    with pytest.raises(ValueError, match='超过 1 个'):
        read_rows('wechat', cfg)
    monkeypatch.setattr(local_sources, 'MAX_EXPORT_FILES', 500)
    monkeypatch.setattr(local_sources, 'MAX_EXPORT_MESSAGES', 1)
    with pytest.raises(ValueError, match='超过 1 条'):
        read_rows('wechat', cfg)
    monkeypatch.setattr(local_sources, 'MAX_EXPORT_MESSAGES', 20_000)
    monkeypatch.setattr(local_sources, 'MAX_EXPORT_FILE_BYTES', 1)
    with pytest.raises(ValueError, match='超过 20 MB'):
        read_rows('wechat', {'import_path': str(folder / '0.json'), 'account_alias': 'limits', 'lookback_hours': 72})
    monkeypatch.setattr(local_sources, 'MAX_EXPORT_FILE_BYTES', 20_000_000)
    monkeypatch.setattr(local_sources, 'MAX_EXPORT_TOTAL_BYTES', 1)
    with pytest.raises(ValueError, match='超过 100 MB'):
        read_rows('wechat', cfg)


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


def test_catalog_reports_window_duplicates_and_missing_dates_without_ingesting(real_client, tmp_path):
    owner(real_client)
    current = message()
    old = message(2, sent_at=(datetime.now(SHANGHAI) - timedelta(hours=80)).isoformat())
    future = message(3, sent_at=(datetime.now(SHANGHAI) + timedelta(hours=1)).isoformat())
    undated = message(4, sent_at=None)
    cfg = config(tmp_path, [current, old, future, undated, current])
    save(real_client, cfg)
    set_extractor(lambda mail: pytest.fail('Catalog must not invoke extraction'))
    result = real_client.post('/api/local-sources/wechat/catalog').json()
    assert result == {
        'source_type': 'wechat', 'groups': 1, 'data_mode': 'real',
        'messages_seen': 5, 'messages_in_window': 2, 'messages_outside_window': 2,
        'messages_without_time': 1, 'messages_duplicate': 1,
    }
    conn = connect(real_client.app.state.settings.db_path)
    assert conn.execute('SELECT COUNT(*) FROM sources').fetchone()[0] == 0
    conn.close()


def test_sync_status_reports_persistent_schedule_and_retry_time(real_client, tmp_path):
    owner(real_client)
    cfg = config(tmp_path)
    save(real_client, cfg, automatic=True, interval_seconds=60)
    conn = connect(real_client.app.state.settings.db_path)
    configured_at = conn.execute(
        'SELECT updated_at FROM local_source_connections WHERE source_type=?', ('wechat',)
    ).fetchone()[0]
    conn.close()
    idle = real_client.get('/api/sync/status?connection_id=wechat-file').json()
    checked_at = datetime.now(SHANGHAI)
    assert idle['schedule']['automatic'] is True
    assert idle['schedule']['interval_seconds'] == 60
    assert idle['schedule']['revision'] == 1
    next_check = datetime.fromisoformat(idle['schedule']['next_check_at'])
    assert next_check > datetime.fromisoformat(configured_at)
    assert next_check <= checked_at + timedelta(seconds=5)
    Path(cfg['import_path']).unlink()
    real_client.post('/api/sync', json={'connection_id': 'wechat-file'})
    failed = wait_run(real_client)
    conn = connect(real_client.app.state.settings.db_path)
    started = conn.execute('SELECT started_at FROM sync_runs WHERE id=?', (failed['job_id'],)).fetchone()[0]
    expected_retry = datetime.fromisoformat(started) + timedelta(seconds=60)
    assert datetime.fromisoformat(failed['schedule']['next_check_at']) == expected_retry
    assert failed['schedule']['automatic'] is True
    real_client.post('/api/local-sources/wechat/stop', json={'job_id': None})
    paused = real_client.get('/api/sync/status?connection_id=wechat-file').json()['schedule']
    assert paused['automatic'] is False and paused['next_check_at'] is None
    assert paused['revision'] == 2
    conn.close()


@pytest.mark.parametrize('source_type', ['wechat', 'wecom'])
def test_new_group_requires_selection_after_scope_saved(real_client, tmp_path, source_type):
    owner(real_client)
    first = message(1, source_type)
    second = message(2, source_type, container_id='new@chatroom' if source_type == 'wechat' else 'R:new', channel_label='合成新群')
    cfg = config(tmp_path, [first], source_type)
    save(real_client, cfg, source_type)
    real_client.post('/api/local-sources/' + source_type + '/catalog')
    conn = connect(real_client.app.state.settings.db_path)
    first_group = list_groups(conn)[0]['id']
    save_groups(conn, [first_group])
    calls = []
    set_extractor(lambda mail: calls.append(mail['body_text']) or {'items': [], 'warnings': []})
    connection = source_type + '-file'
    real_client.post('/api/sync', json={'connection_id': connection})
    assert wait_run(real_client, connection)['sources_seen'] == 1
    Path(cfg['import_path']).write_text(json.dumps([first, second]), encoding='utf-8')
    real_client.post('/api/sync', json={'connection_id': connection})
    assert wait_run(real_client, connection)['sources_seen'] == 1
    assert calls == [first['body_text']]
    groups = list_groups(conn)
    assert len(groups) == 2
    new_group = next(group for group in groups if group['id'] != first_group)
    assert new_group['selected'] == 0 and new_group['message_count'] == 0
    save_groups(conn, [first_group, new_group['id']])
    real_client.post('/api/sync', json={'connection_id': connection})
    assert wait_run(real_client, connection)['sources_seen'] == 2
    assert calls == [first['body_text'], second['body_text']]
    conn.close()


@pytest.mark.parametrize('source_type', ['wechat', 'wecom'])
def test_scheduled_incremental_sync_recovers_file_and_extraction_failures(real_client, tmp_path, source_type):
    from app.extraction_adapter import ExtractionUnavailable

    owner(real_client)
    first, second, third = [message(index, source_type) for index in range(1, 4)]
    cfg = config(tmp_path, [first], source_type)
    save(real_client, cfg, source_type, automatic=True, interval_seconds=60)
    settings = replace(real_client.app.state.settings, mail_address=None, mail_password=None, sync_seconds=0)
    connection = source_type + '-file'
    path = Path(cfg['import_path'])
    calls = []
    failing = False

    def extract(mail):
        calls.append(mail['body_text'])
        if failing and mail['body_text'] == third['body_text']:
            raise ExtractionUnavailable('synthetic transport failure')
        return {'is_activity': False, 'events': []}

    def scheduled_run():
        conn = connect(settings.db_path)
        conn.execute('UPDATE sync_runs SET started_at=? WHERE connection_id=?', (
            (datetime.now(SHANGHAI) - timedelta(seconds=61)).isoformat(), connection,
        ))
        conn.commit()
        conn.close()
        assert sync_tick(settings, scheduled=True)['started'] is True
        return wait_run(real_client, connection)

    set_extractor(extract)
    initial = scheduled_run()
    assert initial['status'] == 'succeeded'
    assert len(calls) == 1
    path.write_text('{unfinished', encoding='utf-8')
    broken = scheduled_run()
    assert broken['error']['code'] == 'LOCAL_SOURCE_READ_FAILED'
    assert broken['last_success_at'] == initial['last_success_at']
    assert len(calls) == 1
    replacement = path.with_suffix('.replacement')
    replacement.write_text(json.dumps([first, second]), encoding='utf-8')
    replacement.replace(path)
    assert scheduled_run()['status'] == 'succeeded'
    assert calls == [first['body_text'], second['body_text']]
    path.write_text(json.dumps([first, second, third]), encoding='utf-8')
    failing = True
    assert scheduled_run()['error']['code'] == 'PARTIAL_EXTRACTION_FAILED'
    failing = False
    assert scheduled_run()['status'] == 'succeeded'
    assert calls == [first['body_text'], second['body_text'], third['body_text'], third['body_text']]
    conn = connect(settings.db_path)
    assert conn.execute('SELECT COUNT(*) FROM sources').fetchone()[0] == 3
    assert conn.execute("SELECT COUNT(*) FROM sources WHERE extract_status='not_activity'").fetchone()[0] == 3
    assert conn.execute('PRAGMA quick_check').fetchone()[0] == 'ok'
    conn.close()


@pytest.mark.parametrize('source_type', ['wechat', 'wecom'])
def test_coverage_only_ocr_update_reaches_real_validator(real_client, tmp_path, source_type):
    from app.extraction import extract_items, reset_model_client, set_model_client

    owner(real_client)
    original = message(source_type=source_type, coverage_note='授权文本')
    cfg = config(tmp_path, [original], source_type)
    save(real_client, cfg, source_type)
    calls = []

    def extract(mail):
        calls.append(mail['coverage_note'])
        set_model_client(lambda _prompt: {'items': [{
            'kind': 'general_notice', 'title': mail['body_text'], 'summary': '', 'category': '通知',
            'review_status': 'ready', 'review_reasons': [],
            'evidence': [{'source_id': mail['source_id'], 'field': 'title', 'quote': mail['body_text']}],
        }], 'warnings': []})
        return extract_items(mail)

    set_extractor(extract)
    connection = source_type + '-file'
    try:
        real_client.post('/api/sync', json={'connection_id': connection})
        assert wait_run(real_client, connection)['status'] == 'succeeded'
        conn = connect(real_client.app.state.settings.db_path)
        item = conn.execute('SELECT id,review_status FROM items').fetchone()
        assert item['review_status'] == 'ready'
        conn.close()
        updated = {**original, 'coverage_note': '本机 OCR 识别'}
        Path(cfg['import_path']).write_text(json.dumps([updated]), encoding='utf-8')
        real_client.post('/api/sync', json={'connection_id': connection})
        assert wait_run(real_client, connection)['status'] == 'succeeded'
        conn = connect(real_client.app.state.settings.db_path)
        revised = conn.execute('SELECT id,review_status,review_reasons_json FROM items').fetchone()
        assert revised['id'] == item['id'] and revised['review_status'] == 'needs_review'
        assert '本机识别，需人工核对' in json.loads(revised['review_reasons_json'])
        conn.close()
        real_client.post('/api/sync', json={'connection_id': connection})
        assert wait_run(real_client, connection)['status'] == 'succeeded'
        assert len(calls) == 2
    finally:
        reset_model_client()
