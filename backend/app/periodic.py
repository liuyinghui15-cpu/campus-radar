"""Periodic read-only sync for configured email/website connections.

One tick is deliberately boring: if no source is configured, the database is in
fixture mode, or a run is already active, it does nothing and says why. When
both email and website are configured, the connection whose most recent run
started earlier is chosen, so each source gets a turn. The loop never lets one
failed tick kill the schedule.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from .config import ConfigError, Settings
from .db import connect, init_db
from .store import active_run, latest_run
from .sync import SyncConflict, SyncDisabled, start_sync


def sync_tick(settings: Settings) -> dict[str, Any]:
    """Start one sync if it is safe to do so. Returns a small status record."""
    if settings.fixture_mode:
        return {"started": False, "reason": "fixture_mode"}
    email_ready = (
        settings.mail_ready()
        and settings.lookback_days is not None
        and settings.max_messages is not None
    )
    website_ready = settings.website_ready()
    if not email_ready and not website_ready:
        if not settings.mail_ready():
            return {"started": False, "reason": "mail_not_configured"}
        return {"started": False, "reason": "scan_bounds_not_configured"}

    selected = "email-primary"
    conn = connect(settings.db_path)
    try:
        init_db(conn, settings.mode)
        running = active_run(conn)
        if running is not None:
            return {"started": False, "reason": "already_running", "job_id": running["id"]}
        if email_ready and website_ready:
            email_latest = latest_run(conn, "email-primary")
            website_latest = latest_run(conn, "website-public")
            if website_latest is None:
                selected = "website-public" if email_latest is not None else "email-primary"
            elif email_latest is None:
                selected = "email-primary"
            elif website_latest["started_at"] < email_latest["started_at"]:
                selected = "website-public"
        elif website_ready:
            selected = "website-public"
    finally:
        conn.close()

    try:
        job_id = (
            start_sync(settings)
            if selected == "email-primary"
            else start_sync(settings, selected)
        )
    except SyncConflict as exc:
        return {"started": False, "reason": "already_running", "job_id": exc.job_id}
    except SyncDisabled:
        return {"started": False, "reason": "sync_disabled"}
    except ConfigError as exc:
        return {"started": False, "reason": "config_missing", "detail": str(exc)}
    return {"started": True, "job_id": job_id}


def has_active_run(conn: sqlite3.Connection) -> bool:
    return active_run(conn) is not None
