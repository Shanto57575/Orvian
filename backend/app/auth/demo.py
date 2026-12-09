"""Shared, read-only demo identity for the one-click "Try demo" login.

The demo user is created only by ``scripts.seed_business_data --demo-user`` and only when
``DEMO_LOGIN_ENABLED`` is true does the API hand out sessions for it. The user:

- has role ``demo`` and no password (it cannot log in with credentials or reset a password);
- is linked to the synthetic demo account (``Account.is_demo``), so it only sees seeded data;
- reaches the AI only through the same read-only, allowlisted tools as everyone else.

Because many visitors share it, actions that would affect *other* visitors' sessions
(``logout-all``) are refused, and session listings show only the caller's own session.
"""

import uuid
from datetime import date

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Account, User

DEMO_ROLE = "demo"
DEMO_AUTH_PROVIDER = "demo"


def is_demo_user(user: User) -> bool:
    return user.role == DEMO_ROLE


async def get_demo_user(db: AsyncSession, email: str) -> User:
    """The seeded demo user, or 503 if the demo has not been set up correctly."""
    user = (
        await db.execute(select(User).where(func.lower(User.email) == email.strip().lower()))
    ).scalar_one_or_none()
    if user is None or not is_demo_user(user) or not user.is_active or not user.is_verified:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The demo is not set up on this server yet.",
        )
    account = await db.get(Account, user.account_id) if user.account_id else None
    if account is None or not account.is_demo:
        # Never hand out a shared session for an account holding non-demo data.
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The demo is not set up on this server yet.",
        )
    return user


async def business_as_of(
    db: AsyncSession,
    account_id: uuid.UUID,
    today: date,
    frozen: date | None,
) -> date:
    """The business "today" for ``account_id``.

    Demo accounts hold a seeded snapshot, so when ``frozen`` (``DEMO_AS_OF_DATE``) is set
    they are answered as of that date; aging and "this month" then match the data. Other
    accounts always use the real date.
    """
    if frozen is None:
        return today
    is_demo = (
        await db.execute(select(Account.is_demo).where(Account.id == account_id))
    ).scalar_one_or_none()
    return frozen if is_demo else today
