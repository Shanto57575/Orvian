"""Behaviour that serverless hosting (Vercel) relies on."""

import asyncio

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from starlette.requests import Request

from app.auth import limiter as limiter_module
from app.request_work import FinishRequestWork, track


async def test_tracked_work_finishes_after_the_response_and_before_the_request_ends() -> None:
    events: list[str] = []
    app = FastAPI()

    async def send_email() -> None:
        await asyncio.sleep(0.05)
        events.append("email sent")

    @app.post("/register")
    async def register() -> dict[str, str]:
        track(asyncio.create_task(send_email()))
        events.append("responded")
        return {"ok": "yes"}

    app.add_middleware(FinishRequestWork)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        res = await client.post("/register")

    assert res.json() == {"ok": "yes"}
    # The response came first (no timing signal), yet the email finished within the request.
    assert events == ["responded", "email sent"]


async def test_failing_tracked_work_does_not_break_the_request() -> None:
    app = FastAPI()

    async def broken() -> None:
        raise RuntimeError("smtp down")

    @app.get("/x")
    async def handler() -> dict[str, bool]:
        track(asyncio.create_task(broken()))
        return {"ok": True}

    app.add_middleware(FinishRequestWork)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        assert (await client.get("/x")).status_code == 200


async def test_track_outside_a_request_is_a_no_op() -> None:
    task = asyncio.create_task(asyncio.sleep(0))
    assert track(task) is task
    await task


def _request(headers: dict[str, str], peer: str = "10.0.0.1") -> Request:
    scope = {
        "type": "http",
        "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
        "client": (peer, 1234),
    }
    return Request(scope)


def test_rate_limit_key_uses_the_peer_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(limiter_module.settings, "CLIENT_IP_HEADER", None)
    req = _request({"x-real-ip": "203.0.113.9"})
    assert limiter_module.client_ip(req) == "10.0.0.1"  # untrusted header ignored


def test_rate_limit_key_uses_the_configured_platform_header(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(limiter_module.settings, "CLIENT_IP_HEADER", "x-forwarded-for")
    assert limiter_module.client_ip(_request({"x-forwarded-for": "203.0.113.9, 10.1.1.1"})) == (
        "203.0.113.9"
    )
    assert limiter_module.client_ip(_request({})) == "10.0.0.1"  # header missing: peer
