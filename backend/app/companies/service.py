"""Create, describe and delete the company a person signed up with."""

import re
import uuid

from sqlalchemy import CursorResult, delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    Account,
    Conversation,
    ConversationMessage,
    Customer,
    DocumentChunk,
    Invoice,
    Payment,
    PolicyDocument,
    User,
)

# Currencies with two decimals, which is how amounts are stored (integer cents).
CURRENCIES = (
    *("USD", "EUR", "GBP", "AED", "AUD", "BDT", "BRL", "CAD", "CHF", "CNY", "DKK", "HKD"),
    *("INR", "MXN", "MYR", "NOK", "NZD", "PHP", "PKR", "PLN", "SAR", "SEK", "SGD", "THB"),
    *("TRY", "ZAR"),
)
MIN_NAME_CHARS, MAX_NAME_CHARS = 2, 100
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")


def clean_company_name(name: str) -> str:
    cleaned = " ".join(_CONTROL_CHARS_RE.sub(" ", name).split())
    if not MIN_NAME_CHARS <= len(cleaned) <= MAX_NAME_CHARS or not re.search(r"\w", cleaned):
        raise ValueError(f"Use {MIN_NAME_CHARS} to {MAX_NAME_CHARS} characters for the name.")
    return cleaned


async def create_company(
    session: AsyncSession, user: User, *, name: str, currency: str
) -> Account | None:
    """A new company with ``user`` as its member; None if they already have one."""
    account_id = uuid.uuid4()
    account = Account(
        id=account_id, name=name, slug=f"co-{account_id.hex}", is_demo=False, currency=currency
    )
    session.add(account)
    await session.flush()
    # Checked by the database, so two requests at once cannot both create a company.
    joined = await session.execute(
        update(User)
        .where(User.id == user.id, User.account_id.is_(None))
        .values(account_id=account_id)
        .execution_options(synchronize_session=False)
    )
    assert isinstance(joined, CursorResult)
    if joined.rowcount != 1:
        await session.rollback()
        return None
    await session.commit()
    return account


async def record_counts(session: AsyncSession, account_id: uuid.UUID) -> dict[str, int]:
    row = (
        await session.execute(
            select(
                *(
                    select(func.count())
                    .select_from(model)
                    .where(model.account_id == account_id)
                    .scalar_subquery()
                    .label(name)
                    for name, model in (
                        ("customers", Customer),
                        ("invoices", Invoice),
                        ("payments", Payment),
                    )
                )
            )
        )
    ).one()
    return dict(row._mapping)


async def lock_company(session: AsyncSession, account_id: uuid.UUID) -> Account | None:
    """The company, locked until the transaction ends: imports and deletion take turns."""
    return (
        await session.execute(select(Account).where(Account.id == account_id).with_for_update())
    ).scalar_one_or_none()


async def has_other_members(session: AsyncSession, account_id: uuid.UUID, user: User) -> bool:
    found = await session.execute(
        select(User.id).where(User.account_id == account_id, User.id != user.id).limit(1)
    )
    return found.first() is not None


async def delete_company(session: AsyncSession, account_id: uuid.UUID) -> None:
    """Permanently delete the company with everything in it. The people keep their logins."""
    chats = select(Conversation.id).where(Conversation.account_id == account_id)
    await session.execute(
        delete(ConversationMessage).where(ConversationMessage.conversation_id.in_(chats))
    )
    for model in (Conversation, DocumentChunk, PolicyDocument, Payment, Invoice, Customer):
        await session.execute(delete(model).where(model.account_id == account_id))
    await session.execute(update(User).where(User.account_id == account_id).values(account_id=None))
    await session.execute(delete(Account).where(Account.id == account_id))
    await session.commit()
