"""Background loop failures are visible but never leak payload details."""

from __future__ import annotations

import logging

from app.main import log_tick_failure


def test_tick_failure_logs_loop_and_exception_type_only(caplog):
    with caplog.at_level(logging.WARNING, logger="campus_radar"):
        log_tick_failure("periodic sync", RuntimeError("mailbox password=SECRET"), )

    assert "periodic sync tick failed: RuntimeError" in caplog.text
    assert "SECRET" not in caplog.text


def test_tick_failure_keeps_the_loop_name_for_dispatch(caplog):
    with caplog.at_level(logging.WARNING, logger="campus_radar"):
        log_tick_failure("reminder dispatch", TimeoutError("smtp timeout"))

    assert "reminder dispatch tick failed: TimeoutError" in caplog.text
    assert "smtp timeout" not in caplog.text
