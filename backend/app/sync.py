"""Background sync: IMAP read → source rows → extraction → events."""

from __future__ import annotations

import sqlite3
import threading
from typing import Any

from .config import ConfigError, Settings
from .db import connect, init_db
from .extraction_adapter import (
    ExtractionFailed,
    ExtractionUnavailable,
    classify_result,
    get_extractor,
)
from .item_store import save_items_for_source
from .mail.reader import ImapReader, MailReadError
from .store import (
    active_run,
    create_run,
    finish_run,
    mark_source_failed,
    mark_source_success,
    pending_sources,
    save_events_for_source,
    source_as_mail,
    upsert_source,
)

_start_lock = threading.Lock()


class SyncConflict(RuntimeError):
    """A sync run is already active."""

    def __init__(self, job_id: str) -> None:
        super().__init__("a sync job is already running")
        self.job_id = job_id


class SyncDisabled(RuntimeError):
    """Real mailbox sync is disabled in this mode."""

    code = "SYNC_DISABLED"


def start_sync(settings: Settings) -> str:
    if settings.fixture_mode:
        raise SyncDisabled("fixture mode does not contact a mailbox; import fixtures instead")
    with _start_lock:
        conn = connect(settings.db_path)
        init_db(conn, settings.mode)
        running = active_run(conn)
        if running is not None:
            conn.close()
            raise SyncConflict(running["id"])
        job_id = create_run(conn, settings.mode)
        conn.close()
    thread = threading.Thread(
        target=_worker, args=(settings, job_id), name=f"sync-{job_id}", daemon=True
    )
    thread.start()
    return job_id


def _worker(settings: Settings, job_id: str) -> None:
    print("DBG worker start", job_id, flush=True)  # DBG-REMOVE
    conn = connect(settings.db_path)
    try:
        init_db(conn)
    except BaseException as probe:  # DBG-REMOVE
        print("DBG init_db failed", type(probe).__name__, str(probe)[:300], flush=True)  # DBG-REMOVE
        raise  # DBG-REMOVE
    sources_seen = 0
    events_written = 0
    try:
        settings.require_mail_settings()
        print("DBG require ok", flush=True)  # DBG-REMOVE
        with ImapReader(settings) as reader:
            messages = reader.fetch_recent()
        for message in messages:
            upsert_source(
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
            )
            sources_seen += 1
        written, failed = process_pending(conn)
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
        print("DBG ConfigError handler", type(exc).__name__, flush=True)  # DBG-REMOVE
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
    except Exception as exc:  # keep the API alive without logging sensitive exception text
        print("DBG generic handler", type(exc).__name__, str(exc)[:300], flush=True)  # DBG-REMOVE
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


def process_pending(conn: sqlite3.Connection, limit: int = 200) -> tuple[int, int]:
    """Extract every pending source. Returns (items_written, failed_sources)."""
    written = 0
    failed = 0
    for row in pending_sources(conn, limit=limit):
        mail = source_as_mail(row)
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
