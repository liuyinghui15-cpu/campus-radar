"""CLI: read one real mail message and print a local, read-only summary.

Usage (from backend/):
    python -m app.mail.cli --uid 42
    python -m app.mail.cli --uid 42 --json

The account and app password are read from the local .env / environment only.
They are never printed, stored or sent anywhere.
"""

from __future__ import annotations

import argparse
import json
import sys

from ..config import ConfigError, load_settings
from .reader import ImapReader, MailReadError, describe_limits


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Read one mailbox message (read-only)")
    parser.add_argument("--uid", type=int, required=True, help="IMAP UID of the message")
    parser.add_argument("--json", action="store_true", help="print the full message as JSON")
    args = parser.parse_args(argv)

    try:
        settings = load_settings()
        if settings.fixture_mode:
            raise ConfigError("fixture mode cannot read a real mailbox")
        settings.require_mail_credentials()
    except ConfigError as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return 2

    try:
        with ImapReader(settings) as reader:
            message = reader.fetch_one(args.uid)
    except MailReadError as exc:
        print(f"mail error: {exc}", file=sys.stderr)
        return 3

    if args.json:
        print(
            json.dumps(
                {
                    "uid": message.uid,
                    "subject": message.subject,
                    "sent_at": message.sent_at,
                    "received_at": message.received_at,
                    "body_text": message.body_text,
                    "links": message.links,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    print(f"uid: {message.uid}")
    print(f"subject: {message.subject}")
    print(f"sent_at: {message.sent_at}")
    print(f"received_at: {message.received_at}")
    print(f"limits: {describe_limits(message)}")
    print("links:")
    for link in message.links:
        print(f"  - {link}")
    print("---- body ----")
    print(message.body_text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
