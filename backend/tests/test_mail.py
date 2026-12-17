"""MIME parsing: encoded subject, HTML body, links, sent vs received time."""

from __future__ import annotations

import os
import subprocess
import sys
from email.message import EmailMessage
from pathlib import Path

from app.mail.reader import html_to_text, parse_message
from app.config import load_settings
from dataclasses import replace
from app.mail.reader import ImapReader


def _build_message(subject_header: str) -> bytes:
    message = EmailMessage()
    message["Subject"] = subject_header
    message["From"] = "campus@example.edu"
    message["Date"] = "Tue, 01 Dec 2026 09:30:00 +0800"
    message.set_content("这是纯文本正文。报名：https://example.invalid/plain")
    message.add_alternative(
        "<html><body><p>这是 <b>HTML</b> 正文。</p>"
        '<p><a href="https://example.invalid/html">报名入口</a></p>'
        "<p>重复链接 https://example.invalid/plain</p></body></html>",
        subtype="html",
    )
    return message.as_bytes()


def test_parse_message_decodes_subject_and_keeps_plain_text():
    raw = _build_message("=?utf-8?b?5qCh5Zut5rS75Yqo6YCa55+l?=")
    parsed = parse_message(raw, uid=7, uidvalidity=42, internaldate=b"01-Dec-2026 09:31:00 +0800")
    assert parsed.uid == 7
    assert parsed.uidvalidity == 42
    assert "校园活动通知" in parsed.subject
    assert "这是纯文本正文" in parsed.body_text
    assert parsed.sent_at is not None and parsed.sent_at.startswith("2026-12-01T09:30:00")
    assert parsed.received_at is not None


def test_links_from_html_and_text_are_deduplicated():
    raw = _build_message("plain subject")
    parsed = parse_message(raw, uid=1, uidvalidity=1, internaldate=None)
    assert "https://example.invalid/plain" in parsed.links
    assert "https://example.invalid/html" in parsed.links
    assert len(parsed.links) == len(set(parsed.links))


def test_html_only_message_falls_back_to_text():
    message = EmailMessage()
    message["Subject"] = "html only"
    message.set_content(
        "<html><body><p>只有 HTML 的正文，链接 <a href='https://example.invalid/x'>这里</a></p></body></html>",
        subtype="html",
    )
    raw = message.as_bytes()
    parsed = parse_message(raw, uid=2, uidvalidity=1, internaldate=None)
    assert "只有 HTML 的正文" in parsed.body_text
    assert "https://example.invalid/x" in parsed.links
    assert parsed.sent_at is None  # no Date header, so sent time stays unknown


def test_html_to_text_keeps_urls_and_drops_markup():
    text, links = html_to_text("<div>你好<br>世界<a href='https://a.example/1'>链接</a></div>")
    assert "你好" in text and "世界" in text
    assert "<div>" not in text
    assert links == ["https://a.example/1"]


def test_wide_scan_respects_range_and_explicit_message_cap(tmp_path, monkeypatch):
    settings = replace(load_settings(tmp_path / "mail.db"), lookback_days=90, max_messages=500,
                       mail_address="synthetic@example.invalid", mail_password="synthetic")
    searches = []

    class Connection:
        def uid(self, *args):
            searches.append(args)
            return "OK", [b" ".join(str(uid).encode() for uid in range(600, 0, -1))]

    reader = ImapReader(settings)
    monkeypatch.setattr(reader, "_select", lambda: Connection())
    monkeypatch.setattr(reader, "_fetch", lambda uid: uid)
    messages = reader.fetch_recent()
    assert messages == list(range(101, 601))
    assert searches[0][:3] == ("SEARCH", None, "SINCE")


def test_parse_message_imports_its_own_policy_in_a_fresh_interpreter():
    """Regression: parse_message used email.policy without importing it.

    In the test session another library had already imported email.policy, so
    the AttributeError only appeared on a real sync whose worker thread was the
    first code to parse a message. A fresh interpreter must import it itself.
    """
    backend = Path(__file__).resolve().parents[1]
    code = (
        "from app.mail.reader import parse_message\n"
        "raw = b'Subject: hello\\r\\n\\r\\nbody text'\n"
        "parsed = parse_message(raw, uid=1, uidvalidity=1, internaldate=None)\n"
        "print(parsed.subject, parsed.body_text)\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=backend,
        capture_output=True,
        text=True,
        timeout=60,
        env={**os.environ, "CAMPUS_RADAR_MODE": "fixture"},
    )
    assert result.returncode == 0, result.stderr[-800:]
    assert "hello" in result.stdout and "body text" in result.stdout
