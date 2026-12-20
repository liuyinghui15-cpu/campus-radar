"""FastAPI application entry point.

Run from backend/:
    uvicorn app.main:app --host 127.0.0.1 --port 8000
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from .api import router
from .config import Settings, load_settings
from .db import connect, init_db


class UTF8JSONResponse(JSONResponse):
    """Always advertise UTF-8 so non-browser clients decode Chinese correctly."""

    media_type = "application/json; charset=utf-8"


_LOGGER = logging.getLogger("campus_radar")


def log_tick_failure(loop: str, exc: BaseException) -> None:
    """Record a failed background tick without leaking message contents."""
    _LOGGER.warning("%s tick failed: %s", loop, type(exc).__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        conn = connect(settings.db_path)
        try:
            init_db(conn, settings.mode)
            if not settings.fixture_mode:
                from .store import recover_interrupted_runs

                recover_interrupted_runs(conn)
            # An interrupted send cannot be proven delivered; retry it instead.
            from .reminders import recover_interrupted

            recover_interrupted(conn)
        finally:
            conn.close()
        print(
            f"[campus-radar] mode={settings.mode} db={Path(settings.db_path).name} "
            f"mail_configured={'yes' if settings.mail_ready() else 'no'}"
        )
        if settings.fixture_mode:
            print(
                "[campus-radar] fixture mode: real mailbox sync is disabled; "
                f"demo_reference_at={settings.demo_reference_at}"
            )
        dispatch_thread = None
        stop_dispatch = None
        if settings.dispatch_seconds > 0:
            import threading

            from .reminders import deliver_in_app, dispatch_due, make_email_handler

            handlers = {"in_app": deliver_in_app}
            if settings.email_ready():
                from .mail.sender import make_transport

                handlers["email"] = make_email_handler(make_transport(settings))

            from .web_push import has_active_subscription, make_web_push_handler, push_ready

            web_push_ready = push_ready(settings)
            advertised_channels = sorted(handlers) + (["web_push"] if web_push_ready else [])

            stop_dispatch = threading.Event()

            def loop() -> None:
                while not stop_dispatch.wait(settings.dispatch_seconds):
                    worker = connect(settings.db_path)
                    try:
                        init_db(worker)
                        current_settings = app.state.settings
                        tick_handlers = {"in_app": deliver_in_app}
                        if current_settings.email_ready():
                            from .mail.sender import make_transport
                            tick_handlers["email"] = make_email_handler(make_transport(current_settings))
                        # A web_push reminder is claimed only while at least one
                        # active browser subscription exists; otherwise it stays
                        # pending without consuming attempts.
                        if push_ready(current_settings) and has_active_subscription(worker):
                            tick_handlers["web_push"] = make_web_push_handler(current_settings)
                        dispatch_due(worker, handlers=tick_handlers)
                    except Exception as exc:
                        log_tick_failure("reminder dispatch", exc)
                    finally:
                        worker.close()

            dispatch_thread = threading.Thread(target=loop, name="reminder-dispatch", daemon=True)
            dispatch_thread.start()
            print(
                f"[campus-radar] reminder dispatch every {settings.dispatch_seconds}s "
                f"channels={','.join(advertised_channels)}"
            )

        sync_thread = None
        stop_sync = None
        if not settings.fixture_mode or settings.sync_seconds > 0:
            import threading

            from .periodic import sync_tick

            stop_sync = threading.Event()

            def loop() -> None:
                while not stop_sync.wait(5):
                    try:
                        sync_tick(app.state.settings, scheduled=True)
                    except Exception as exc:
                        log_tick_failure("periodic sync", exc)

            sync_thread = threading.Thread(target=loop, name="periodic-sync", daemon=True)
            sync_thread.start()
            print(
                f"[campus-radar] scheduler checks every 5s; email/website interval={settings.sync_seconds}s "
                f"(fixture_mode={settings.fixture_mode}, mail_ready={settings.mail_ready()})"
            )

        yield

        # The loops only run when explicitly enabled; tests and one-off runs keep them off.
        if stop_dispatch is not None:
            stop_dispatch.set()
        if dispatch_thread is not None:
            dispatch_thread.join(timeout=5)
        if stop_sync is not None:
            stop_sync.set()
        if sync_thread is not None:
            sync_thread.join(timeout=5)

    app = FastAPI(
        title="Campus Radar API",
        version="0.1.0",
        lifespan=lifespan,
        default_response_class=UTF8JSONResponse,
    )
    app.state.settings = settings
    app.state.local_sessions = {}
    app.state.local_login_attempts = (0, 0)

    from .local_account import router as account_router, read_profile, session_valid, check_local_request

    @app.middleware("http")
    async def local_account_guard(request: Request, call_next):
        if request.url.path.startswith("/api/") and request.url.path not in {
            "/api/healthz", "/api/account/status", "/api/account/login", "/api/account/register"
        } and read_profile(app.state.settings):
            if not session_valid(request):
                return UTF8JSONResponse(status_code=401, content={"error": {"code": "LOGIN_REQUIRED", "message": "请先登录本机个人空间"}})
            if request.method not in {"GET", "HEAD", "OPTIONS"}:
                try:
                    check_local_request(request)
                except StarletteHTTPException:
                    return UTF8JSONResponse(status_code=403, content={"error": {"code": "ORIGIN_REJECTED", "message": "请从本机页面执行操作"}})
        response = await call_next(request)
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    app.include_router(account_router)
    from .local_sources import router as local_sources_router

    app.include_router(local_sources_router)
    from .auto_sources import router as auto_sources_router

    app.include_router(auto_sources_router)
    from .agent_tools import router as agent_tools_router

    app.include_router(agent_tools_router)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://127.0.0.1:5173", "http://localhost:5173"],
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(router)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
        detail = exc.detail
        if isinstance(detail, dict) and "error" in detail:
            return UTF8JSONResponse(status_code=exc.status_code, content=detail)
        return UTF8JSONResponse(
            status_code=exc.status_code,
            content={"error": {"code": "HTTP_ERROR", "message": str(detail)}},
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error(_request: Request, exc: RequestValidationError) -> JSONResponse:
        return UTF8JSONResponse(
            status_code=400,
            content={"error": {"code": "INVALID_REQUEST", "message": "request parameters are invalid"}},
        )

    return app


app = create_app()
