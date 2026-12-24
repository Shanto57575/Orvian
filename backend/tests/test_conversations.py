"""Saved chat history: what is stored, who can see it, and what happens when saving fails."""

import json
import uuid
from collections.abc import Generator, Sequence
from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.llm import ChatMessage, LLMError, LLMResponse, TextSink, ToolCallRequest
from app.ai.tools import ToolSpec
from app.api.v1.chat import get_as_of_date, get_llm_client
from app.auth.security import csrf_token_for_session, generate_session_token
from app.config import get_settings
from app.conversations import service as service_module
from app.conversations.service import ConversationService
from app.db.models import Conversation, ConversationMessage, User, UserSession
from app.main import app
from tests.factories import AS_OF, build_business_fixture, create_user_with_session

settings = get_settings()
CHAT = "/api/v1/chat"
CONVERSATIONS = "/api/v1/conversations"


class OverdueLLM:
    """Looks up overdue invoices, then answers from the result."""

    model = "test-model"

    async def complete(
        self,
        messages: Sequence[ChatMessage],
        tools: Sequence[ToolSpec],
        on_text: TextSink | None = None,
    ) -> LLMResponse:
        if messages[-1]["role"] != "tool":
            call = ToolCallRequest(id="1", name="get_overdue_invoices", arguments="{}")
            return LLMResponse(content=None, tool_calls=[call])
        return LLMResponse(content="Invoice INV-A5 is overdue.")


class FailingLLM(OverdueLLM):
    async def complete(
        self,
        messages: Sequence[ChatMessage],
        tools: Sequence[ToolSpec],
        on_text: TextSink | None = None,
    ) -> LLMResponse:
        raise LLMError("unavailable")


@pytest.fixture(autouse=True)
def overrides() -> Generator[None, None, None]:
    app.dependency_overrides[get_as_of_date] = lambda: AS_OF
    app.dependency_overrides[get_llm_client] = OverdueLLM
    yield
    app.dependency_overrides.pop(get_as_of_date, None)
    app.dependency_overrides.pop(get_llm_client, None)


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def _ask(
    client: AsyncClient, token: str, message: str, conversation_id: str | None = None
) -> str:
    body = {"message": message} | ({"conversation_id": conversation_id} if conversation_id else {})
    res = await client.post(CHAT, json=body, headers=_auth(token))
    assert res.status_code == 200, res.text
    saved = res.json()["conversation_id"]
    assert isinstance(saved, str)
    return saved


async def test_exchanges_are_saved_and_reopened_with_their_sources(
    async_client: AsyncClient, db_session: AsyncSession
) -> None:
    fix = await build_business_fixture(db_session)
    first = await _ask(async_client, fix.token_a, "Which invoices  are\noverdue?")
    assert await _ask(async_client, fix.token_a, "And now?", first) == first

    listed = (await async_client.get(CONVERSATIONS, headers=_auth(fix.token_a))).json()
    assert [(c["id"], c["title"]) for c in listed] == [(first, "Which invoices are overdue?")]

    res = await async_client.get(f"{CONVERSATIONS}/{first}", headers=_auth(fix.token_a))
    messages = res.json()["messages"]
    assert [m["role"] for m in messages] == ["user", "assistant", "user", "assistant"]
    assert messages[0]["content"] == "Which invoices  are\noverdue?"
    assert messages[0]["response"] is None
    answer = messages[1]["response"]
    assert answer["answer"] == messages[1]["content"]
    assert answer["tool_calls"][0]["name"] == "get_overdue_invoices"
    assert answer["as_of"] == AS_OF.isoformat()


async def test_streamed_answers_are_saved_too(
    async_client: AsyncClient, db_session: AsyncSession
) -> None:
    fix = await build_business_fixture(db_session)
    res = await async_client.post(
        f"{CHAT}/stream", json={"message": "Overdue?"}, headers=_auth(fix.token_a)
    )
    data = [line[6:] for line in res.text.splitlines() if line.startswith("data: ")]
    final = next(e for e in map(json.loads, data) if "response" in e)
    listed = (await async_client.get(CONVERSATIONS, headers=_auth(fix.token_a))).json()
    assert [c["id"] for c in listed] == [final["response"]["conversation_id"]]


async def test_nobody_else_can_list_open_continue_or_delete_a_conversation(
    async_client: AsyncClient, db_session: AsyncSession
) -> None:
    fix = await build_business_fixture(db_session)
    _, colleague = await create_user_with_session(db_session, "c@example.com", fix.account_a)
    mine = await _ask(async_client, fix.token_a, "Overdue?")

    for token in (fix.token_b, colleague):
        assert (await async_client.get(CONVERSATIONS, headers=_auth(token))).json() == []
        url = f"{CONVERSATIONS}/{mine}"
        assert (await async_client.get(url, headers=_auth(token))).status_code == 404
        assert (await async_client.delete(url, headers=_auth(token))).status_code == 404
        # Continuing someone else's chat starts a new one instead.
        assert await _ask(async_client, token, "Overdue?", mine) != mine

    detail = await async_client.get(f"{CONVERSATIONS}/{mine}", headers=_auth(fix.token_a))
    assert len(detail.json()["messages"]) == 2


async def test_visitors_sharing_the_demo_user_see_only_their_own_chats(
    async_client: AsyncClient, db_session: AsyncSession
) -> None:
    fix = await build_business_fixture(db_session)
    demo, visitor_1 = await create_user_with_session(
        db_session, settings.DEMO_USER_EMAIL, fix.account_a
    )
    demo.role = "demo"
    raw_2, session_2 = _session_for(demo)
    db_session.add(session_2)
    await db_session.commit()

    first = await _ask(async_client, visitor_1, "Overdue?")
    assert (await async_client.get(CONVERSATIONS, headers=_auth(raw_2))).json() == []
    res = await async_client.get(f"{CONVERSATIONS}/{first}", headers=_auth(raw_2))
    assert res.status_code == 404

    # Once visitor 1's session has expired, the next new demo chat clears their history.
    await db_session.execute(
        update(UserSession)
        .where(UserSession.user_id == demo.id, UserSession.id != session_2.id)
        .values(expires_at=datetime.now(UTC) - timedelta(minutes=1))
    )
    await db_session.commit()
    second = await _ask(async_client, raw_2, "Overdue?")
    ids = (await db_session.execute(select(Conversation.id))).scalars().all()
    assert [str(i) for i in ids] == [second]


def _session_for(user: User) -> tuple[str, UserSession]:

    raw, token_hash = generate_session_token()
    expires = datetime.now(UTC) + timedelta(hours=1)
    return raw, UserSession(
        id=uuid.uuid4(), user_id=user.id, token_hash=token_hash, expires_at=expires
    )


async def test_delete_removes_the_messages_and_needs_csrf_for_cookie_sessions(
    async_client: AsyncClient, db_session: AsyncSession
) -> None:
    fix = await build_business_fixture(db_session)
    saved = await _ask(async_client, fix.token_a, "Overdue?")
    url = f"{CONVERSATIONS}/{saved}"

    async_client.cookies.set(settings.SESSION_COOKIE_NAME, fix.token_a)
    assert (await async_client.delete(url)).status_code == 403
    csrf = csrf_token_for_session(fix.token_a)
    async_client.cookies.set(settings.CSRF_COOKIE_NAME, csrf)
    res = await async_client.delete(url, headers={"X-CSRF-Token": csrf})
    assert res.status_code == 204
    left = await db_session.execute(select(func.count()).select_from(ConversationMessage))
    assert left.scalar_one() == 0


async def test_history_requires_a_verified_sign_in(
    async_client: AsyncClient, db_session: AsyncSession
) -> None:
    fix = await build_business_fixture(db_session)
    _, unverified = await create_user_with_session(
        db_session, "u@example.com", fix.account_a, verified=False
    )
    assert (await async_client.get(CONVERSATIONS)).status_code == 401
    assert (await async_client.get(CONVERSATIONS, headers=_auth(unverified))).status_code == 403


async def test_oldest_conversation_makes_room_for_a_new_one(
    async_client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(service_module, "MAX_CONVERSATIONS_PER_OWNER", 2)
    fix = await build_business_fixture(db_session)
    ids = [await _ask(async_client, fix.token_a, f"Overdue {n}?") for n in range(3)]
    listed = (await async_client.get(CONVERSATIONS, headers=_auth(fix.token_a))).json()
    assert [c["id"] for c in listed] == [ids[2], ids[1]]


async def test_a_failed_save_still_returns_the_answer(
    async_client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def broken(*_: object) -> uuid.UUID:
        raise OperationalError("INSERT", {}, Exception("no such table"))

    monkeypatch.setattr(ConversationService, "_record_turn", broken)
    fix = await build_business_fixture(db_session)
    res = await async_client.post(CHAT, json={"message": "Due?"}, headers=_auth(fix.token_a))
    assert res.status_code == 200
    assert "INV-A5" in res.json()["answer"]
    assert res.json()["conversation_id"] is None


async def test_failed_answers_and_users_without_a_company_save_nothing(
    async_client: AsyncClient, db_session: AsyncSession
) -> None:
    fix = await build_business_fixture(db_session)
    _, homeless = await create_user_with_session(db_session, "n@example.com", None)
    res = await async_client.post(CHAT, json={"message": "Due?"}, headers=_auth(homeless))
    assert res.json()["conversation_id"] is None

    app.dependency_overrides[get_llm_client] = FailingLLM
    res = await async_client.post(CHAT, json={"message": "Due?"}, headers=_auth(fix.token_a))
    assert res.status_code >= 500
    count = await db_session.execute(select(func.count()).select_from(Conversation))
    assert count.scalar_one() == 0


async def test_answers_saved_in_an_older_format_keep_their_text(
    async_client: AsyncClient, db_session: AsyncSession
) -> None:
    fix = await build_business_fixture(db_session)
    saved = await _ask(async_client, fix.token_a, "Overdue?")
    await db_session.execute(
        update(ConversationMessage)
        .where(ConversationMessage.role == "assistant")
        .values(response={"old": True})
    )
    await db_session.commit()
    res = await async_client.get(f"{CONVERSATIONS}/{saved}", headers=_auth(fix.token_a))
    assert res.status_code == 200
    assert res.json()["messages"][1]["response"] is None
    assert "INV-A5" in res.json()["messages"][1]["content"]
