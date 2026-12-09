"""CSRF and session-cookie hardening.

A cross-site page can send "simple" requests (form-encoded or text/plain bodies, no custom
headers) without a CORS preflight, and the browser attaches SameSite=Lax cookies only to
top-level navigations. These tests pin down which requests such a page can and cannot make.
"""

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.auth import settings as auth_settings
from app.auth.security import csrf_token_for_session, hash_password
from app.db.models import User
from scripts.seed_business_data import seed_demo_data
from tests.factories import create_user_with_session

SESSION = auth_settings.SESSION_COOKIE_NAME
CSRF = auth_settings.CSRF_COOKIE_NAME
JS_HEADERS = {"X-Requested-With": "XMLHttpRequest"}


@pytest.fixture
def demo_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(auth_settings, "DEMO_LOGIN_ENABLED", True)


# --- Login CSRF: cross-site pages must not be able to sign a visitor in -------------------


async def test_json_endpoints_reject_text_plain_bodies(async_client: AsyncClient) -> None:
    """A text/plain body needs no preflight, so JSON endpoints must refuse to parse it."""
    res = await async_client.post(
        "/api/v1/auth/login",
        content='{"email": "a@example.com", "password": "Password123!"}',
        headers={"Content-Type": "text/plain"},
    )
    assert res.status_code == 422


async def test_json_endpoints_reject_form_bodies(async_client: AsyncClient) -> None:
    res = await async_client.post(
        "/api/v1/auth/login",
        data={"email": "a@example.com", "password": "Password123!"},
    )
    assert res.status_code == 422


@pytest.mark.usefixtures("demo_enabled")
async def test_demo_login_rejects_cross_site_form_post(
    async_client: AsyncClient, db_session: AsyncSession
) -> None:
    """demo-login has no body, so a plain <form method=post> could otherwise reach it."""
    await seed_demo_data(db_session, demo_user_email=auth_settings.DEMO_USER_EMAIL)
    await db_session.commit()

    res = await async_client.post(
        "/api/v1/auth/demo-login",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert res.status_code == 403
    assert SESSION not in res.cookies

    ok = await async_client.post("/api/v1/auth/demo-login", headers=JS_HEADERS)
    assert ok.status_code == 200


# --- Double-submit token bound to the session ---------------------------------------------


async def test_csrf_token_is_bound_to_the_session(
    async_client: AsyncClient, db_session: AsyncSession
) -> None:
    _, token = await create_user_with_session(db_session, "bound@example.com", verified=True)
    await db_session.commit()
    async_client.cookies.set(SESSION, token)

    # A matching cookie/header pair that was not issued for this session is refused, so a
    # cookie planted by another origin cannot be paired with a forged header.
    async_client.cookies.set(CSRF, "attacker-chosen")
    forged = await async_client.post(
        "/api/v1/auth/logout", headers={"X-CSRF-Token": "attacker-chosen"}
    )
    assert forged.status_code == 403

    good = csrf_token_for_session(token)
    async_client.cookies.set(CSRF, good)
    res = await async_client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": good})
    assert res.status_code == 200


async def test_login_issues_session_bound_csrf_cookie(
    async_client: AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add(
        User(
            email="issue@example.com",
            hashed_password=hash_password("IssuePassword123!"),
            is_active=True,
            is_verified=True,
        )
    )
    await db_session.commit()
    res = await async_client.post(
        "/api/v1/auth/login",
        json={"email": "issue@example.com", "password": "IssuePassword123!"},
    )
    assert res.status_code == 200
    session_token = res.cookies[SESSION]
    assert res.cookies[CSRF] == csrf_token_for_session(session_token)
    assert res.json()["csrf_token"] == res.cookies[CSRF]


async def test_me_repairs_a_missing_or_stale_csrf_cookie(
    async_client: AsyncClient, db_session: AsyncSession
) -> None:
    """Sessions created before tokens were bound keep working: /me re-issues the cookie."""
    _, token = await create_user_with_session(db_session, "repair@example.com", verified=True)
    await db_session.commit()
    async_client.cookies.set(SESSION, token)
    async_client.cookies.set(CSRF, "stale-random-token")

    me = await async_client.get("/api/v1/auth/me")
    assert me.status_code == 200
    assert me.cookies.get(CSRF) == csrf_token_for_session(token)


# --- Logout always leaves the browser signed out ------------------------------------------


async def test_logout_with_expired_session_still_clears_cookies(
    async_client: AsyncClient,
) -> None:
    async_client.cookies.set(SESSION, "revoked-or-expired")
    async_client.cookies.set(CSRF, csrf_token_for_session("revoked-or-expired"))
    res = await async_client.post(
        "/api/v1/auth/logout",
        headers={"X-CSRF-Token": csrf_token_for_session("revoked-or-expired")},
    )
    assert res.status_code == 200
    cleared = " ".join(res.headers.get_list("set-cookie"))
    assert f"{SESSION}=" in cleared and "Max-Age=0" in cleared


async def test_logout_with_dead_session_still_requires_csrf(async_client: AsyncClient) -> None:
    """Clearing cookies is harmless, but a cross-site page still must not trigger it."""
    async_client.cookies.set(SESSION, "revoked-or-expired")
    res = await async_client.post("/api/v1/auth/logout")
    assert res.status_code == 403
