"""SQLAlchemy 2 database engine and session configuration for Neon PostgreSQL with pgvector."""

import uuid
from collections.abc import AsyncGenerator
from typing import Any

from sqlalchemy import Connection, create_engine, event, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings

settings = get_settings()


class Base(DeclarativeBase):
    """Base declarative class for all SQLAlchemy models."""

    pass


# Async engine for FastAPI request handling (Neon pooled connection)
async_engine: AsyncEngine = create_async_engine(
    settings.DATABASE_URL,
    pool_size=settings.DB_POOL_SIZE,
    max_overflow=settings.DB_MAX_OVERFLOW,
    pool_pre_ping=settings.DB_POOL_PRE_PING,
    pool_timeout=settings.DB_POOL_TIMEOUT,
    pool_recycle=settings.DB_POOL_RECYCLE_SECONDS,
    connect_args=(
        {"connect_timeout": settings.DB_CONNECT_TIMEOUT_SECONDS}
        if settings.DATABASE_URL.startswith("postgresql")
        else {}
    ),
    echo=settings.DEBUG,
    # SQL errors reach the logs; bound values (emails, questions, documents) must not.
    hide_parameters=not settings.DEBUG,
)

AsyncSessionLocal = async_sessionmaker(
    bind=async_engine,
    autocommit=False,
    autoflush=False,
    expire_on_commit=False,
    class_=AsyncSession,
)


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency yielding an async database session."""
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


# Created by migration 0008. It can only read company tables, and row-level security shows it
# only the rows of the company named in the ``app.account_id`` setting.
READER_ROLE = "orvian_reader"
_SCOPE_KEY = "account_id"
_SET_SCOPE = text("SELECT set_config('app.account_id', :account_id, true)")


def _restrict_transaction(session: Session, _transaction: object, connection: Connection) -> None:
    """Runs whenever the session starts a transaction, so none can be unrestricted."""
    if connection.dialect.name != "postgresql":
        return  # SQLite (unit tests) has no roles; queries still filter by account.
    connection.execute(text("SET TRANSACTION READ ONLY"))
    connection.execute(text(f"SET LOCAL ROLE {READER_ROLE}"))
    connection.execute(_SET_SCOPE, {"account_id": session.info.get(_SCOPE_KEY, "")})


def restrict_to_reader(session: AsyncSession) -> None:
    """Make every transaction of ``session`` read-only and limited to one company's rows.

    Until ``scope_to_account`` names the company, it sees no rows at all.
    """
    event.listen(session.sync_session, "after_begin", _restrict_transaction)


async def scope_to_account(session: AsyncSession, account_id: uuid.UUID) -> None:
    """Name the company whose rows a restricted session may read."""
    session.info[_SCOPE_KEY] = str(account_id)
    if session.get_bind().dialect.name == "postgresql" and session.in_transaction():
        await session.execute(_SET_SCOPE, {"account_id": str(account_id)})


async def get_read_only_db_session() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency yielding a separate, restricted session for AI-driven queries.

    PostgreSQL itself refuses writes and hides other companies' rows, so even a bug in a
    query cannot change data or leak it. The caller names the company with
    ``scope_to_account``. The transaction is always rolled back; nothing is ever committed.
    """
    async with AsyncSessionLocal() as session:
        try:
            restrict_to_reader(session)
            yield session
        finally:
            await session.rollback()


# Sync engine for Alembic migrations and administrative CLI tasks
def get_sync_engine(database_url: str | None = None) -> Any:
    """Create a synchronous SQLAlchemy engine for sync tasks."""
    url = database_url or settings.DATABASE_URL
    return create_engine(
        url,
        pool_pre_ping=settings.DB_POOL_PRE_PING,
        echo=settings.DEBUG,
    )


SyncSessionLocal = sessionmaker(
    bind=get_sync_engine(),
    autocommit=False,
    autoflush=False,
    class_=Session,
)
