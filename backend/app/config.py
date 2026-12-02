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

    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
except Exception:  # pragma: no cover - dotenv is optional
    pass


BACKEND_DIR = Path(__file__).resolve().parents[1]
DEFAULT_DB_PATH = BACKEND_DIR / "data" / "campus_radar.db"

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

    @property
    def fixture_mode(self) -> bool:
        return self.mode == MODE_FIXTURE

    def mail_ready(self) -> bool:
        return bool(self.mail_address and self.mail_password)

    def require_mail_settings(self) -> None:
        missing = [
            name
            for name, value in (
                ("MAIL_ADDRESS", self.mail_address),
                ("MAIL_PASSWORD", self.mail_password),
                ("MAIL_LOOKBACK_DAYS", self.lookback_days),
                ("MAIL_MAX_MESSAGES", self.max_messages),
            )
            if value in (None, "")
        ]
        if missing:
            raise ConfigError("missing mail settings: " + ", ".join(missing))


def load_settings(db_path: str | Path | None = None) -> Settings:
    mode = (_env("CAMPUS_RADAR_MODE", MODE_REAL) or MODE_REAL).lower()
    if mode not in (MODE_REAL, MODE_FIXTURE):
        raise ConfigError("CAMPUS_RADAR_MODE must be 'real' or 'fixture'")
    raw_db = db_path or _env("CAMPUS_RADAR_DB") or str(DEFAULT_DB_PATH)
    return Settings(
        mode=mode,
        db_path=Path(raw_db).expanduser(),
        imap_host=_env("MAIL_IMAP_HOST", "imap.exmail.qq.com") or "imap.exmail.qq.com",
        imap_port=_env_int("MAIL_IMAP_PORT", 993) or 993,
        mail_address=_env("MAIL_ADDRESS"),
        mail_password=_env("MAIL_PASSWORD"),
        mail_folder=_env("MAIL_FOLDER", "INBOX") or "INBOX",
        lookback_days=_env_int("MAIL_LOOKBACK_DAYS"),
        max_messages=_env_int("MAIL_MAX_MESSAGES"),
        api_host=_env("API_HOST", "127.0.0.1") or "127.0.0.1",
        api_port=_env_int("API_PORT", 8000) or 8000,
    )
