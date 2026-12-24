"""Logging, security headers, docs exposure, health and rate limits as production needs them."""

import io
import json
import logging
import sys

import pytest
from httpx import AsyncClient
from limits.errors import StorageError
from sqlalchemy.exc import OperationalError

from app.auth.limiter import RateLimiter
from app.config import Settings
from app.db.session import get_db_session
from app.logging_config import JsonFormatter, TextFormatter, configure_logging
from app.main import app, docs_urls


def _record(**extra: object) -> logging.LogRecord:
    return logging.getLogger("app.test").makeRecord(
        "app.test", logging.INFO, __file__, 1, "chat.completed", (), None, extra=extra
    )


def test_json_logs_keep_the_usage_and_cost_fields() -> None:
    line = JsonFormatter().format(_record(correlation_id="abc", estimated_cost_usd=0.012))
    entry = json.loads(line)
    assert entry["message"] == "chat.completed"
    assert entry["level"] == "INFO"
    assert entry["correlation_id"] == "abc"
    assert entry["estimated_cost_usd"] == 0.012


def test_text_logs_append_the_fields() -> None:
    assert TextFormatter().format(_record(status="ok")).endswith("chat.completed status=ok")


def test_app_info_records_are_written_and_library_ones_are_not(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, app_logger = logging.getLogger(), logging.getLogger("app")
    saved = (root.handlers[:], root.level, app_logger.level)
    stream = io.StringIO()
    monkeypatch.setattr(sys, "stderr", stream)
    try:
        configure_logging("INFO", json_output=True)
        logging.getLogger("app.api.v1.chat").info("chat.completed", extra={"input_tokens": 7})
        logging.getLogger("httpx").info("GET https://example.test/?key=secret")
    finally:
        root.handlers[:], root.level = saved[0], saved[1]
        app_logger.setLevel(saved[2])
    lines = [json.loads(line) for line in stream.getvalue().splitlines()]
    assert [(e["message"], e["input_tokens"]) for e in lines] == [("chat.completed", 7)]


def test_log_level_is_validated() -> None:
    assert Settings(LOG_LEVEL="debug").LOG_LEVEL == "DEBUG"  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="LOG_LEVEL"):
        Settings(LOG_LEVEL="chatty")  # type: ignore[arg-type]


@pytest.mark.parametrize("path", ["/", "/api/v1/health", "/api/v1/auth/me", "/missing"])
async def test_every_response_has_security_headers(async_client: AsyncClient, path: str) -> None:
    headers = (await async_client.get(path)).headers
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["x-frame-options"] == "DENY"
    assert headers["cache-control"] == "no-store"
    assert "default-src 'none'" in headers["content-security-policy"]


def test_docs_are_published_only_outside_production() -> None:
    assert set(docs_urls(production=True).values()) == {None}
    assert docs_urls(production=False)["openapi_url"] == "/openapi.json"


async def test_health_reports_an_unreachable_database(async_client: AsyncClient) -> None:
    class DownSession:
        async def execute(self, *_: object) -> None:
            raise OperationalError("SELECT 1", {}, Exception("host db.internal refused"))

    original = app.dependency_overrides[get_db_session]
    app.dependency_overrides[get_db_session] = DownSession
    try:
        response = await async_client.get("/api/v1/health")
        live = await async_client.get("/api/v1/health/live")
    finally:
        app.dependency_overrides[get_db_session] = original
    assert response.status_code == 503
    assert response.json()["status"] == "unhealthy"
    assert response.json()["database"] == "unavailable"
    assert "db.internal" not in response.text
    assert live.status_code == 200  # the process itself is fine


@pytest.mark.parametrize(
    ("path", "body", "allowed"),
    [
        ("reset-password", {"token": "x" * 40, "new_password": "NewPassword123!"}, 5),
        ("verify-email", {"token": "x" * 40}, 10),
    ],
)
async def test_token_endpoints_are_rate_limited(
    async_client: AsyncClient, path: str, body: dict[str, str], allowed: int
) -> None:
    app.state.limiter.enabled = True
    try:
        codes = []
        for _ in range(allowed + 1):
            response = await async_client.post(f"/api/v1/auth/{path}", json=body)
            codes.append(response.status_code)
    finally:
        app.state.limiter.enabled = False
    assert 429 not in codes[:allowed]
    assert codes[-1] == 429
    assert int(response.headers["retry-after"]) >= 1
    assert "try again" in response.json()["detail"]


async def test_limits_fall_back_to_memory_when_redis_is_down(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from limits import parse

    limiter = RateLimiter("redis://127.0.0.1:1/0")
    assert limiter._shared is not None
    attempts = 0

    async def refuse(*_: object, **__: object) -> bool:
        nonlocal attempts
        attempts += 1
        raise StorageError(ConnectionError("refused"))

    monkeypatch.setattr(limiter._shared, "hit", refuse)
    results = [await limiter._hit(parse("2/minute"), "/login", "1.2.3.4") for _ in range(3)]
    assert results[:2] == [None, None]
    assert results[2] is not None  # still limited, from memory
    assert attempts == 1  # Redis is not retried on every request
    assert await limiter._hit(parse("2/minute"), "/login", "5.6.7.8") is None  # per client
