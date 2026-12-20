"""Fair periodic sync for configured mail, websites and normalized chat exports."""

from __future__ import annotations

import sqlite3
from datetime import datetime
from typing import Any

from .config import ConfigError, Settings
from .db import SHANGHAI, connect, init_db
from .store import active_run, latest_run
from .sync import SyncConflict, SyncDisabled, start_sync


def sync_tick(settings: Settings, *, scheduled: bool = False) -> dict[str, Any]:
    """Start one sync if it is safe to do so. Returns a small status record."""
    if settings.fixture_mode:
        return {"started": False, "reason": "fixture_mode"}
    email_ready = (
        settings.mail_ready()
        and settings.lookback_days is not None
        and settings.max_messages is not None
    )
    website_ready = settings.website_ready()
    conn = connect(settings.db_path)
    try:
        init_db(conn, settings.mode)
        running = active_run(conn)
        if running is not None:
            return {"started": False, "reason": "already_running", "job_id": running["id"]}
        eligible = []
        for name, ready in (("email-primary", email_ready), ("website-public", website_ready)):
            if ready and (not scheduled or settings.sync_seconds > 0):
                eligible.append((name, settings.sync_seconds))
        for row in conn.execute("SELECT source_type,interval_seconds FROM local_source_connections WHERE automatic=1"):
            eligible.append((row["source_type"] + "-file", row["interval_seconds"]))
        from .auto_sources import reader_available

        if reader_available():
            for row in conn.execute("SELECT source_type,interval_seconds FROM auto_source_connections WHERE automatic=1"):
                eligible.append((row["source_type"] + "-auto", row["interval_seconds"]))
        due = []
        for name, interval in eligible:
            if name.endswith("-file"):
                from .local_sources import current_run

                run = current_run(conn, name.removesuffix("-file"))
            elif name.endswith("-auto"):
                from .auto_sources import current_run

                run = current_run(conn, name.removesuffix("-auto"))
            else:
                run = latest_run(conn, name)
            started = datetime.fromisoformat(run["started_at"]).timestamp() if run else 0
            if not scheduled or datetime.now(SHANGHAI).timestamp() - started >= interval:
                due.append((started, name))
        if not due:
            reason = "not_due" if scheduled else "mail_not_configured" if not settings.mail_ready() else "scan_bounds_not_configured"
            return {"started": False, "reason": reason}
        # Preserve email-first ordering for two never-synced legacy sources.
        selected = min(due, key=lambda value: value[0])[1]
    finally:
        conn.close()

    try:
        if selected == "email-primary":
            job_id = start_sync(settings)
        elif (selected.endswith("-file") or selected.endswith("-auto")) and scheduled:
            job_id = start_sync(settings, selected, scheduled=True)
        else:
            job_id = start_sync(settings, selected)
    except SyncConflict as exc:
        return {"started": False, "reason": "already_running", "job_id": exc.job_id}
    except SyncDisabled:
        return {"started": False, "reason": "sync_disabled"}
    except ConfigError as exc:
        return {"started": False, "reason": "config_missing", "detail": str(exc)}
    return {"started": True, "job_id": job_id}


def has_active_run(conn: sqlite3.Connection) -> bool:
    return active_run(conn) is not None
