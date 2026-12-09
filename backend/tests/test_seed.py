"""Tests for synthetic business data seed script: determinism, idempotency, and access scoping."""

import uuid

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Customer, Invoice, Payment, User
from scripts.seed_business_data import (
    DEFAULT_ANCHOR,
    DEFAULT_SEED,
    SeedError,
    generate_dataset,
    seed_demo_data,
)
from tests.factories import create_user_with_session


def test_generate_dataset_determinism() -> None:
    test_account_id = uuid.uuid4()
    c1, i1, p1 = generate_dataset(DEFAULT_SEED, DEFAULT_ANCHOR, test_account_id)
    c2, i2, p2 = generate_dataset(DEFAULT_SEED, DEFAULT_ANCHOR, test_account_id)

    assert len(c1) == len(c2) == 40
    assert len(i1) == len(i2)
    assert len(p1) == len(p2)
    assert [c["external_ref"] for c in c1] == [c["external_ref"] for c in c2]
    assert [inv["invoice_number"] for inv in i1] == [inv["invoice_number"] for inv in i2]
    assert [p["amount_cents"] for p in p1] == [p["amount_cents"] for p in p2]


@pytest.mark.asyncio
async def test_seed_demo_data_idempotency(db_session: AsyncSession) -> None:
    # First seed execution
    r1 = await seed_demo_data(db_session, seed=DEFAULT_SEED, anchor=DEFAULT_ANCHOR)
    await db_session.commit()

    cust_count_1 = (await db_session.execute(select(func.count(Customer.id)))).scalar_one()
    inv_count_1 = (await db_session.execute(select(func.count(Invoice.id)))).scalar_one()
    pay_count_1 = (await db_session.execute(select(func.count(Payment.id)))).scalar_one()

    assert cust_count_1 == r1.customers == 40
    assert inv_count_1 == r1.invoices
    assert pay_count_1 == r1.payments

    # Second seed execution (same parameters)
    await seed_demo_data(db_session, seed=DEFAULT_SEED, anchor=DEFAULT_ANCHOR)
    await db_session.commit()

    cust_count_2 = (await db_session.execute(select(func.count(Customer.id)))).scalar_one()
    inv_count_2 = (await db_session.execute(select(func.count(Invoice.id)))).scalar_one()
    pay_count_2 = (await db_session.execute(select(func.count(Payment.id)))).scalar_one()

    # Counts must remain identical — no duplicate entries or constraint violations
    assert cust_count_1 == cust_count_2
    assert inv_count_1 == inv_count_2
    assert pay_count_1 == pay_count_2


@pytest.mark.asyncio
async def test_seed_demo_data_member_assignment(db_session: AsyncSession) -> None:
    # 1. Unverified user rejected
    user_unverified, _ = await create_user_with_session(
        db_session, "pending@example.com", verified=False
    )
    with pytest.raises(SeedError, match="must be verified and active"):
        await seed_demo_data(
            db_session,
            seed=DEFAULT_SEED,
            anchor=DEFAULT_ANCHOR,
            member_email="pending@example.com",
        )

    # 2. Non-existent user rejected
    with pytest.raises(SeedError, match="Member user not found"):
        await seed_demo_data(
            db_session,
            seed=DEFAULT_SEED,
            anchor=DEFAULT_ANCHOR,
            member_email="ghost@example.com",
        )

    # 3. Verified user successfully granted demo access
    user_verified, _ = await create_user_with_session(
        db_session, "verified@example.com", verified=True
    )
    assert user_verified.account_id is None

    report = await seed_demo_data(
        db_session,
        seed=DEFAULT_SEED,
        anchor=DEFAULT_ANCHOR,
        member_email="verified@example.com",
    )
    await db_session.commit()

    refreshed_user = (
        await db_session.execute(select(User).where(User.email == "verified@example.com"))
    ).scalar_one()

    assert refreshed_user.account_id == report.account_id


def test_resolve_anchor_precedence() -> None:
    from datetime import date

    from scripts.seed_business_data import resolve_anchor

    explicit, frozen, today = date(2026, 1, 1), date(2026, 2, 1), date(2026, 3, 1)
    assert resolve_anchor(explicit, frozen, today) == explicit
    assert resolve_anchor(None, frozen, today) == frozen
    assert resolve_anchor(None, None, today) == today


def test_dataset_never_issues_invoices_after_anchor() -> None:
    from datetime import date

    anchor = date(2026, 12, 9)
    _, invoices, payments = generate_dataset(DEFAULT_SEED, anchor, uuid.uuid4())
    assert max(i["issue_date"] for i in invoices) <= anchor
    assert max(p["paid_on"] for p in payments) <= anchor
    # Fresh data: invoices exist in the anchor's own month.
    assert any(i["issue_date"].replace(day=1) == anchor.replace(day=1) for i in invoices)


def test_dataset_has_partly_paid_open_invoices() -> None:
    _, invoices, payments = generate_dataset(DEFAULT_SEED, DEFAULT_ANCHOR, uuid.uuid4())
    paid_by_invoice: dict[uuid.UUID, int] = {}
    for p in payments:
        paid_by_invoice[p["invoice_id"]] = (
            paid_by_invoice.get(p["invoice_id"], 0) + p["amount_cents"]
        )
    open_invoices = [i for i in invoices if i["status"] == "open"]
    partly_paid = [i for i in open_invoices if paid_by_invoice.get(i["id"], 0) > 0]
    # A visible handful of partial balances, and none of them overpaid or fully settled.
    assert len(partly_paid) >= 8
    assert all(paid_by_invoice[i["id"]] < i["total_cents"] for i in partly_paid)
    # Paid invoices are paid exactly in full; void invoices carry no payments.
    for inv in invoices:
        if inv["status"] == "paid":
            assert paid_by_invoice[inv["id"]] == inv["total_cents"]
        if inv["status"] == "void":
            assert inv["id"] not in paid_by_invoice


def test_customer_roster_is_unique_and_plausible() -> None:
    customers, _, _ = generate_dataset(DEFAULT_SEED, DEFAULT_ANCHOR, uuid.uuid4())
    names = [c["name"] for c in customers]
    emails = [c["email"] for c in customers]
    assert len(names) == len(set(names)) == 40
    assert len(set(emails)) == 40
    # Reserved example domain only: never a deliverable address.
    assert all(e.startswith("ap@") and e.endswith(".example.com") for e in emails)
    # No two customers share a first word ("Keystone Studios", "Keystone Foods", ...).
    first_words = [n.split()[0] for n in names]
    assert len(first_words) == len(set(first_words))
    for c in customers:
        if c["name"].endswith("Pty Ltd"):
            assert c["country"] == "AU"
    assert {c["segment"] for c in customers} == {"smb", "mid_market", "enterprise"}


def test_dataset_has_one_dispute_per_reason_within_filing_window() -> None:
    from datetime import timedelta

    from app.db.models import DISPUTE_REASONS

    for anchor in (DEFAULT_ANCHOR, DEFAULT_ANCHOR + timedelta(days=55)):
        _, invoices, _ = generate_dataset(DEFAULT_SEED, anchor, uuid.uuid4())
        disputed = [i for i in invoices if i["disputed_on"] is not None]
        assert sorted(i["dispute_reason"] for i in disputed) == sorted(DISPUTE_REASONS)
        for inv in disputed:
            assert inv["status"] == "open"
            days_after_issue = (inv["disputed_on"] - inv["issue_date"]).days
            assert 2 <= days_after_issue <= 14  # DOC-REFUNDS: within 15 days of issue
            assert inv["disputed_on"] <= anchor
        undisputed = [i for i in invoices if i["disputed_on"] is None]
        assert all(i["dispute_reason"] is None for i in undisputed)
