"""B2 capability and connection snapshots; never infer connectivity from credentials."""

from __future__ import annotations

import sqlite3

from .config import Settings
from .store import active_run, last_success_at, latest_run


B2_FEATURES = (
    "items", "schedule", "recommend", "chat", "notifications",
    "email_push", "web_push", "wechat", "wecom", "website",
)


def capabilities(settings: Settings) -> dict:
    # ``items`` is ready: C's extract_items drafts are persisted with IDs,
    # revisions, source links and an activity projection into legacy events.
    # ``schedule`` is ready from the personal-time increment. The assistant
    # flags follow the explicit switch, not the mere presence of the module.
    # ``notifications`` is ready: the in-app centre can list and mark read.
    # E-mail and Web Push channels are ready only when their real sender is
    # configured; otherwise they must not claim readiness.
    features = {feature: "not_implemented" for feature in B2_FEATURES}
    features["items"] = "ready"
    features["schedule"] = "ready"
    features["notifications"] = "ready"
    features["legacy_events"] = "ready"
    features["source_details"] = "ready"
    from .web_push import push_ready

    features["web_push"] = "ready" if push_ready(settings) else "unavailable"
    # The website adapter exists, but no website connection is configured in
    # this increment; wecom/wechat still have no adapter. Never claim ready.
    features["website"] = "unavailable"
    features["wecom"] = "not_implemented"
    if settings.assistant_enabled:
        from .assistant_adapter import available as assistant_available

        state = "ready" if assistant_available() else "unavailable"
        features["recommend"] = state
        features["chat"] = state
    return {
        "schema_version": "0.2",
        "data_mode": settings.mode,
        "features": features,
    }


def connections(conn: sqlite3.Connection, settings: Settings) -> dict:
    """One locally configured email connection; no invented WeChat/site status."""
    if settings.fixture_mode:
        status = "disconnected"
        success = None
        coverage = "Synthetic fixture only; no real mailbox connection or sync."
    else:
        run = latest_run(conn)
        running = active_run(conn)
        success = last_success_at(conn)
        missing = not settings.mail_ready()
        if missing:
            status = "not_configured"
            coverage = "Local mailbox credentials are missing; no connection attempted."
        elif running is not None:
            status = "syncing"
            coverage = "Read-only sync is running; coverage is not yet confirmed."
        elif run is not None and run["status"] == "failed":
            status = "error"
            coverage = "Latest sync failed; previous successful coverage may be incomplete."
        elif success is not None:
            status = "connected"
            coverage = "Read-only sync completed for the configured date and count limits."
            if run is not None and run["sources_seen"] == 0:
                coverage += " No messages were found within that limited range."
        else:
            status = "disconnected"
            coverage = "Credentials configured but no successful mailbox read has been verified."
        if settings.lookback_days and settings.max_messages:
            coverage += (
                f" Configured range: last {settings.lookback_days} days, "
                f"at most {settings.max_messages} messages."
            )
        else:
            coverage += " Date/count scan bounds are not fully configured."
    return {
        "items": [{
            "id": "email-primary",
            "source_type": "email",
            "label": "Campus mailbox",
            "status": status,
            "last_success_at": success,
            "coverage_note": coverage,
        }],
        "data_mode": settings.mode,
    }
