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

    features["email_push"] = "ready" if settings.email_ready() else "unavailable"
    features["web_push"] = "ready" if push_ready(settings) else "unavailable"
    # Website readiness follows configuration. Local export imports have their
    # own capability keys; direct client scheduling still has a separate status.
    features["website"] = "ready" if settings.website_ready() else "unavailable"
    features["wecom"] = "not_implemented"
    from .local_sources import feature_state

    features["wechat_import"] = feature_state(settings, "wechat")
    features["wecom_import"] = feature_state(settings, "wecom")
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
    """Report only locally configured connections; no invented third-party status."""
    items: list[dict[str, str | None]] = []
    if settings.fixture_mode:
        status = "disconnected"
        success = None
        coverage = "Synthetic fixture only; no real mailbox connection or sync."
    else:
        run = latest_run(conn, "email-primary")
        running = active_run(conn, "email-primary")
        success = last_success_at(conn, "email-primary")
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
        counts = {row["extract_status"]: row["n"] for row in conn.execute(
            "SELECT extract_status,COUNT(*) AS n FROM sources WHERE source_type='email' "
            "AND account=? AND folder=? GROUP BY extract_status",
            (settings.mail_address or "", settings.mail_folder),
        )}
        coverage += f" Folder: {settings.mail_folder}."
        if run is not None:
            coverage += f" 最近一轮读取 {run['sources_seen']} 封。"
        coverage += (
            f" 当前文件夹已保存 {sum(counts.values())} 封，其中 {counts.get('succeeded', 0)} 封含事项、"
            f"{counts.get('not_activity', 0)} 封未提取出事项、{counts.get('pending', 0)} 封待提取、"
            f"{counts.get('failed', 0)} 封提取失败。"
        )
    items.append({
        "id": "email-primary",
        "source_type": "email",
        "label": "Campus mailbox",
        "status": status,
        "last_success_at": success,
        "coverage_note": coverage,
    })
    if not settings.fixture_mode and settings.website_urls:
        website_run = latest_run(conn, "website-public")
        website_running = active_run(conn, "website-public")
        website_success = last_success_at(conn, "website-public")
        coverage = "Read-only public pages; visible text and links only; images, audio and attachments are not recognised."
        if website_running is not None:
            website_status = "syncing"
            coverage = "Read-only website sync is running; coverage is not yet confirmed. " + coverage
        elif website_run is not None and website_run["status"] == "failed":
            website_status = "error"
            coverage = "Latest website sync failed; previous successful coverage may be incomplete. " + coverage
        elif website_success is not None:
            website_status = "connected"
            coverage = "Read-only website sync completed for the configured pages. " + coverage
            if website_run is not None and website_run["sources_seen"] == 0:
                coverage += " No sources were found within the configured pages."
        else:
            website_status = "disconnected"
            coverage = "Website URLs configured but no successful read has been verified. " + coverage
        coverage += f" Configured pages: {len(settings.website_urls)}."
        items.append({
            "id": "website-public",
            "source_type": "website",
            "label": "Public websites",
            "status": website_status,
            "last_success_at": website_success,
            "coverage_note": coverage,
        })
    if not settings.fixture_mode:
        from .local_sources import SOURCE_TYPES, connection_snapshot

        items.extend(connection_snapshot(conn, settings, kind) for kind in SOURCE_TYPES)
    return {
        "items": items,
        "data_mode": settings.mode,
    }
