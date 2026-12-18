"""Background sync: IMAP read → source rows → extraction → events."""

from __future__ import annotations

import logging
import json
import sqlite3
import threading
from contextlib import closing
from typing import Any

from .change_candidates import refresh_candidates_for_source
from .config import ConfigError, Settings
from .db import connect, init_db, utc_now_iso
from .extraction_adapter import (
    ExtractionFailed,
    ExtractionUnavailable,
    classify_result,
    get_extractor,
)
from .item_store import save_items_for_source
from .mail.reader import ImapReader, MailReadError
from .sources import WebsiteFetchError, fetch_website
from .store import (
    active_run,
    create_run,
    database_mode,
    finish_run,
    mark_source_failed,
    mark_source_success,
    pending_sources,
    save_events_for_source,
    source_as_mail,
    upsert_source,
    upsert_source_message,
)

CONNECTIONS = (
    "email-primary", "website-public", "wechat-file", "wecom-file",
    "wechat-auto", "wecom-auto",
)

_start_lock = threading.Lock()
_local_stops: dict[tuple[str, str], threading.Event] = {}


class SyncConflict(RuntimeError):
    """A sync run is already active."""

    def __init__(self, job_id: str, connection_id: str | None = None) -> None:
        super().__init__("a sync job is already running")
        self.job_id = job_id
        self.connection_id = connection_id


class SyncDisabled(RuntimeError):
    """Real source sync is disabled in this mode or for an unconfigured source."""

    code = "SYNC_DISABLED"


class SyncConnectionNotFound(RuntimeError):
    """The requested source connection does not exist."""

    code = "CONNECTION_NOT_FOUND"


def start_sync(settings: Settings, connection_id: str = "email-primary", *, scheduled: bool = False) -> str:
    if connection_id not in CONNECTIONS:
        raise SyncConnectionNotFound(f"unknown source connection: {connection_id}")
    if settings.fixture_mode:
        raise SyncDisabled("fixture mode does not contact real sources; import fixtures instead")
    if connection_id == "website-public" and not settings.website_urls:
        raise SyncDisabled("no website URLs configured; set CAMPUS_RADAR_WEBSITE_URLS")
    with _start_lock, closing(connect(settings.db_path)) as conn:
        init_db(conn, settings.mode)
        conn.execute("BEGIN IMMEDIATE")
        if connection_id.endswith("-file"):
            from .local_sources import configured

            configuration = configured(conn, connection_id.removesuffix("-file"))
            if configuration is None or (scheduled and not configuration["automatic"]):
                raise SyncDisabled("请先保存本机导出文件连接配置")
        if connection_id.endswith("-auto"):
            from .auto_sources import configured as auto_configured

            configuration = auto_configured(conn, connection_id.removesuffix("-auto"))
            if configuration is None or (scheduled and not configuration["automatic"]):
                raise SyncDisabled("请先保存本机自动读取配置")
        running = active_run(conn)
        if running is not None:
            raise SyncConflict(running["id"], running["connection_id"])
        job_id = create_run(conn, settings.mode, connection_id)
        if connection_id.endswith(("-file", "-auto")):
            _local_stops[(str(settings.db_path), job_id)] = threading.Event()
    target = {
        "email-primary": _worker,
        "website-public": _website_worker,
        "wechat-file": _local_worker,
        "wecom-file": _local_worker,
        "wechat-auto": _auto_worker,
        "wecom-auto": _auto_worker,
    }[connection_id]
    thread = threading.Thread(
        target=target, args=(settings, job_id), name=f"sync-{job_id}", daemon=True
    )
    try:
        thread.start()
    except Exception:
        conn = connect(settings.db_path)
        try:
            finish_run(conn, job_id, status="failed", error_code="SYNC_START_FAILED",
                       error_message="同步任务未能启动，请重试")
        finally:
            conn.close()
            with _start_lock:
                _local_stops.pop((str(settings.db_path), job_id), None)
        raise SyncDisabled("同步任务未能启动，请重试") from None
    return job_id


def stop_local_sync(settings, source_type, expected_job):
    from .api import api_error

    with _start_lock:
        conn = connect(settings.db_path)
        try:
            conn.execute("BEGIN IMMEDIATE")
            running = active_run(conn, source_type + "-file")
            if running is not None and running["id"] != expected_job:
                raise api_error(409, "SYNC_CHANGED", "当前任务已变化，请刷新状态后停止")
            conn.execute("UPDATE local_source_connections SET automatic=0,revision=revision+1 WHERE source_type=?", (source_type,))
            conn.commit()
            event = _local_stops.get((str(settings.db_path), running["id"])) if running else None
            if event is not None:
                event.set()
            return {"automatic": False, "job_id": running["id"] if running else None,
                    "stopping": running is not None}
        finally:
            conn.close()


def stop_auto_sync(settings, source_type, expected_job):
    from .api import api_error

    with _start_lock:
        conn = connect(settings.db_path)
        try:
            conn.execute("BEGIN IMMEDIATE")
            running = active_run(conn, source_type + "-auto")
            if running is not None and running["id"] != expected_job:
                raise api_error(409, "SYNC_CHANGED", "当前任务已变化，请刷新状态后停止")
            conn.execute(
                "UPDATE auto_source_connections SET automatic=0,revision=revision+1 WHERE source_type=?",
                (source_type,),
            )
            conn.commit()
            event = _local_stops.get((str(settings.db_path), running["id"])) if running else None
            if event is not None:
                event.set()
            return {"automatic": False, "job_id": running["id"] if running else None,
                    "stopping": running is not None}
        finally:
            conn.close()


def _auto_worker(settings, job_id):
    from .auto_sources import AutoSourceError, account_id, configured, read_rows, selected_folders
    from .source_groups import group_allowed, register_group

    conn = connect(settings.db_path)
    stop = _local_stops[(str(settings.db_path), job_id)]
    seen, written, failed = 0, 0, 0
    try:
        run = conn.execute("SELECT connection_id FROM sync_runs WHERE id=?", (job_id,)).fetchone()
        source_type = run["connection_id"].removesuffix("-auto")
        configuration = configured(conn, source_type)
        if configuration is None:
            raise AutoSourceError("AUTO_SOURCE_MISSING", "本机自动读取配置已缺失")
        config = json.loads(configuration["config_json"])
        if stop.is_set():
            raise InterruptedError
        rows, _report, rooms = read_rows(
            source_type, config, settings,
            allowed_folders=selected_folders(conn, source_type),
        )
        account = account_id(source_type)
        if stop.is_set():
            raise InterruptedError
        for folder, label in rooms.items():
            register_group(conn, source_type, account, folder, label)
        conn.commit()
        source_ids = []
        for row in rows:
            if stop.is_set():
                raise InterruptedError
            if not group_allowed(conn, source_type, account, row["folder"]):
                continue
            message = dict(row)
            message["source_type"] = source_type
            message["account"] = account
            stored = upsert_source_message(conn, **message, synced_at=utc_now_iso())
            source_ids.append(stored["source_id"])
            seen += 1
        conn.execute("UPDATE sync_runs SET sources_seen=? WHERE id=?", (seen, job_id))
        conn.commit()
        for source_id in dict.fromkeys(source_ids):
            if stop.is_set():
                raise InterruptedError
            count, errors = process_pending(conn, limit=1, source_ids=[source_id])
            written += count
            failed += errors
            conn.execute("UPDATE sync_runs SET events_written=? WHERE id=?", (written, job_id))
            conn.commit()
        if stop.is_set():
            raise InterruptedError
        finish_run(
            conn, job_id, status="failed" if failed else "succeeded",
            error_code="PARTIAL_EXTRACTION_FAILED" if failed else None,
            error_message=f"{failed} 条来源提取失败，可核对模型配置后重试" if failed else None,
            sources_seen=seen, events_written=written,
        )
    except InterruptedError:
        finish_run(
            conn, job_id, status="failed", error_code="SYNC_CANCELLED",
            error_message="同步已停止，已完成的来源和提取结果保留",
            sources_seen=seen, events_written=written,
        )
    except AutoSourceError as exc:
        finish_run(
            conn, job_id, status="failed", error_code=exc.code, error_message=str(exc),
            sources_seen=seen, events_written=written,
        )
    except Exception:
        finish_run(
            conn, job_id, status="failed", error_code="AUTO_SOURCE_READ_FAILED",
            error_message="本机自动读取失败，请核对客户端、账号、密钥和读取权限",
            sources_seen=seen, events_written=written,
        )
    finally:
        conn.close()
        with _start_lock:
            _local_stops.pop((str(settings.db_path), job_id), None)


def _local_worker(settings, job_id):
    from .local_sources import account_id, configured, read_rows
    from .source_groups import group_allowed, register_group

    conn = connect(settings.db_path)
    stop = _local_stops[(str(settings.db_path), job_id)]
    seen, written, failed = 0, 0, 0
    try:
        run = conn.execute("SELECT connection_id FROM sync_runs WHERE id=?", (job_id,)).fetchone()
        source_type = run["connection_id"].removesuffix("-file")
        config = json.loads(configured(conn, source_type)["config_json"])
        if stop.is_set():
            raise InterruptedError
        rows, _report, rooms = read_rows(source_type, config)
        account = account_id(source_type, config)
        if stop.is_set():
            raise InterruptedError
        # Catalog registration includes unselected groups, so their names stay
        # available for explicit selection without ingesting their messages.
        for folder, label in rooms.items():
            register_group(conn, source_type, account, folder, label)
        conn.commit()
        source_ids = []
        for row in rows:
            if stop.is_set():
                raise InterruptedError
            if group_allowed(conn, source_type, account, row["folder"]):
                stored = upsert_source_message(conn, **row, synced_at=utc_now_iso())
                source_ids.append(stored["source_id"])
                seen += 1
        conn.execute("UPDATE sync_runs SET sources_seen=? WHERE id=?", (seen, job_id))
        conn.commit()
        for source_id in dict.fromkeys(source_ids):
            if stop.is_set():
                raise InterruptedError
            count, errors = process_pending(conn, limit=1, source_ids=[source_id])
            written += count
            failed += errors
            conn.execute("UPDATE sync_runs SET events_written=? WHERE id=?", (written, job_id))
            conn.commit()
        if stop.is_set():
            raise InterruptedError
        finish_run(conn, job_id, status="failed" if failed else "succeeded",
                   error_code="PARTIAL_EXTRACTION_FAILED" if failed else None,
                   error_message=f"{failed} 条来源提取失败，可核对模型配置后重试" if failed else None,
                   sources_seen=seen, events_written=written)
    except InterruptedError:
        finish_run(conn, job_id, status="failed", error_code="SYNC_CANCELLED",
                   error_message="同步已停止，已完成的来源和提取结果保留", sources_seen=seen, events_written=written)
    except Exception:
        finish_run(conn, job_id, status="failed", error_code="LOCAL_SOURCE_READ_FAILED",
                   error_message="本机导出文件读取失败，请核对路径、JSON 格式、群会话和读取权限",
                   sources_seen=seen, events_written=written)
    finally:
        conn.close()
        with _start_lock:
            _local_stops.pop((str(settings.db_path), job_id), None)


def _website_worker(settings: Settings, job_id: str) -> None:
    conn = connect(settings.db_path)
    init_db(conn)
    sources_seen = 0
    events_written = 0
    failed_pages = 0
    source_ids = []
    try:
        urls = settings.website_urls
        for url in urls:
            try:
                message = fetch_website(url)
            except WebsiteFetchError:
                failed_pages += 1
                continue
            stored = upsert_source_message(conn, **message, synced_at=utc_now_iso())
            source_ids.append(stored["source_id"])
            sources_seen += 1
        if failed_pages == len(urls):
            finish_run(
                conn, job_id, status="failed", error_code="WEBSITE_FETCH_FAILED",
                error_message="all configured website pages failed to fetch",
                sources_seen=0,
            )
            return
        written, failed = process_pending(conn, limit=max(200, len(source_ids)), source_ids=source_ids)
        events_written = written
        if failed_pages:
            finish_run(
                conn, job_id, status="failed", error_code="WEBSITE_PARTIAL_FAILED",
                error_message=f"{failed_pages} of {len(urls)} website page(s) could not be fetched",
                sources_seen=sources_seen, events_written=events_written,
            )
        elif failed:
            finish_run(
                conn, job_id, status="failed", error_code="PARTIAL_EXTRACTION_FAILED",
                error_message=f"{failed} source(s) could not be extracted",
                sources_seen=sources_seen, events_written=events_written,
            )
        else:
            finish_run(
                conn, job_id, status="succeeded",
                sources_seen=sources_seen, events_written=events_written,
            )
    except Exception:
        finish_run(
            conn, job_id, status="failed", error_code="SYNC_FAILED",
            error_message="unexpected error while syncing website sources",
            sources_seen=sources_seen, events_written=events_written,
        )
    finally:
        conn.close()


def _worker(settings: Settings, job_id: str) -> None:
    conn = connect(settings.db_path)
    init_db(conn)
    sources_seen = 0
    events_written = 0
    try:
        settings.require_mail_settings()
        with ImapReader(settings) as reader:
            messages = reader.fetch_recent()
        source_ids = []
        for message in messages:
            stored = upsert_source(
                conn,
                account=settings.mail_address or "",
                folder=settings.mail_folder,
                uidvalidity=message.uidvalidity,
                uid=message.uid,
                subject=message.subject,
                sent_at=message.sent_at,
                received_at=message.received_at,
                body_text=message.body_text,
                links=message.links,
                attachments=getattr(message, "attachments", []),
            )
            source_ids.append(stored["source_id"])
            sources_seen += 1
        written, failed = process_pending(conn, limit=max(200, len(source_ids)), source_ids=source_ids)
        events_written = written
        if failed:
            finish_run(
                conn,
                job_id,
                status="failed",
                error_code="PARTIAL_EXTRACTION_FAILED",
                error_message=f"{failed} source(s) could not be extracted",
                sources_seen=sources_seen,
                events_written=events_written,
            )
        else:
            finish_run(
                conn,
                job_id,
                status="succeeded",
                sources_seen=sources_seen,
                events_written=events_written,
            )
    except ConfigError as exc:
        finish_run(
            conn,
            job_id,
            status="failed",
            error_code="MAIL_CONFIG_MISSING",
            error_message=str(exc),
        )
    except MailReadError:
        finish_run(
            conn,
            job_id,
            status="failed",
            error_code="IMAP_ERROR",
            error_message="IMAP read failed; check local account, TLS and folder settings",
            sources_seen=sources_seen,
        )
    except Exception:  # keep the API alive without logging sensitive exception text
        finish_run(
            conn,
            job_id,
            status="failed",
            error_code="SYNC_FAILED",
            error_message="unexpected error while syncing",
            sources_seen=sources_seen,
        )
    finally:
        conn.close()


def process_pending(
    conn: sqlite3.Connection, limit: int = 200, *, source_ids: list[str] | None = None,
) -> tuple[int, int]:
    """Extract a batch, optionally restricted to the current connector run."""
    written = 0
    failed = 0
    from .source_groups import group_allowed

    data_mode = database_mode(conn)
    for row in pending_sources(conn, limit=limit, source_ids=source_ids):
        if not group_allowed(conn, row["source_type"], row["account"], row["folder"]):
            continue
        mail = source_as_mail(row, data_mode=data_mode)
        try:
            extractor = get_extractor()
            kind, result = classify_result(extractor(mail))
        except ExtractionUnavailable:
            mark_source_failed(conn, row["source_id"], "extraction model unavailable")
            failed += 1
            continue
        except ExtractionFailed:
            mark_source_failed(conn, row["source_id"], "extraction result failed validation")
            failed += 1
            continue
        except Exception:  # model exception text may contain private mail or secrets
            mark_source_failed(conn, row["source_id"], "extraction failed; retry later")
            failed += 1
            continue

        if not group_allowed(conn, row["source_type"], row["account"], row["folder"]):
            continue

        if kind == "items":
            count, skipped = save_items_for_source(conn, row["source_id"], result["items"])
            if count == 0 and skipped:
                mark_source_failed(
                    conn,
                    row["source_id"],
                    f"no usable item from {skipped} candidate(s)",
                )
                failed += 1
                continue
            written += count
            mark_source_success(conn, row["source_id"], count > 0)
            try:
                refresh_candidates_for_source(conn, row["source_id"])
            except Exception as exc:  # candidate links are auxiliary; never fail the source
                logging.getLogger("campus_radar").warning(
                    "change candidate refresh failed: %s", type(exc).__name__
                )
            continue

        # Legacy v0.1 envelope: still supported for older callers and tests.
        if result["is_activity"]:
            events, skipped = save_events_for_source(conn, row["source_id"], result["events"])
            if events == 0:
                mark_source_failed(
                    conn,
                    row["source_id"],
                    f"no usable event from {skipped} candidate(s)",
                )
                failed += 1
                continue
            written += events
            mark_source_success(conn, row["source_id"], True)
        else:
            mark_source_success(conn, row["source_id"], False)
    return written, failed
