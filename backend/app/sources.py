"""Unified source helpers: website adapter, manual import and stable IDs.

B owns source storage; adapters only read external content and normalise it
into the SourceMessage shape (``app.store.upsert_source_message`` writes it).
No cookies, accounts or credentials are stored by these helpers.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import urllib.error
import urllib.request
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit, urlunsplit

SOURCE_TYPES = ("email", "wechat", "wecom", "website", "manual")
WEBSITE_ACCOUNT = "website-public"
MANUAL_ACCOUNT = "manual-local"
WECHAT_ACCOUNT = "wechat-local"
WECOM_ACCOUNT = "wecom-local"
MAX_PAGE_BYTES = 5_000_000
_BLOCK_TAGS = {
    "address", "article", "aside", "blockquote", "br", "dd", "div", "dl", "dt",
    "figcaption", "figure", "footer", "h1", "h2", "h3", "h4", "h5", "h6",
    "header", "hr", "li", "main", "nav", "ol", "p", "pre", "section", "table",
    "tbody", "td", "tfoot", "th", "thead", "tr", "ul",
}
_SKIP_TAGS = {"script", "style", "noscript", "template", "svg"}


class SourceInputError(ValueError):
    """A source adapter produced an unusable message."""


class WebsiteFetchError(RuntimeError):
    """A public page could not be fetched without guessing/truncating content."""


def _stable_id(prefix: str, *parts: object) -> str:
    raw = "|".join(str(part) for part in parts)
    return f"{prefix}_{hashlib.sha1(raw.encode('utf-8')).hexdigest()[:16]}"


def source_id_for_message(
    source_type: str, account: str, folder: str, external_id: str,
    uidvalidity: int = 0, uid: int = 0,
) -> str:
    """Keep the legacy e-mail ID formula; derive a stable ID for other sources."""
    if source_type == "email":
        return _stable_id("src", account, folder, uidvalidity, uid)
    return _stable_id("src", source_type, account, folder, external_id)


def source_content_hash(
    *, subject: str, sent_at: str | None, received_at: str | None,
    body_text: str, links: list[str], channel_label: str,
    coverage_note: str | None = None,
) -> str:
    fields = {
        "subject": subject,
        "sent_at": sent_at,
        "received_at": received_at,
        "body_text": body_text,
        "links": list(links),
        "channel_label": channel_label,
    }
    # Omission retains the pre-coverage digest for existing callers and rows.
    if coverage_note is not None:
        fields["coverage_note"] = coverage_note
    payload = json.dumps(fields, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def validate_message(
    *,
    source_type: str, account: str, folder: str, external_id: str,
    channel_label: str, subject: str, sent_at: str | None,
    received_at: str | None, body_text: str, links: Any,
    coverage_note: str = "",
) -> dict[str, Any]:
    if source_type not in SOURCE_TYPES:
        raise SourceInputError(f"unsupported source_type: {source_type}")
    for name, value in (
        ("account", account), ("folder", folder), ("external_id", external_id),
        ("channel_label", channel_label),
    ):
        if not isinstance(value, str) or not value.strip():
            raise SourceInputError(f"{name} must be a nonempty string")
        if "\n" in value or "\r" in value:
            raise SourceInputError(f"{name} must be a single line")
    if not isinstance(subject, str):
        raise SourceInputError("subject must be a string")
    if not isinstance(body_text, str) or not body_text.strip():
        raise SourceInputError("body_text must be a nonempty string")
    if sent_at is not None and not isinstance(sent_at, str):
        raise SourceInputError("sent_at must be an ISO 8601 string or null")
    if received_at is not None and not isinstance(received_at, str):
        raise SourceInputError("received_at must be an ISO 8601 string or null")
    if isinstance(links, (str, bytes)) or not isinstance(links, (list, tuple)):
        raise SourceInputError("links must be a list of URL strings")
    clean_links: list[str] = []
    for link in links:
        if not isinstance(link, str) or not link.strip():
            raise SourceInputError("links must contain nonempty strings")
        clean_links.append(link)
    if not isinstance(coverage_note, str):
        raise SourceInputError("coverage_note must be a string")
    return {
        "source_type": source_type,
        "account": account,
        "folder": folder,
        "external_id": external_id,
        "channel_label": channel_label,
        "subject": subject,
        "sent_at": sent_at,
        "received_at": received_at,
        "body_text": body_text,
        "links": clean_links,
        "coverage_note": coverage_note,
    }


def canonical_url(url: str) -> str:
    if not isinstance(url, str) or not url.strip() or any(c.isspace() for c in url):
        raise WebsiteFetchError("website URL must be a nonempty URL without whitespace")
    parsed = urlsplit(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise WebsiteFetchError("website URL must use http or https")
    if parsed.username is not None or parsed.password is not None:
        raise WebsiteFetchError("website URL must not contain credentials")
    host = parsed.hostname.lower()
    if ":" in host:
        host = f"[{host}]"
    netloc = host if parsed.port is None else f"{host}:{parsed.port}"
    path = parsed.path or "/"
    return urlunsplit((parsed.scheme.lower(), netloc, path, parsed.query, ""))


class _PageParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.text: list[str] = []
        self.title: list[str] = []
        self.heading: list[str] = []
        self.hrefs: list[str] = []
        self._skip = 0
        self._in_title = False
        self._in_heading = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag in _SKIP_TAGS:
            self._skip += 1
            return
        if self._skip:
            return
        if tag == "title":
            self._in_title = True
        if tag == "h1":
            self._in_heading = True
        if tag == "a":
            for name, value in attrs:
                if name.lower() == "href" and value:
                    self.hrefs.append(value)
        if tag in _BLOCK_TAGS:
            self.text.append("\n")

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag in _BLOCK_TAGS and not self._skip:
            self.text.append("\n")

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in _SKIP_TAGS:
            if self._skip:
                self._skip -= 1
            return
        if self._skip:
            return
        if tag == "title":
            self._in_title = False
        if tag == "h1":
            self._in_heading = False
        if tag in _BLOCK_TAGS:
            self.text.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip:
            return
        if self._in_title:
            self.title.append(data)
        if self._in_heading:
            self.heading.append(data)
        if not self._in_title:
            self.text.append(data)


def parse_html(html: str, base_url: str) -> tuple[str, str, list[str]]:
    parser = _PageParser()
    try:
        parser.feed(html)
        parser.close()
    except Exception as exc:  # malformed pages must not crash the dispatcher
        raise WebsiteFetchError(f"website HTML parse failed ({type(exc).__name__})") from None
    raw_lines = []
    for line in "".join(parser.text).replace("\xa0", " ").splitlines():
        cleaned = re.sub(r"[ \t]+", " ", line).strip()
        if cleaned:
            raw_lines.append(cleaned)
    body = "\n".join(raw_lines)
    title = " ".join("".join(parser.title).split())
    if not title:
        title = " ".join("".join(parser.heading).split())
    links: list[str] = []
    seen: set[str] = set()
    for href in parser.hrefs:
        href = href.strip()
        if not href or href.lower().startswith(("javascript:", "mailto:", "tel:", "data:")):
            continue
        absolute = urljoin(base_url, href)
        parsed = urlsplit(absolute)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            continue
        target = urlunsplit((parsed.scheme.lower(), parsed.netloc, parsed.path or "/",
                             parsed.query, ""))
        if target not in seen:
            seen.add(target)
            links.append(target)
    if not body:
        raise WebsiteFetchError("website page contains no readable text")
    return title, body, links


def _decode_page(raw: bytes, response: Any) -> str:
    charset = response.headers.get_content_charset() if getattr(response, "headers", None) else None
    if not charset:
        probe = raw[:4096].decode("ascii", errors="ignore")
        match = re.search(r"charset\s*=\s*[\"']?([A-Za-z0-9_\-]+)", probe, re.I)
        if match:
            charset = match.group(1)
    try:
        return raw.decode(charset or "utf-8", errors="replace")
    except LookupError:
        return raw.decode("utf-8", errors="replace")


def fetch_website(url: str, *, timeout: float = 15.0) -> dict[str, Any]:
    """Read one public page; no login, cookies, or retries that hide failure."""
    canonical = canonical_url(url)
    request = urllib.request.Request(
        canonical, headers={"User-Agent": "CampusRadar/0.1 (read-only source fetch)"}
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read(MAX_PAGE_BYTES + 1)
            final_url = response.geturl()
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        raise WebsiteFetchError(f"website fetch failed ({type(exc).__name__})") from None
    if len(raw) > MAX_PAGE_BYTES:
        raise WebsiteFetchError("website page exceeds the 5 MB read limit; not stored")
    html = _decode_page(raw, response)
    title, body, links = parse_html(html, final_url or canonical)
    parsed = urlsplit(canonical)
    host = parsed.netloc
    message = {
        "source_type": "website",
        "account": WEBSITE_ACCOUNT,
        "folder": host,
        "external_id": canonical,
        "channel_label": host,
        "subject": title,
        "sent_at": None,
        "received_at": None,
        "body_text": body,
        "links": links,
        "coverage_note": (
            "Public page visible text only; scripts, images, audio and attachments are not "
            "recognised; page content may change between syncs (same URL updates one source)."
        ),
    }
    validate_message(**message)
    return message


def manual_message(payload: Any, index: int = 0) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise SourceInputError(f"manual message {index} must be an object")
    allowed = {
        "external_id", "channel_label", "subject", "body_text", "links",
        "sent_at", "received_at", "coverage_note",
    }
    unknown = set(payload) - allowed
    if unknown:
        raise SourceInputError(
            f"manual message {index} has unknown fields: {', '.join(sorted(unknown))}"
        )
    subject = payload.get("subject", "")
    body_text = payload.get("body_text")
    links = payload.get("links", [])
    if "external_id" in payload:
        external_id = payload["external_id"]
    else:
        seed = json.dumps(
            [subject, body_text, links, payload.get("sent_at"), payload.get("received_at")],
            ensure_ascii=False, sort_keys=True,
        )
        external_id = "manual-" + hashlib.sha1(seed.encode("utf-8")).hexdigest()[:16]
    message = {
        "source_type": "manual",
        "account": MANUAL_ACCOUNT,
        "folder": "manual",
        "external_id": external_id,
        "channel_label": payload.get("channel_label", "手动录入"),
        "subject": subject,
        "sent_at": payload.get("sent_at"),
        "received_at": payload.get("received_at"),
        "body_text": body_text,
        "links": links,
        "coverage_note": payload.get(
            "coverage_note", "Manual import; not an automatic source read."
        ),
    }
    validate_message(**message)
    return message


def export_message(payload: Any, source_type: str, index: int = 0) -> dict[str, Any]:
    """Normalise a user-provided WeChat/WeCom export item; never fetch accounts."""
    if source_type not in ("wechat", "wecom"):
        raise SourceInputError(f"unsupported export source_type: {source_type}")
    if not isinstance(payload, dict):
        raise SourceInputError(f"export message {index} must be an object")
    allowed = {
        "container_id", "external_id", "channel_label", "subject", "body_text",
        "links", "sent_at", "received_at", "coverage_note",
    }
    unknown = set(payload) - allowed
    if unknown:
        raise SourceInputError(
            f"export message {index} has unknown fields: {', '.join(sorted(unknown))}"
        )
    for name in ("container_id", "external_id"):
        value = payload.get(name)
        if not isinstance(value, str) or not value.strip():
            raise SourceInputError(f"export message {index}.{name} must be a nonempty string")
    account = WECHAT_ACCOUNT if source_type == "wechat" else WECOM_ACCOUNT
    label_default = "微信（本地导出）" if source_type == "wechat" else "企业微信（本地导出）"
    message = {
        "source_type": source_type,
        "account": account,
        "folder": payload["container_id"],
        "external_id": payload["external_id"],
        "channel_label": payload.get("channel_label", label_default),
        "subject": payload.get("subject", ""),
        "sent_at": payload.get("sent_at"),
        "received_at": payload.get("received_at"),
        "body_text": payload.get("body_text"),
        "links": payload.get("links", []),
        "coverage_note": payload.get(
            "coverage_note",
            "Local export import (user-provided); not an automatic source read; "
            "export scope and unread media must be confirmed.",
        ),
    }
    validate_message(**message)
    return message


def _run(args: argparse.Namespace) -> int:
    from .config import load_settings
    from .db import connect, init_db
    from .store import upsert_source_message

    settings = load_settings()
    conn = connect(settings.db_path)
    try:
        init_db(conn, settings.mode)
        rows: list[dict[str, Any]] = []
        if args.kind == "website":
            if settings.fixture_mode:
                raise SystemExit(
                    "website fetch is only allowed in real mode; fixture databases must use synthetic inputs"
                )
            for url in args.urls:
                message = fetch_website(url)
                row = upsert_source_message(conn, **message, synced_at=utc_now_iso())
                rows.append({"source_id": row["source_id"], "source_type": row["source_type"],
                             "external_id": row["external_id"]})
        else:
            raw = sys.stdin.read() if args.file == "-" else Path(args.file).read_text(encoding="utf-8")
            parsed = json.loads(raw)
            messages = parsed if isinstance(parsed, list) else parsed.get("messages")
            if not isinstance(messages, list):
                raise SourceInputError("input must be a list or {\"messages\": [...]}")
            for index, payload in enumerate(messages):
                if args.kind == "manual":
                    message = manual_message(payload, index)
                else:
                    message = export_message(payload, args.source_type, index)
                from .source_groups import register_group, group_allowed
                register_group(conn, message["source_type"], message["account"], message["folder"], message["channel_label"])
                if not group_allowed(conn, message["source_type"], message["account"], message["folder"]):
                    continue
                row = upsert_source_message(conn, **message, synced_at=None)
                rows.append({"source_id": row["source_id"], "source_type": row["source_type"],
                             "external_id": row["external_id"]})
        conn.commit()
        print(json.dumps({"ingested": len(rows), "sources": rows}, ensure_ascii=False))
        return 0
    finally:
        conn.close()


def utc_now_iso() -> str:
    from .db import utc_now_iso as now
    return now()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.sources")
    sub = parser.add_subparsers(dest="kind", required=True)
    website = sub.add_parser("website", help="read public page URLs (real mode only)")
    website.add_argument("urls", nargs="+")
    manual = sub.add_parser("manual", help="import a JSON file of manual messages")
    manual.add_argument("file")
    export = sub.add_parser(
        "import", help="import a user-provided WeChat/WeCom local export JSON (not auto-read)"
    )
    export.add_argument("--source-type", required=True, choices=("wechat", "wecom"))
    export.add_argument("file")
    args = parser.parse_args(argv)
    try:
        return _run(args)
    except (SourceInputError, WebsiteFetchError, json.JSONDecodeError) as exc:
        print(f"source input error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
