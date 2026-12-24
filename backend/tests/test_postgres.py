"""What only a real PostgreSQL can show: the migrations, and that it separates companies itself.

Skipped unless ``TEST_POSTGRES_URL`` names an empty, throwaway database with pgvector
available (CI starts one). Never point it at a database you want to keep.
"""

import asyncio
import os
import subprocess
import sys
import uuid
from collections.abc import AsyncGenerator, Sequence
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from app.ai.embeddings import DeterministicEmbeddingClient
from app.ai.llm import ChatMessage, LLMResponse, TextSink, ToolCallRequest
from app.ai.tools import ToolSpec
from app.api.v1.chat import get_as_of_date, get_embedding_client, get_llm_client
from app.db import session as db_module
from app.db.models import Account, Conversation, Customer, DocumentChunk, Invoice, Payment, User
from app.db.session import (
    get_db_session,
    get_read_only_db_session,
    restrict_to_reader,
    scope_to_account,
)
from app.documents.ingestion import ingest_policy_documents
from app.documents.service import DocumentRetrievalService
from app.main import app
from tests.factories import AS_OF, BusinessFixture, build_business_fixture, create_user_with_session
from tests.test_company import ALL, CUSTOMERS, URL, _auth, _company, _create, _import

POSTGRES_URL = os.environ.get("TEST_POSTGRES_URL", "")
BACKEND_DIR = Path(__file__).resolve().parent.parent

pytestmark = pytest.mark.skipif(not POSTGRES_URL, reason="TEST_POSTGRES_URL is not set")


class UnpaidLLM:
    """Looks up unpaid invoices, then answers."""

    model = "test-model"

    async def complete(
        self,
        messages: Sequence[ChatMessage],
        tools: Sequence[ToolSpec],
        on_text: TextSink | None = None,
    ) -> LLMResponse:
        if messages[-1]["role"] != "tool":
            call = ToolCallRequest(
                id="1", name="list_unpaid_invoices", arguments='{"overdue_only": false}'
            )
            return LLMResponse(content=None, tool_calls=[call])
        return LLMResponse(content="Invoice A-2 is unpaid.")


def _alembic(*args: str) -> str:
    assert urlsplit(POSTGRES_URL).hostname in {"localhost", "127.0.0.1"}, "local databases only"
    env = os.environ | {
        "ORVIAN_IGNORE_ENV_FILE": "1",
        "DATABASE_URL": POSTGRES_URL,
        "DIRECT_DATABASE_URL": POSTGRES_URL,
    }
    done = subprocess.run(  # noqa: S603
        [sys.executable, "-m", "alembic", *args],
        cwd=BACKEND_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert done.returncode == 0, done.stderr
    return done.stdout


@pytest.fixture(scope="module")
def migrated() -> None:
    _alembic("upgrade", "head")


@pytest.fixture
async def engine(migrated: None) -> AsyncGenerator[AsyncEngine, None]:
    # No named prepared statements: connections may share one server session behind a pooler.
    engine = create_async_engine(
        POSTGRES_URL, poolclass=NullPool, connect_args={"prepare_threshold": None}
    )
    async with engine.begin() as connection:
        await connection.execute(text("TRUNCATE accounts, users CASCADE"))
    yield engine
    await engine.dispose()


@pytest.fixture
async def sessions(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> AsyncGenerator[async_sessionmaker[AsyncSession], None]:
    """The app's own session dependencies, connected to the test database."""
    maker = async_sessionmaker(engine, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr(db_module, "AsyncSessionLocal", maker)
    saved = {d: app.dependency_overrides.pop(d) for d in (get_db_session, get_read_only_db_session)}
    yield maker
    app.dependency_overrides.update(saved)


@pytest.fixture
async def fix(sessions: async_sessionmaker[AsyncSession]) -> BusinessFixture:
    async with sessions() as session:
        return await build_business_fixture(session)


def test_migrations_match_the_models_and_can_be_undone(migrated: None) -> None:
    assert "No new upgrade operations detected" in _alembic("check")
    _alembic("downgrade", "0007_conversations")
    _alembic("upgrade", "head")


async def test_unfiltered_queries_only_see_the_named_company(
    sessions: async_sessionmaker[AsyncSession], fix: BusinessFixture
) -> None:
    async with sessions() as session:
        for account in (fix.account_a, fix.account_b):
            await ingest_policy_documents(
                session, account_id=account, embedder=DeterministicEmbeddingClient()
            )
        await session.commit()
        everyone = (await session.execute(select(func.count()).select_from(Customer))).scalar_one()

    async with sessions() as session:
        restrict_to_reader(session)
        # Before a company is named, nothing is visible.
        assert (await session.execute(select(Account))).all() == []

        await scope_to_account(session, fix.account_a)
        for model in (Customer, Invoice, Payment, DocumentChunk):
            owners = set((await session.execute(select(model.account_id))).scalars())
            assert owners == {fix.account_a}, model
        assert (await session.execute(select(Account.id))).scalars().all() == [fix.account_a]
        mine = (await session.execute(select(func.count()).select_from(Customer))).scalar_one()
        assert 0 < mine < everyone

        # A rollback starts a new transaction: the limits must come back with it.
        await session.rollback()
        assert set((await session.execute(select(Customer.account_id))).scalars()) == {
            fix.account_a
        }


@pytest.mark.parametrize(
    "statement",
    [
        "SELECT email FROM users",
        "SELECT token_hash FROM user_sessions",
        "SELECT content FROM conversation_messages",
        "UPDATE customers SET name = 'x'",
        "DELETE FROM invoices",
        "CREATE TABLE t (id int)",
    ],
)
async def test_the_reader_cannot_open_other_tables_or_write(
    sessions: async_sessionmaker[AsyncSession], fix: BusinessFixture, statement: str
) -> None:
    async with sessions() as session:
        restrict_to_reader(session)
        await scope_to_account(session, fix.account_a)
        with pytest.raises(DBAPIError) as caught:
            await session.execute(text(statement))
        assert "permission denied" in str(caught.value) or "read-only" in str(caught.value)


async def test_the_limits_do_not_leak_into_other_sessions(
    engine: AsyncEngine, fix: BusinessFixture
) -> None:
    """One connection, reused: the pooler hands it to the next request as it was."""
    async with engine.connect() as connection:
        async with AsyncSession(connection) as restricted:
            restrict_to_reader(restricted)
            await scope_to_account(restricted, fix.account_a)
            await restricted.execute(select(Customer))
            await restricted.rollback()
        role = await connection.execute(text("SELECT current_user::text = session_user::text"))
        assert role.scalar_one() is True
        assert (await connection.execute(select(func.count()).select_from(User))).scalar_one() == 2


async def test_document_search_works_within_the_limits(
    sessions: async_sessionmaker[AsyncSession], fix: BusinessFixture
) -> None:
    embedder = DeterministicEmbeddingClient()
    async with sessions() as session:
        await ingest_policy_documents(session, account_id=fix.account_a, embedder=embedder)
        await session.commit()
    async with sessions() as session:
        restrict_to_reader(session)
        await scope_to_account(session, fix.account_a)
        # Asking for another company's documents finds none, even past the app's own filter.
        for account, expected in ((fix.account_a, True), (fix.account_b, False)):
            search = DocumentRetrievalService(session, account, embedder)
            found = await search.search_documents(query="late payment fees and grace period")
            assert bool(found.chunks) is expected


async def test_double_clicks_create_one_company_and_import_once(
    sessions: async_sessionmaker[AsyncSession], async_client: AsyncClient
) -> None:
    async with sessions() as session:
        _, token = await create_user_with_session(session, f"{uuid.uuid4().hex}@example.com")
    created = await asyncio.gather(*(_create(async_client, token) for _ in range(3)))
    assert sorted(res.status_code for res in created) == [201, 409, 409]
    reports = await asyncio.gather(*(_import(async_client, token, ALL) for _ in range(3)))
    assert sorted(r["counts"]["customers"]["new"] for r in reports) == [0, 0, 2]
    company = await _company(async_client, token)
    assert (company["customers"], company["invoices"], company["payments"]) == (2, 2, 1)


async def test_sign_up_import_ask_and_delete(
    sessions: async_sessionmaker[AsyncSession], fix: BusinessFixture, async_client: AsyncClient
) -> None:
    async with sessions() as session:
        _, token = await create_user_with_session(session, f"{uuid.uuid4().hex}@example.com")
    assert (await _create(async_client, token)).status_code == 201
    assert (await _import(async_client, token, ALL))["saved"] is True
    again = await _import(async_client, token, ALL)
    assert [c["unchanged"] for c in again["counts"].values()] == [2, 2, 1]
    changed = await _import(async_client, token, {"customers": CUSTOMERS.replace("Globex", "G")})
    assert changed["counts"]["customers"]["updated"] == 1

    app.dependency_overrides |= {
        get_as_of_date: lambda: AS_OF,
        get_llm_client: UnpaidLLM,
        get_embedding_client: DeterministicEmbeddingClient,
    }
    try:
        answer = await async_client.post(
            "/api/v1/chat", headers=_auth(token), json={"message": "What is unpaid?"}
        )
    finally:
        for dependency in (get_as_of_date, get_llm_client, get_embedding_client):
            app.dependency_overrides.pop(dependency)
    assert answer.status_code == 200, answer.text
    rows = answer.json()["tool_calls"][0]["result"]["invoices"]
    assert [row["invoice_number"] for row in rows] == ["A-2"]
    assert answer.json()["conversation_id"]

    res = await async_client.post(f"{URL}/delete", headers=_auth(token), json={"name": "Northwind"})
    assert res.status_code == 204, res.text
    assert await _company(async_client, token) is None
    async with sessions() as session:
        assert (await session.execute(select(Conversation))).first() is None
        assert set((await session.execute(select(Customer.account_id))).scalars()) == {
            fix.account_a,
            fix.account_b,
        }
