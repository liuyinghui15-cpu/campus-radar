"""Web Push subscriptions and reminder delivery.

The protocol draft is ``docs/tasks/B_WebPush订阅与发送协议草案_2026-12-15.md``.
VAPID keys stay in the local ``backend/.env``; subscription endpoints and keys
are capability data and are never logged or echoed by API responses.
"""

from __future__ import annotations

import argparse
import base64
import importlib.util
import json
import math
import re
import sqlite3
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote, urlsplit

from .config import Settings
from .db import SHANGHAI, utc_now_iso

MAX_ENDPOINT_LENGTH = 4096
MAX_KEY_LENGTH = 512
_BASE64URL = re.compile(r"^[A-Za-z0-9_\-]+={0,2}$")


class PushSubscriptionError(ValueError):
    """The browser supplied an unusable PushSubscription."""


class WebPushError(RuntimeError):
    """A push delivery failed without exposing endpoint/key/server details."""


class SubscriptionGone(RuntimeError):
    """The push service reported the subscription as permanently gone."""


def backup_before_web_push_upgrade(conn: sqlite3.Connection) -> Path | None:
    names = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "items" not in names or "web_push_subscriptions" in names:
        return None
    db_file = conn.execute("PRAGMA database_list").fetchone()[2]
    if not db_file:
        raise ValueError("cannot upgrade in-memory database without backup")
    target = Path(db_file).with_name(Path(db_file).name + ".pre-web-push-v03.bak")
    if target.exists():
        raise ValueError(
            f"web push migration backup already exists: {target}; inspect manually"
        )
    backup = sqlite3.connect(str(target))
    try:
        conn.backup(backup)
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    finally:
        backup.close()
    return target


def dependency_available() -> bool:
    return importlib.util.find_spec("pywebpush") is not None


def push_ready(settings: Settings) -> bool:
    """Server-side Web Push can be offered only with VAPID config + sender library."""
    return settings.push_configured() and dependency_available()


def _key(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > MAX_KEY_LENGTH:
        raise PushSubscriptionError(f"{field} must be a nonempty base64url string")
    if not _BASE64URL.match(value):
        raise PushSubscriptionError(f"{field} must be base64url text")
    return value


def _endpoint(value: Any) -> str:
    if not isinstance(value, str) or not value or len(value) > MAX_ENDPOINT_LENGTH:
        raise PushSubscriptionError("endpoint must be a nonempty https URL")
    if any(character.isspace() for character in value):
        raise PushSubscriptionError("endpoint must not contain whitespace")
    parsed = urlsplit(value)
    if parsed.scheme != "https" or not parsed.hostname:
        raise PushSubscriptionError("endpoint must be an https URL")
    if parsed.username is not None or parsed.password is not None:
        raise PushSubscriptionError("endpoint must not contain credentials")
    if parsed.fragment:
        raise PushSubscriptionError("endpoint must not contain a fragment")
    return value


def _expiration(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise PushSubscriptionError("expirationTime must be a number or null")
    if not math.isfinite(value) or value < 0 or value > 4102444800000:
        raise PushSubscriptionError("expirationTime is out of range")
    try:
        moment = datetime.fromtimestamp(value / 1000, timezone.utc).astimezone(SHANGHAI)
    except (OverflowError, OSError, ValueError) as exc:
        raise PushSubscriptionError("expirationTime is out of range") from exc
    return moment.isoformat(timespec="seconds")


def parse_subscription(payload: Any) -> dict[str, Any]:
    """Validate the browser PushSubscription JSON subset this backend stores."""
    if not isinstance(payload, dict) or set(payload) != {"endpoint", "expirationTime", "keys"}:
        raise PushSubscriptionError(
            "subscription must contain exactly endpoint, expirationTime and keys"
        )
    keys = payload.get("keys")
    if not isinstance(keys, dict) or set(keys) != {"p256dh", "auth"}:
        raise PushSubscriptionError("keys must contain exactly p256dh and auth")
    return {
        "endpoint": _endpoint(payload.get("endpoint")),
        "expiration_time": _expiration(payload.get("expirationTime")),
        "p256dh": _key(keys.get("p256dh"), "p256dh"),
        "auth": _key(keys.get("auth"), "auth"),
    }


def _meta(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "status": row["status"],
        "failure_count": row["failure_count"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "last_success_at": row["last_success_at"],
        "last_failure_at": row["last_failure_at"],
    }


def upsert_subscription(
    conn: sqlite3.Connection, payload: Any
) -> tuple[dict[str, Any], bool]:
    data = parse_subscription(payload)
    now = utc_now_iso()
    existing = conn.execute(
        "SELECT * FROM web_push_subscriptions WHERE endpoint = ?", (data["endpoint"],)
    ).fetchone()
    if existing is not None:
        conn.execute(
            "UPDATE web_push_subscriptions SET p256dh = ?, auth = ?, expiration_time = ?, "
            "status = 'active', failure_count = 0, updated_at = ? WHERE id = ?",
            (data["p256dh"], data["auth"], data["expiration_time"], now, existing["id"]),
        )
        conn.commit()
        row = conn.execute(
            "SELECT * FROM web_push_subscriptions WHERE id = ?", (existing["id"],)
        ).fetchone()
        return _meta(row), False
    ident = "sub_" + uuid.uuid4().hex[:20]
    conn.execute(
        "INSERT INTO web_push_subscriptions "
        "(id, endpoint, p256dh, auth, expiration_time, status, failure_count, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, 'active', 0, ?, ?)",
        (ident, data["endpoint"], data["p256dh"], data["auth"],
         data["expiration_time"], now, now),
    )
    conn.commit()
    row = conn.execute("SELECT * FROM web_push_subscriptions WHERE id = ?", (ident,)).fetchone()
    return _meta(row), True


def list_subscriptions(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    expire_subscriptions(conn)
    rows = conn.execute(
        "SELECT * FROM web_push_subscriptions ORDER BY created_at, id"
    ).fetchall()
    return [_meta(row) for row in rows]


def delete_subscription(conn: sqlite3.Connection, subscription_id: str) -> None:
    """Idempotent delete: absent subscriptions are already unsubscribed."""
    conn.execute("DELETE FROM web_push_subscriptions WHERE id = ?", (subscription_id,))
    conn.commit()


def active_subscription_count(conn: sqlite3.Connection) -> int:
    expire_subscriptions(conn)
    return int(
        conn.execute(
            "SELECT count(*) FROM web_push_subscriptions WHERE status = 'active'"
        ).fetchone()[0]
    )


def has_active_subscription(conn: sqlite3.Connection) -> bool:
    return active_subscription_count(conn) > 0


def expire_subscriptions(conn: sqlite3.Connection) -> None:
    """Expire browser-reported deadlines without counting a delivery attempt."""
    conn.execute(
        "UPDATE web_push_subscriptions SET status='invalid', updated_at=? "
        "WHERE status='active' AND expiration_time IS NOT NULL "
        "AND julianday(expiration_time)<=julianday(?)",
        (utc_now_iso(), utc_now_iso()),
    )
    conn.commit()


def reminder_payload(conn: sqlite3.Connection, reminder: dict[str, Any]) -> dict[str, Any]:
    from .reminders import _reminder_text

    title, body = _reminder_text(conn, reminder)
    item_id = reminder["item_id"]
    reminder_id = reminder["id"]
    return {
        "title": title,
        "body": body,
        "tag": f"reminder-{reminder_id}",
        "url": "/#inbox/" + quote(str(item_id), safe=""),
        "data": {"kind": "reminder", "reminder_id": reminder_id, "item_id": item_id},
    }


def _default_sender(settings: Settings) -> Callable[[dict[str, Any], str, Settings], None]:
    def send(subscription: dict[str, Any], payload: str, _settings: Settings = settings) -> None:
        if not _settings.push_configured():
            raise WebPushError("web push is not configured")
        try:
            from pywebpush import WebPushException, webpush
        except Exception:
            raise WebPushError("pywebpush is not available") from None
        try:
            webpush(
                subscription_info={
                    "endpoint": subscription["endpoint"],
                    "keys": {"p256dh": subscription["p256dh"], "auth": subscription["auth"]},
                },
                data=payload,
                vapid_private_key=_settings.vapid_private_key,
                vapid_claims={"sub": _settings.vapid_subject},
                ttl=_settings.push_ttl_seconds,
                timeout=15,
            )
        except WebPushException as exc:
            response = getattr(exc, "response", None)
            status = getattr(response, "status_code", None)
            if status in (404, 410):
                raise SubscriptionGone("push subscription is gone") from None
            raise WebPushError(
                f"web push delivery failed ({type(exc).__name__})"
            ) from None
        except Exception as exc:
            raise WebPushError(
                f"web push delivery failed ({type(exc).__name__})"
            ) from None

    return send


def generate_vapid_keys() -> tuple[str, str]:
    """Generate an uncompressed P-256 public key + raw private key (base64url)."""
    try:
        from cryptography.hazmat.primitives import serialization
        from py_vapid import Vapid02
    except Exception:
        raise WebPushError("pywebpush/py_vapid is not installed") from None
    vapid = Vapid02()
    vapid.generate_keys()
    public = vapid.public_key.public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    private = vapid.private_key.private_numbers().private_value.to_bytes(32, "big")

    def encode(value: bytes) -> str:
        return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")

    return encode(public), encode(private)


def make_web_push_handler(
    settings: Settings,
    send: Callable[[dict[str, Any], str, Settings], None] | None = None,
) -> Callable[[sqlite3.Connection, dict[str, Any]], None]:
    sender = send or _default_sender(settings)

    def handler(conn: sqlite3.Connection, reminder: dict[str, Any]) -> None:
        if reminder["channel"] != "web_push":
            raise WebPushError("channel has no web push deliverer")
        expire_subscriptions(conn)
        subscriptions = conn.execute(
            "SELECT * FROM web_push_subscriptions WHERE status = 'active' ORDER BY id"
        ).fetchall()
        if not subscriptions:
            raise WebPushError("no active push subscription")
        payload = json.dumps(reminder_payload(conn, reminder), ensure_ascii=False)
        now = utc_now_iso()
        accepted = 0
        failures: list[str] = []
        for row in subscriptions:
            # A different device may have been revoked while an earlier send
            # was in flight. Recheck before starting each external request.
            current = conn.execute(
                "SELECT * FROM web_push_subscriptions WHERE id=? AND status='active' "
                "AND (expiration_time IS NULL OR julianday(expiration_time)>julianday(?))",
                (row["id"], utc_now_iso()),
            ).fetchone()
            if current is None:
                continue
            try:
                sender(dict(current), payload, settings)
            except SubscriptionGone:
                failures.append("SubscriptionGone")
                conn.execute(
                    "UPDATE web_push_subscriptions SET status = 'invalid', "
                    "failure_count = failure_count + 1, last_failure_at = ?, updated_at = ? "
                    "WHERE id = ?",
                    (now, now, row["id"]),
                )
            except Exception as exc:
                failures.append(type(exc).__name__)
                conn.execute(
                    "UPDATE web_push_subscriptions SET failure_count = failure_count + 1, "
                    "last_failure_at = ?, updated_at = ? WHERE id = ?",
                    (now, now, row["id"]),
                )
            else:
                accepted += 1
                conn.execute(
                    "UPDATE web_push_subscriptions SET last_success_at = ?, "
                    "failure_count = 0, updated_at = ? WHERE id = ?",
                    (now, now, row["id"]),
                )
        # Persist subscription outcomes before dispatch_due handles the reminder
        # failure path (which rolls back its own transaction).
        conn.commit()
        if accepted == 0:
            detail = f" ({failures[0]})" if failures else ""
            raise WebPushError(f"no push subscription accepted the message{detail}")

    return handler


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.web_push")
    commands = parser.add_subparsers(dest="command", required=True)
    generate = commands.add_parser("generate", help="generate local VAPID env values")
    generate.add_argument(
        "--subject", default="mailto:admin@example.invalid",
        help="VAPID subject (mailto:... or https://...)",
    )
    args = parser.parse_args(argv)
    if args.command == "generate":
        subject = args.subject.strip()
        if not (subject.startswith("mailto:") or subject.startswith("https://")) or "\n" in subject:
            print("subject must start with mailto: or https://", file=sys.stderr)
            return 2
        try:
            public, private = generate_vapid_keys()
        except WebPushError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        print(f"CAMPUS_RADAR_VAPID_PUBLIC_KEY={public}")
        print(f"CAMPUS_RADAR_VAPID_PRIVATE_KEY={private}")
        print(f"CAMPUS_RADAR_VAPID_SUBJECT={subject}")
        print(
            "Store these lines only in local backend/.env; do not commit or share the private key.",
            file=sys.stderr,
        )
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
