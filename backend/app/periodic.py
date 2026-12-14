"""Periodic read-only mailbox sync.

One tick is deliberately boring: if the mailbox is not configured, the database
is in fixture mode, or a run is already active, it does nothing and says why.
The loop never lets one failed tick kill the schedule.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from .config import ConfigError, Settings
from .db import connect, init_db
from .store import active_run
from .sync import SyncConflict, SyncDisabled, start_sync


def sync_tick(settings: Settings) -> dict[str, Any]:
    """Start one sync if it is safe to do so. Returns a small status record."""
    if settings.fixture_mode:
        return {"started": False, "reason": "fixture_mode"}
    if not settings.mail_ready():
        return {"started": False, "reason": "mail_not_configured"}
    if settings.lookback_days is None or settings.max_messages is None:
        return {"started": False, "reason": "scan_bounds_not_configured"}

    conn = connect(settings.db_path)
    try:
        init_db(conn, settings.mode)
        running = active_run(conn)
        if running is not None:
            return {"started": False, "reason": "already_running", "job_id": running["id"]}
    finally:
        conn.close()

    try:
        job_id = start_sync(settings)
    except SyncConflict as exc:
        return {"started": False, "reason": "already_running", "job_id": exc.job_id}
    except SyncDisabled:
        return {"started": False, "reason": "sync_disabled"}
    except ConfigError as exc:
        return {"started": False, "reason": "config_missing", "detail": str(exc)}
    return {"started": True, "job_id": job_id}


def has_active_run(conn: sqlite3.Connection) -> bool:
    return active_run(conn) is not None
