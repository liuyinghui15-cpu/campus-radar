"""Synchronous OpenAI-compatible client adapter using only the stdlib."""
from __future__ import annotations

import json
import os
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from .errors import ExtractionTimeoutError, ExtractionUnavailableError

ModelClient = Callable[[str], str | dict[str, Any]]


def create_configured_client(*, timeout_seconds: float = 30, max_response_bytes: int | None = None) -> ModelClient:
    base_url = os.getenv("CAMPUS_RADAR_LLM_BASE_URL", "").strip().rstrip("/")
    model = os.getenv("CAMPUS_RADAR_LLM_MODEL", "").strip()
    api_key = os.getenv("CAMPUS_RADAR_LLM_API_KEY", "").strip()
    if not (base_url and model and api_key):
        raise ExtractionUnavailableError(
            "LLM is not configured; set CAMPUS_RADAR_LLM_BASE_URL, "
            "CAMPUS_RADAR_LLM_MODEL and CAMPUS_RADAR_LLM_API_KEY or inject a client"
        )
    parsed = urlsplit(base_url)
    if parsed.scheme != "https" and parsed.hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise ExtractionUnavailableError("LLM base URL must use HTTPS (HTTP is allowed only for loopback)")
    endpoint = base_url if base_url.endswith("/chat/completions") else base_url + "/chat/completions"

    def call(prompt: str) -> str:
        payload = json.dumps({
            "model": model,
            "temperature": 0,
            "messages": [{"role": "user", "content": prompt}],
            "response_format": {"type": "json_object"},
        }).encode("utf-8")
        request = Request(endpoint, data=payload, headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }, method="POST")
        try:
            with urlopen(request, timeout=timeout_seconds) as response:
                raw = response.read() if max_response_bytes is None else response.read(max_response_bytes + 1)
                if max_response_bytes is not None and len(raw) > max_response_bytes:
                    raise ValueError("model response exceeds size limit")
                envelope = json.loads(raw.decode("utf-8"))
            content = envelope["choices"][0]["message"]["content"]
            if not isinstance(content, str):
                raise ValueError("model content is not text")
            return content
        except (HTTPError, URLError, TimeoutError, OSError, ValueError, KeyError, IndexError, TypeError) as exc:
            # Never echo the request, response, or configured credentials.
            if isinstance(exc, TimeoutError) or isinstance(getattr(exc, "reason", None), TimeoutError):
                raise ExtractionTimeoutError("configured LLM request timed out") from None
            raise ExtractionUnavailableError(
                f"configured LLM request failed ({type(exc).__name__})"
            ) from None

    return call
