"""One-click shared demo login: off by default, read-only demo data, no cross-visitor effects."""

from collections.abc import Generator, Sequence

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.llm import ChatMessage, LLMResponse
from app.ai.tools import ToolSpec
from app.api.v1.auth import settings as auth_settings
from app.api.v1.chat import get_llm_client
from app.db.models import Account, User
from app.main import app
from scripts.seed_business_data import SeedError, ensure_demo_user, seed_demo_data

DEMO_EMAIL = auth_settings.DEMO_USER_EMAIL
# Our frontend sends this on every request; demo-login requires it (no cross-site forms).
JS = {"X-Requested-With": "XMLHttpRequest"}


@pytest.fixture
def demo_enabled(monkeypatch: pytest.MonkeyPatch) -> Generator[None, None, None]:
    monkeypatch.setattr(auth_settings, "DEMO_LOGIN_ENABLED", True)
    yield


def _csrf(client: AsyncClient) -> dict[str, str]:
    token = client.cookies.get(auth_settings.CSRF_COOKIE_NAME)
    assert token
    return {"X-CSRF-Token": token}


async def _seed_demo(db: AsyncSession) -> None:
    await seed_demo_data(db, demo_user_email=DEMO_EMAIL)
    await db.commit()


async def test_demo_login_is_off_by_default(async_client: AsyncClient) -> None:
    res = await async_client.post("/api/v1/auth/demo-login", headers=JS)
    assert res.status_code == 404


@pytest.mark.usefixtures("demo_enabled")
async def test_demo_login_unavailable_until_seeded(async_client: AsyncClient) -> None:
    res = await async_client.post("/api/v1/auth/demo-login", headers=JS)
    assert res.status_code == 503


@pytest.mark.usefixtures("demo_enabled")
async def test_demo_login_creates_short_session_for_demo_user(
    async_client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed_demo(db_session)
    res = await async_client.post("/api/v1/auth/demo-login", headers=JS)
    assert res.status_code == 200
    body = res.json()
    assert body["user"]["role"] == "demo"
    assert body["user"]["email"] == DEMO_EMAIL
    set_cookie = res.headers.get_list("set-cookie")
    assert any(f"Max-Age={auth_settings.DEMO_SESSION_HOURS * 3600}" in c for c in set_cookie)

    me = await async_client.get("/api/v1/auth/me")
    assert me.status_code == 200
    assert me.json()["is_verified"] is True


@pytest.mark.usefixtures("demo_enabled")
async def test_demo_user_can_ask_questions_about_seeded_data(
    async_client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed_demo(db_session)
    await async_client.post("/api/v1/auth/demo-login", headers=JS)

    class OneShot:
        @property
        def model(self) -> str:
            return "gemini-2.5-flash"

        async def complete(
            self, messages: Sequence[ChatMessage], tools: Sequence[ToolSpec]
        ) -> LLMResponse:
            return LLMResponse(
                content="The policy documents do not cover that topic.",
                input_tokens=1000,
                output_tokens=100,
                provider="gemini",
                model="gemini-2.5-flash",
            )

    app.dependency_overrides[get_llm_client] = lambda: OneShot()
    try:
        res = await async_client.post(
            "/api/v1/chat",
            json={"message": "What is our refund policy for pets?"},
            headers=_csrf(async_client),
        )
    finally:
        app.dependency_overrides.pop(get_llm_client, None)
    assert res.status_code == 200
    usage = res.json()["usage"]
    assert usage["provider"] == "gemini"
    assert usage["model"] == "gemini-2.5-flash"
    assert usage["latency_ms"] >= 0
    assert usage["estimated_cost_usd"] == pytest.approx((1000 * 0.30 + 100 * 2.50) / 1e6)


@pytest.mark.usefixtures("demo_enabled")
async def test_demo_user_cannot_sign_out_other_visitors(
    async_client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed_demo(db_session)
    await async_client.post("/api/v1/auth/demo-login", headers=JS)
    res = await async_client.post("/api/v1/auth/logout-all", headers=_csrf(async_client))
    assert res.status_code == 403


@pytest.mark.usefixtures("demo_enabled")
async def test_demo_sessions_list_hides_other_visitors(
    async_client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed_demo(db_session)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as other:
        assert (await other.post("/api/v1/auth/demo-login", headers=JS)).status_code == 200
    await async_client.post("/api/v1/auth/demo-login", headers=JS)

    res = await async_client.get("/api/v1/auth/sessions")
    assert res.status_code == 200
    sessions = res.json()
    assert len(sessions) == 1
    assert sessions[0]["is_current"] is True


@pytest.mark.usefixtures("demo_enabled")
async def test_demo_login_refuses_non_demo_account(
    async_client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed_demo(db_session)
    real = Account(name="Real Co", slug="real-co", is_demo=False, currency="USD")
    db_session.add(real)
    await db_session.flush()
    user = (await db_session.execute(User.__table__.select())).first()
    assert user is not None
    demo = await db_session.get(User, user.id)
    assert demo is not None
    demo.account_id = real.id
    await db_session.commit()

    res = await async_client.post("/api/v1/auth/demo-login", headers=JS)
    assert res.status_code == 503


async def test_seed_refuses_to_convert_real_user(db_session: AsyncSession) -> None:
    db_session.add(User(email=DEMO_EMAIL, role="user", is_verified=True))
    await db_session.flush()
    with pytest.raises(SeedError):
        await seed_demo_data(db_session, demo_user_email=DEMO_EMAIL)


async def test_demo_user_has_no_password(db_session: AsyncSession) -> None:
    await seed_demo_data(db_session)
    account = (await db_session.execute(Account.__table__.select())).first()
    assert account is not None
    acc = await db_session.get(Account, account.id)
    assert acc is not None
    user = await ensure_demo_user(db_session, acc, DEMO_EMAIL)
    assert user.hashed_password is None
    assert user.role == "demo"
    assert user.account_id == acc.id
