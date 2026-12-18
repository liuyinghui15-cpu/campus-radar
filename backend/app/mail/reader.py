"""Read-only IMAP access using only ``BODY.PEEK`` and a read-only SELECT."""

from __future__ import annotations

import email
import email.policy
import imaplib
import ssl
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email.header import decode_header, make_header
from email.message import Message
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from typing import Iterable

from ..config import Settings

URL_RE = re.compile(r"https?://[^\s<>\"'）)】\]]+", re.IGNORECASE)
INTERNALDATE_RE = re.compile(rb'INTERNALDATE "([^"]+)"')


class MailReadError(RuntimeError):
    """Raised when the mailbox cannot be read; the message carries no credentials."""


@dataclass
class MailMessage:
    uid: int
    uidvalidity: int
    subject: str
    sent_at: str | None
    received_at: str | None
    body_text: str
    links: list[str] = field(default_factory=list)
    attachments: list[dict] = field(default_factory=list)


class _LinkCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.links: list[str] = []
        self._skip = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("script", "style", "head"):
            self._skip = True
            return
        if tag == "a":
            href = dict(attrs).get("href")
            if href and href.lower().startswith(("http://", "https://")):
                self.links.append(href.strip())
        if tag in ("br", "p", "div", "tr", "li"):
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style", "head"):
            self._skip = False

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self.parts.append(data)


def _decode_header(value: str | None) -> str:
    if not value:
        return ""
    try:
        return str(make_header(decode_header(value)))
    except Exception:
        return value


def html_to_text(html: str) -> tuple[str, list[str]]:
    collector = _LinkCollector()
    collector.feed(html)
    collector.close()
    text = "".join(collector.parts)
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text).strip()
    return text, collector.links


def _payload_text(message: Message) -> str:
    if message.is_multipart():
        plain_parts: list[str] = []
        html_parts: list[str] = []
        for part in message.walk():
            if part.is_multipart():
                continue
            ctype = part.get_content_type()
            disposition = (part.get("Content-Disposition") or "").lower()
            if "attachment" in disposition or part.get_filename():
                continue
            if ctype == "text/plain":
                plain_parts.append(_part_body(part))
            elif ctype == "text/html":
                html_parts.append(_part_body(part))
        if plain_parts:
            return "\n".join(part for part in plain_parts if part.strip())
        if html_parts:
            text, _ = html_to_text("\n".join(html_parts))
            return text
        return ""
    ctype = message.get_content_type()
    body = _part_body(message)
    if ctype == "text/html":
        text, _ = html_to_text(body)
        return text
    return body


def _part_body(part: Message) -> str:
    payload = part.get_payload(decode=True)
    if payload is None:
        value = part.get_payload()
        return value if isinstance(value, str) else ""
    charset = part.get_content_charset() or "utf-8"
    for candidate in (charset, "utf-8", "gb18030", "latin-1"):
        try:
            return payload.decode(candidate, errors="replace")
        except LookupError:
            continue
    return payload.decode("utf-8", errors="replace")


def _collect_links(body_text: str, html: str | None) -> list[str]:
    links: list[str] = []
    if html:
        _, html_links = html_to_text(html)
        links.extend(html_links)
    links.extend(match.group(0) for match in URL_RE.finditer(body_text))
    seen: dict[str, None] = {}
    for link in links:
        cleaned = link.rstrip(".,;:")
        seen.setdefault(cleaned, None)
    return list(seen)


def _html_of(message: Message) -> str | None:
    for part in message.walk():
        if part.get_content_type() == "text/html" and not part.get_filename() and part.get_content_disposition() != "attachment":
            return _part_body(part)
    return None


def parse_message(raw: bytes, uid: int, uidvalidity: int, internaldate: bytes | None) -> MailMessage:
    message = email.message_from_bytes(raw, policy=email.policy.default)
    subject = _decode_header(message.get("Subject"))

    sent_at: str | None = None
    date_header = message.get("Date")
    if date_header:
        try:
            parsed = parsedate_to_datetime(date_header)
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            sent_at = parsed.isoformat(timespec="seconds")
        except (TypeError, ValueError):
            sent_at = None

    received_at: str | None = None
    if internaldate:
        try:
            parsed_received = parsedate_to_datetime(internaldate.decode("ascii", "replace"))
            if parsed_received.tzinfo is None:
                parsed_received = parsed_received.replace(tzinfo=timezone.utc)
            received_at = parsed_received.isoformat(timespec="seconds")
        except (TypeError, ValueError):
            received_at = None

    from .attachments import MAX_MAIL_ATTACHMENT_CHARS, extract_attachment, attachment_body

    attachments = []
    remaining_chars = MAX_MAIL_ATTACHMENT_CHARS
    has_attachment_text = False
    for part in message.walk():
        if part.get_filename() or part.get_content_disposition() == "attachment":
            if len(attachments) >= 12:
                attachments.append({"id": "attachment_limit", "name": "其余附件", "mime": "", "size": 0, "status": "attachment_limit", "segments": []})
                break
            separator_chars = 2 if has_attachment_text else 0
            attachment = extract_attachment(
                part, len(attachments) + 1, max_chars=remaining_chars - separator_chars,
            )
            included = attachment_body([attachment])
            if included:
                remaining_chars -= separator_chars + len(included)
                has_attachment_text = True
            attachments.append(attachment)
    body_text = _payload_text(message).strip()
    supplement = attachment_body(attachments)
    if supplement:
        body_text = "\n\n".join(value for value in (body_text, supplement) if value)
    links = _collect_links(body_text, _html_of(message))
    return MailMessage(
        uid=uid,
        uidvalidity=uidvalidity,
        subject=subject,
        sent_at=sent_at,
        received_at=received_at,
        body_text=body_text,
        links=links,
        attachments=attachments,
    )


class ImapReader:
    """Thin, read-only IMAP wrapper. Credentials stay in memory only."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._conn: imaplib.IMAP4_SSL | None = None

    def __enter__(self) -> "ImapReader":
        settings = self.settings
        if settings.fixture_mode:
            raise MailReadError("fixture mode cannot connect to a real mailbox")
        settings.require_mail_credentials()
        try:
            context = ssl.create_default_context(purpose=ssl.Purpose.SERVER_AUTH)
            conn = imaplib.IMAP4_SSL(
                settings.imap_host, settings.imap_port, ssl_context=context
            )
            conn.login(settings.mail_address or "", settings.mail_password or "")
        except imaplib.IMAP4.error as exc:
            raise MailReadError("IMAP login failed; check the account and app password") from exc
        except ssl.SSLError as exc:
            raise MailReadError("IMAP TLS certificate or hostname verification failed") from exc
        except OSError as exc:
            raise MailReadError(f"cannot reach {settings.imap_host}:{settings.imap_port}") from exc
        self._conn = conn
        return self

    def __exit__(self, *exc_info: object) -> None:
        if self._conn is None:
            return
        try:
            self._conn.logout()
        except Exception:
            pass
        self._conn = None

    def _select(self) -> imaplib.IMAP4_SSL:
        assert self._conn is not None
        status, data = self._conn.select(self.settings.mail_folder, readonly=True)
        if status != "OK":
            raise MailReadError(f"cannot open folder {self.settings.mail_folder!r} read-only")
        return self._conn

    def _uidvalidity(self) -> int:
        assert self._conn is not None
        _typ, values = self._conn.response("UIDVALIDITY")
        if values and values[0]:
            try:
                return int(values[0])
            except (TypeError, ValueError):
                pass
        status, data = self._conn.status(self.settings.mail_folder, "(UIDVALIDITY)")
        if status == "OK" and data and data[0]:
            text = data[0].decode() if isinstance(data[0], bytes) else str(data[0])
            match = re.search(r"UIDVALIDITY (\d+)", text)
            if match:
                return int(match.group(1))
        raise MailReadError("server did not report UIDVALIDITY")

    def _fetch(self, uid: int) -> MailMessage:
        assert self._conn is not None
        status, data = self._conn.uid("FETCH", str(uid), "(UID BODY.PEEK[] INTERNALDATE)")
        if status != "OK" or not data:
            raise MailReadError(f"cannot fetch message uid {uid}")
        raw: bytes | None = None
        internal: bytes | None = None
        for item in data:
            if isinstance(item, tuple):
                meta, payload = item[0], item[1]
                raw = payload
                found = INTERNALDATE_RE.search(meta or b"")
                internal = found.group(1) if found else None
                break
        if raw is None:
            raise MailReadError(f"empty body for uid {uid}")
        return parse_message(raw, uid, self._uidvalidity(), internal)

    def fetch_recent(self) -> list[MailMessage]:
        """Fetch at most ``max_messages`` messages since ``lookback_days`` ago."""
        settings = self.settings
        settings.require_mail_settings()
        conn = self._select()
        since = (datetime.now() - timedelta(days=settings.lookback_days)).strftime("%d-%b-%Y")
        status, data = conn.uid("SEARCH", None, "SINCE", since)
        if status != "OK":
            raise MailReadError("IMAP search failed")
        uids = sorted({int(item) for item in (data[0] or b"").split() if item.isdigit()})
        uids = uids[-settings.max_messages :]
        messages = [self._fetch(uid) for uid in uids]
        return messages

    def fetch_one(self, uid: int) -> MailMessage:
        self._select()
        return self._fetch(uid)


def describe_limits(message: MailMessage) -> dict[str, object]:
    return {
        "body_chars": len(message.body_text),
        "links": len(message.links),
        "has_sent_at": message.sent_at is not None,
        "has_received_at": message.received_at is not None,
    }


def iter_subjects(messages: Iterable[MailMessage]) -> list[str]:
    return [message.subject for message in messages]
