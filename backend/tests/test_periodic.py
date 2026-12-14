"""Periodic sync guardrails: fixture, missing config, single-flight, failures."""

from __future__ import annotations

from dataclasses import replace

import pytest

from app.config import load_settings
from app.db import connect, init_db
from app.periodic import sync_tick
from app.store import create_run, finish_run


def _settings(tmp_path, mode="real", **overrides):
    base = replace(
        load_settings(tmp_path / "periodic.db"),
        mode=mode,
        mail_address="demo@example.com",
        mail_password="app-password-not-real",
        lookback_days=7,
        max_messages=20,
    )
    return replace(base, **overrides)


def _started(monkeypatch, job_id="job_x"):
    calls = []

    def fake_start(settings):
        calls.append(settings)
        return job_id

    import app.periodic as periodic

    monkeypatch.setattr(periodic, "start_sync", fake_start)
    return calls


def test_fixture_mode_never_contacts_a_mailbox(tmp_path, monkeypatch):
    calls = _started(monkeypatch)
    assert sync_tick(_settings(tmp_path, mode="fixture"))["reason"] == "fixture_mode"
    assert calls == []


def test_missing_credentials_or_bounds_skip_the_tick(tmp_path, monkeypatch):
    calls = _started(monkeypatch)
    assert sync_tick(_settings(tmp_path, mail_password=None))["reason"] == "mail_not_configured"
    assert sync_tick(_settings(tmp_path, max_messages=None))["reason"] == "scan_bounds_not_configured"
    assert calls == []


def test_tick_starts_a_run_and_reports_its_id(tmp_path, monkeypatch):
    calls = _started(monkeypatch, job_id="job_1")
    result = sync_tick(_settings(tmp_path))
    assert result == {"started": True, "job_id": "job_1"}
    assert len(calls) == 1


def test_tick_skips_while_a_run_is_active(tmp_path, monkeypatch):
    settings = _settings(tmp_path)
    conn = connect(settings.db_path)
    init_db(conn, settings.mode)
    job = create_run(conn, settings.mode)
    conn.close()

    calls = _started(monkeypatch, job_id="job_new")
    result = sync_tick(settings)
    assert result["started"] is False
    assert result["reason"] == "already_running"
    assert result["job_id"] == job
    assert calls == []


def test_tick_skips_again_once_the_previous_run_finished(tmp_path, monkeypatch):
    settings = _settings(tmp_path)
    conn = connect(settings.db_path)
    init_db(conn, settings.mode)
    job = create_run(conn, settings.mode)
    finish_run(conn, job, status="succeeded")
    conn.close()

    calls = _started(monkeypatch, job_id="job_2")
    assert sync_tick(settings) == {"started": True, "job_id": "job_2"}
    assert len(calls) == 1


def test_sync_conflict_from_a_racing_caller_is_not_an_error(tmp_path, monkeypatch):
    from app.sync import SyncConflict

    import app.periodic as periodic

    def racing(settings):
        raise SyncConflict("job_race")

    monkeypatch.setattr(periodic, "start_sync", racing)
    result = sync_tick(_settings(tmp_path))
    assert result == {"started": False, "reason": "already_running", "job_id": "job_race"}


def test_config_error_is_reported_not_raised(tmp_path, monkeypatch):
    from app.config import ConfigError

    import app.periodic as periodic

    def broken(settings):
        raise ConfigError("missing mail settings: MAIL_LOOKBACK_DAYS")

    monkeypatch.setattr(periodic, "start_sync", broken)
    result = sync_tick(_settings(tmp_path))
    assert result["started"] is False
    assert result["reason"] == "config_missing"
    assert "MAIL_LOOKBACK_DAYS" in result["detail"]
