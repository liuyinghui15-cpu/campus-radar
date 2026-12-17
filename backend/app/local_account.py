"""Single-owner local login and write-only service credentials."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from pathlib import Path
from dataclasses import replace
from urllib.parse import urlsplit

from dotenv import dotenv_values
from fastapi import APIRouter, HTTPException, Request, Response

from .config import load_settings

router = APIRouter(prefix="/api/account")
_lock = threading.RLock()
COOKIE = "baymuse_session"
SECRET_KEYS = {"MAIL_PASSWORD", "SMTP_PASSWORD", "CAMPUS_RADAR_LLM_API_KEY"}
CONFIG_KEYS = {
    "MAIL_ADDRESS", "MAIL_PASSWORD", "MAIL_IMAP_HOST", "MAIL_IMAP_PORT", "MAIL_FOLDER",
    "MAIL_LOOKBACK_DAYS", "MAIL_MAX_MESSAGES", "SMTP_HOST", "SMTP_PORT", "SMTP_USER",
    "SMTP_PASSWORD", "SMTP_FROM", "SMTP_TO", "CAMPUS_RADAR_LLM_BASE_URL",
    "CAMPUS_RADAR_LLM_MODEL", "CAMPUS_RADAR_LLM_API_KEY", "CAMPUS_RADAR_WEBSITE_URLS", "CAMPUS_RADAR_ASSISTANT",
}


def _error(code: int, message: str):
    return HTTPException(code, detail={"error": {"code": "LOCAL_ACCOUNT_ERROR", "message": message}})


def profile_path(settings) -> Path:
    return settings.db_path.parent / (".baymuse-owner-" + settings.mode + ".json")


def read_profile(settings) -> dict | None:
    path = profile_path(settings)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def _atomic_write(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + "." + secrets.token_hex(8) + ".tmp")
    try:
        with temporary.open("x", encoding="utf-8") as output:
            os.chmod(temporary, 0o600)
            output.write(value)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def session_valid(request: Request) -> bool:
    token = request.cookies.get(COOKIE, "")
    digest = hashlib.sha256(token.encode()).hexdigest()
    return request.app.state.local_sessions.get(digest, 0) > time.time()


def require_owner(request: Request) -> dict:
    profile = read_profile(request.app.state.settings)
    if profile is None or not session_valid(request):
        raise _error(401, "请先登录本机个人空间")
    return profile


def check_local_request(request: Request) -> None:
    origin = request.headers.get("origin")
    if origin:
        parsed = urlsplit(origin)
        allowed = {request.url.netloc, "127.0.0.1:5173", "localhost:5173", "127.0.0.1:5176", "localhost:5176"}
        if parsed.scheme not in {"http", "https"} or parsed.netloc not in allowed:
            raise _error(403, "请从本机应用页面执行此操作")
    if request.headers.get("sec-fetch-site") == "cross-site":
        raise _error(403, "请从本机应用页面执行此操作")
    if request.client and request.client.host not in {"127.0.0.1", "::1", "localhost", "testclient"}:
        raise _error(403, "本机账户设置只允许本机访问")


def _set_session(request: Request, response: Response) -> None:
    token = secrets.token_urlsafe(40)
    now = time.time()
    request.app.state.local_sessions = {key: expires for key, expires in request.app.state.local_sessions.items() if expires > now}
    request.app.state.local_sessions[hashlib.sha256(token.encode()).hexdigest()] = now + 12 * 3600
    response.set_cookie(COOKIE, token, max_age=12 * 3600, httponly=True, samesite="strict", secure=request.url.scheme == "https")


@router.get("/status")
def status(request: Request):
    profile = read_profile(request.app.state.settings)
    authenticated = bool(profile and session_valid(request))
    return {"enabled": request.app.state.settings.mode == "real", "registered": bool(profile),
            "authenticated": authenticated, "display_name": profile["display_name"] if authenticated else None}


@router.post("/register")
def register(request: Request, response: Response, payload: dict):
    check_local_request(request)
    if request.app.state.settings.fixture_mode:
        raise _error(409, "请在真实个人部署中创建账户")
    if set(payload) != {"display_name", "password"}:
        raise _error(422, "请填写显示名称和密码")
    name, password = payload["display_name"], payload["password"]
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 50 or not isinstance(password, str) or not 8 <= len(password) <= 200:
        raise _error(422, "名称需为 1–50 字，密码需为 8–200 字符")
    with _lock:
        if read_profile(request.app.state.settings):
            raise _error(409, "本机空间已有账户，请登录")
        salt = secrets.token_bytes(24)
        digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 310_000).hex()
        profile = {"display_name": name.strip(), "salt": salt.hex(), "password_hash": digest}
        _atomic_write(profile_path(request.app.state.settings), json.dumps(profile, ensure_ascii=False))
    _set_session(request, response)
    return {"authenticated": True, "display_name": name.strip()}


@router.post("/login")
def login(request: Request, response: Response, payload: dict):
    check_local_request(request)
    profile = read_profile(request.app.state.settings)
    password = payload.get("password")
    if not isinstance(password, str) or not 1 <= len(password) <= 200 or profile is None:
        raise _error(401, "密码错误或空间尚未创建")
    now = time.time()
    attempts, expiry = request.app.state.local_login_attempts
    if expiry <= now:
        attempts = 0
    if attempts >= 8:
        raise _error(429, "尝试次数过多，请 5 分钟后重试")
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(profile["salt"]), 310_000).hex()
    if not hmac.compare_digest(profile["password_hash"], digest):
        request.app.state.local_login_attempts = (attempts + 1, now + 300)
        raise _error(401, "密码错误，请重试")
    request.app.state.local_login_attempts = (0, 0)
    _set_session(request, response)
    return {"authenticated": True, "display_name": profile["display_name"]}


@router.post("/logout")
def logout(request: Request, response: Response):
    check_local_request(request)
    digest = hashlib.sha256(request.cookies.get(COOKIE, "").encode()).hexdigest()
    request.app.state.local_sessions.pop(digest, None)
    response.delete_cookie(COOKIE)
    return {"authenticated": False}


@router.get("/config")
def config(request: Request):
    require_owner(request)
    values = {key: os.getenv(key, "") for key in CONFIG_KEYS - SECRET_KEYS}
    return {"values": values, "secrets_configured": {key: bool(os.getenv(key)) for key in SECRET_KEYS}}


@router.put("/config")
def save_config(request: Request, payload: dict):
    check_local_request(request)
    require_owner(request)
    if set(payload) - CONFIG_KEYS:
        raise _error(422, "包含未知配置项")
    values = {}
    for key, value in payload.items():
        if not isinstance(value, str) or len(value) > 4000 or any(character in value for character in "\r\n\0"):
            raise _error(422, "配置格式无效")
        if key in SECRET_KEYS and not value:
            continue
        value = value.strip()
        if key == "CAMPUS_RADAR_ASSISTANT" and value not in {"on", "off"}:
            raise _error(422, "助理开关需要选择开启或关闭")
        if key.endswith("_PORT") or key in {"MAIL_LOOKBACK_DAYS", "MAIL_MAX_MESSAGES"}:
            upper = {"MAIL_LOOKBACK_DAYS": 3650, "MAIL_MAX_MESSAGES": 10000}.get(key, 65535)
            if not value.isdigit() or not 1 <= int(value) <= upper:
                raise _error(422, "端口、回看天数和封数需要有效正整数")
        if key == "CAMPUS_RADAR_LLM_BASE_URL" and value:
            parsed = urlsplit(value)
            if not parsed.hostname or parsed.username or parsed.password or parsed.scheme not in {"http", "https"} or (parsed.scheme != "https" and parsed.hostname not in {"localhost", "127.0.0.1", "::1"}):
                raise _error(422, "模型服务需使用 HTTPS")
        values[key] = value
    from .sources import canonical_url

    try:
        for url in values.get("CAMPUS_RADAR_WEBSITE_URLS", "").split(","):
            if url.strip():
                canonical_url(url.strip())
    except ValueError:
        raise _error(422, "请填写有效的公开网站地址") from None
    target = Path(os.getenv("CAMPUS_RADAR_LOCAL_ENV", str(Path(__file__).resolve().parents[1] / ".env")))
    with _lock:
        existing = dict(dotenv_values(target, interpolate=False)) if target.exists() else {}
        existing.update(values)
        content = "\n".join(key + "=" + json.dumps(value or "", ensure_ascii=False) for key, value in sorted(existing.items())) + "\n"
        old_environment = {key: os.environ.get(key) for key in values}
        os.environ.update(values)
        try:
            previous = request.app.state.settings
            settings = replace(load_settings(previous.db_path), mode=previous.mode, demo_reference_at=previous.demo_reference_at,
                               assistant_enabled=values.get("CAMPUS_RADAR_ASSISTANT", "on" if previous.assistant_enabled else "off") == "on", dispatch_seconds=previous.dispatch_seconds,
                               sync_seconds=previous.sync_seconds, api_host=previous.api_host, api_port=previous.api_port)
            _atomic_write(target, content)
        except Exception:
            for key, old in old_environment.items():
                if old is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = old
            raise _error(422, "配置未保存，请核对格式及本机文件写入权限") from None
        request.app.state.settings = settings
    return {"saved": True, "restart_required": False}


@router.post("/test")
def test_service(request: Request, payload: dict):
    check_local_request(request)
    require_owner(request)
    service = payload.get("service")
    try:
        if service == "mail":
            from .mail.reader import ImapReader

            with ImapReader(request.app.state.settings) as reader:
                reader._select()
        elif service == "model":
            from .extraction.client import create_configured_client

            answer = create_configured_client()('Return JSON only: {"ok":true}. This is a synthetic connection check.')
            if not isinstance(json.loads(answer), dict):
                raise ValueError("invalid_response")
        else:
            raise _error(422, "请选择邮箱或模型连接")
    except HTTPException:
        raise
    except Exception:
        return {"ok": False, "message": "连接未通过，请核对凭据、服务地址、IMAP 开关或网络"}
    return {"ok": True, "message": "连接验证通过"}
