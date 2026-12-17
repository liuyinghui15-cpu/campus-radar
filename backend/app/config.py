"""Configuration for the Campus Radar backend.

All values come from the environment (a local ``.env`` is loaded when present).
Mail credentials are never logged, echoed or stored in the database.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

try:  # optional: only needed if a local .env file is used
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).resolve().parents[1] / ".env", interpolate=False)
except Exception:  # pragma: no cover - dotenv is optional
    pass


BACKEND_DIR = Path(__file__).resolve().parents[1]
DEFAULT_DB_DIR = BACKEND_DIR / "data"
# The old single-mode default database must not silently become a shared database.
LEGACY_DB_PATH = DEFAULT_DB_DIR / "campus_radar.db"
FIXTURE_REFERENCE_NOW = "2026-12-01T00:00:00+08:00"  # v0.1 sample is on Dec 2


MODE_REAL = "real"
MODE_FIXTURE = "fixture"


class ConfigError(RuntimeError):
    """Raised when a required setting is missing for the requested operation."""


def _env(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name)
    if value is None:
        return default
    value = value.strip()
    return value or default


def _env_int(name: str, default: int | None = None) -> int | None:
    raw = _env(name)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be an integer") from exc


@dataclass(frozen=True)
class Settings:
    mode: str
    db_path: Path
    imap_host: str
    imap_port: int
    mail_address: str | None
    mail_password: str | None
    mail_folder: str
    lookback_days: int | None
    max_messages: int | None
    api_host: str
    api_port: int
    demo_reference_at: str | None = None
    # Assistant endpoints stay closed until the rule baseline passes review.
    assistant_enabled: bool = False
    # 0 disables the in-process reminder loop; positive values are seconds.
    dispatch_seconds: int = 0
    # Reminder e-mail delivery. Without host/user/password, email reminders stay pending.
    smtp_host: str | None = None
    smtp_port: int = 465
    smtp_user: str | None = None
    smtp_password: str | None = None
    smtp_from: str | None = None
    smtp_to: str | None = None
    # Web Push / VAPID. Without all three values, web_push reminders stay pending.
    vapid_public_key: str | None = None
    vapid_private_key: str | None = None
    vapid_subject: str | None = None
    push_ttl_seconds: int = 3600
    # Public pages fetched by the website adapter; empty means not configured.
    website_urls: tuple[str, ...] = ()
    # 0 disables the periodic mailbox sync; positive values are seconds.
    sync_seconds: int = 0

    @property
    def fixture_mode(self) -> bool:
        return self.mode == MODE_FIXTURE

    def website_ready(self) -> bool:
        return not self.fixture_mode and bool(self.website_urls)

    def push_configured(self) -> bool:
        return bool(self.vapid_public_key and self.vapid_private_key and self.vapid_subject)

    def email_ready(self) -> bool:
        return bool(self.smtp_host and self.smtp_user and self.smtp_password
                    and (self.smtp_from or self.smtp_user) and self.smtp_to)

    def mail_ready(self) -> bool:
        return bool(self.mail_address and self.mail_password)

    def require_mail_credentials(self) -> None:
        missing = [
            name for name, value in (
                ("MAIL_ADDRESS", self.mail_address), ("MAIL_PASSWORD", self.mail_password)
            ) if not value
        ]
        if missing:
            raise ConfigError("missing mail settings: " + ", ".join(missing))

    def require_mail_settings(self) -> None:
        self.require_mail_credentials()
        missing = [
            name
            for name, value in (
                ("MAIL_LOOKBACK_DAYS", self.lookback_days),
                ("MAIL_MAX_MESSAGES", self.max_messages),
            )
            if value is None
        ]
        if missing:
            raise ConfigError("missing mail settings: " + ", ".join(missing))
        if self.lookback_days is not None and self.lookback_days <= 0:
            raise ConfigError("MAIL_LOOKBACK_DAYS must be positive")
        if self.max_messages is not None and self.max_messages <= 0:
            raise ConfigError("MAIL_MAX_MESSAGES must be positive")


def load_settings(db_path: str | Path | None = None) -> Settings:
    mode = (_env("CAMPUS_RADAR_MODE", MODE_REAL) or MODE_REAL).lower()
    if mode not in (MODE_REAL, MODE_FIXTURE):
        raise ConfigError("CAMPUS_RADAR_MODE must be 'real' or 'fixture'")
    default_db = DEFAULT_DB_DIR / ("fixture.db" if mode == MODE_FIXTURE else "real.db")
    raw_db = db_path or _env("CAMPUS_RADAR_DB") or str(default_db)
    db = Path(raw_db).expanduser().resolve()
    if db == LEGACY_DB_PATH.resolve():
        raise ConfigError(
            "legacy campus_radar.db may mix fixture and real data; choose separate "
            "CAMPUS_RADAR_DB paths and migrate explicitly"
        )
    reference = _env("CAMPUS_RADAR_DEMO_NOW", FIXTURE_REFERENCE_NOW) if mode == MODE_FIXTURE else None
    # Validate the reference even if the caller only uses event detail endpoints.
    if reference is not None:
        from datetime import datetime

        try:
            parsed = datetime.fromisoformat(reference.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                raise ValueError("missing offset")
        except ValueError as exc:
            raise ConfigError("CAMPUS_RADAR_DEMO_NOW must be an ISO 8601 datetime with timezone") from exc
    raw_ttl = _env_int("CAMPUS_RADAR_PUSH_TTL_SECONDS", 3600)
    push_ttl_seconds = max(0, 3600 if raw_ttl is None else raw_ttl)
    raw_websites = _env("CAMPUS_RADAR_WEBSITE_URLS", "") or ""
    website_urls: list[str] = []
    if raw_websites:
        from .sources import canonical_url
        for part in raw_websites.replace("\r", "").replace("\n", ",").split(","):
            if not part.strip():
                continue
            try:
                url = canonical_url(part.strip())
            except Exception as exc:
                raise ConfigError(
                    "CAMPUS_RADAR_WEBSITE_URLS must contain valid http(s) URLs"
                ) from exc
            if url not in website_urls:
                website_urls.append(url)
    return Settings(
        mode=mode,
        db_path=db,
        imap_host=_env("MAIL_IMAP_HOST", "imap.exmail.qq.com") or "imap.exmail.qq.com",
        imap_port=_env_int("MAIL_IMAP_PORT", 993) or 993,
        mail_address=_env("MAIL_ADDRESS"),
        mail_password=_env("MAIL_PASSWORD"),
        mail_folder=_env("MAIL_FOLDER", "INBOX") or "INBOX",
        lookback_days=_env_int("MAIL_LOOKBACK_DAYS"),
        max_messages=_env_int("MAIL_MAX_MESSAGES"),
        api_host=_env("API_HOST", "127.0.0.1") or "127.0.0.1",
        api_port=_env_int("API_PORT", 8000) or 8000,
        demo_reference_at=reference,
        assistant_enabled=(_env("CAMPUS_RADAR_ASSISTANT", "off") or "off").lower()
        in ("on", "true", "1", "yes"),
        dispatch_seconds=max(0, _env_int("CAMPUS_RADAR_DISPATCH_SECONDS", 0) or 0),
        smtp_host=_env("SMTP_HOST"),
        smtp_port=_env_int("SMTP_PORT", 465) or 465,
        smtp_user=_env("SMTP_USER"),
        smtp_password=_env("SMTP_PASSWORD"),
        smtp_from=_env("SMTP_FROM"),
        smtp_to=_env("SMTP_TO"),
        vapid_public_key=_env("CAMPUS_RADAR_VAPID_PUBLIC_KEY"),
        vapid_private_key=_env("CAMPUS_RADAR_VAPID_PRIVATE_KEY"),
        vapid_subject=_env("CAMPUS_RADAR_VAPID_SUBJECT"),
        push_ttl_seconds=push_ttl_seconds,
        website_urls=tuple(website_urls),
        sync_seconds=max(0, _env_int("CAMPUS_RADAR_SYNC_SECONDS", 0) or 0),
    )
