"""Reproducible, idempotent synthetic business data seed for one fictional demo company.

Usage (from backend/):
    uv run python -m scripts.seed_business_data --member you@example.com
    uv run python -m scripts.seed_business_data --demo-user   # shared "Try demo" identity
    uv run python -m scripts.seed_business_data --seed 42 --anchor-date 2026-10-15 --dry-run

The anchor date is the snapshot's "today": the last invoices are issued just before it and
aging is computed from it. It defaults to ``DEMO_AS_OF_DATE`` when set (so the API's frozen
demo date and the data agree), otherwise to today's UTC date.

Guarantees:
- Deterministic: same ``--seed`` and ``--anchor-date`` always produce identical rows and IDs.
- Idempotent: re-running replaces only the demo account's customers/invoices/payments inside
  one transaction. Users, sessions and other auth data are never deleted.
- Demo access is granted only to the explicitly named, verified, active user (``--member``)
  and, with ``--demo-user``, to the shared passwordless ``demo`` role user (DEMO_USER_EMAIL).
- Refuses to run when ENVIRONMENT=production.

All names, emails (``@example.com``) and amounts are fictional.
"""

import argparse
import asyncio
import random
import re
import sys
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from sqlalchemy import delete, func, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.demo import DEMO_AUTH_PROVIDER, DEMO_ROLE
from app.config import get_settings
from app.db.models import DISPUTE_REASONS, Account, Customer, Invoice, Payment, User

DEMO_ACCOUNT_SLUG = "demo-brightline-supply"
DEMO_ACCOUNT_NAME = "Brightline Supply Co. (Synthetic Demo)"
DEMO_CURRENCY = "USD"
DEFAULT_SEED = 42
DEFAULT_ANCHOR = date(2026, 10, 15)
HISTORY_MONTHS = 18
TAX_RATE_PERCENT = 8
# Share of still-open invoices that already received a partial payment (part of the balance).
PARTIAL_PAYMENT_RATE = 0.2
# Open invoices the customer has formally disputed (one per reason, filed within the 15-day
# window of DOC-REFUNDS section 1).
DISPUTE_COUNT = len(DISPUTE_REASONS)
DISPUTE_LOOKBACK_DAYS = 120
_NAMESPACE = uuid.UUID("6f1c2a52-4d0e-4c39-9a57-0f2f6d1e8b10")

# Hand-written fictional customers: (name, industry, country, segment). Industry, country
# and size fit the name (an "Ltd" in GB, a "Pty Ltd" in AU, a bakery is a small business).
_CUSTOMERS: tuple[tuple[str, str, str, str], ...] = (
    ("Harlow & Pierce Dental Group", "Healthcare", "US", "smb"),
    ("Northfield Cold Storage Inc.", "Transportation", "US", "mid_market"),
    ("Copperline Builders LLC", "Construction", "US", "mid_market"),
    ("Sable Creek Brewing Co.", "Food & Beverage", "US", "smb"),
    ("Meridian Pediatric Associates", "Healthcare", "US", "smb"),
    ("Bramble Lane Bakery", "Food & Beverage", "US", "smb"),
    ("Ostrander Machine Works", "Manufacturing", "US", "enterprise"),
    ("Kestrel Analytics Inc.", "Software", "US", "mid_market"),
    ("Redline Freight Partners", "Transportation", "US", "enterprise"),
    ("Wexford Family Clinics", "Healthcare", "US", "mid_market"),
    ("Blue Heron Hotel Group", "Hospitality", "US", "enterprise"),
    ("Talbot & Greer Architects", "Professional Services", "US", "smb"),
    ("Lakeshore Print & Sign", "Media", "US", "smb"),
    ("Granite Peak Outfitters", "Retail", "US", "smb"),
    ("Fairmount Veterinary Hospital", "Healthcare", "US", "smb"),
    ("Ridgeway Electrical Contractors", "Construction", "US", "mid_market"),
    ("Calloway Event Studios", "Media", "US", "smb"),
    ("Ironbridge Fabrication Inc.", "Manufacturing", "US", "mid_market"),
    ("Pinewood Senior Living", "Healthcare", "US", "enterprise"),
    ("Marlowe Street Coffee Roasters", "Food & Beverage", "US", "smb"),
    ("Tern Island Marina", "Hospitality", "US", "smb"),
    ("Halvorsen Engineering PLLC", "Professional Services", "US", "smb"),
    ("Cobalt Ridge Software", "Software", "US", "smb"),
    ("Sunbelt Office Interiors", "Retail", "US", "mid_market"),
    ("Delacroix Family Restaurants", "Hospitality", "US", "mid_market"),
    ("Maple Hollow Construction Ltd.", "Construction", "CA", "smb"),
    ("Laurentide Logistics Inc.", "Transportation", "CA", "enterprise"),
    ("Pemberton Dental Centre", "Healthcare", "CA", "smb"),
    ("Fraser Valley Growers Co-op", "Food & Beverage", "CA", "mid_market"),
    ("Lakehead Outdoor Supply", "Retail", "CA", "smb"),
    ("Ashcombe & Rowe Solicitors LLP", "Professional Services", "GB", "smb"),
    ("Thornbury Precision Ltd", "Manufacturing", "GB", "mid_market"),
    ("Kingsmere Hotels Ltd", "Hospitality", "GB", "mid_market"),
    ("Holloway Lane Surgery", "Healthcare", "GB", "smb"),
    ("Brackenridge Media Ltd", "Media", "GB", "smb"),
    ("Coral Coast Hospitality Pty Ltd", "Hospitality", "AU", "mid_market"),
    ("Southern Cross Haulage Pty Ltd", "Transportation", "AU", "mid_market"),
    ("Wattle Grove Medical Centre", "Healthcare", "AU", "smb"),
    ("Bluegum Software Pty Ltd", "Software", "AU", "smb"),
    ("Ironbark Civil Pty Ltd", "Construction", "AU", "smb"),
)
CUSTOMER_COUNT = len(_CUSTOMERS)
# segment -> (invoice probability per month, base subtotal cents, payment terms days)
_SEGMENTS: dict[str, tuple[float, int, int]] = {
    "smb": (0.65, 180_000, 30),
    "mid_market": (0.80, 650_000, 30),
    "enterprise": (0.90, 2_400_000, 45),
}
# payer profile -> (weight, min delay days, max delay days, probability of never paying)
_PAYERS: dict[str, tuple[int, int, int, float]] = {
    "prompt": (35, 0, 20, 0.0),
    "typical": (40, 10, 45, 0.02),
    "late": (18, 30, 95, 0.05),
    "delinquent": (7, 60, 150, 0.45),
}
_METHODS = {
    "smb": ["card", "card", "ach", "check"],
    "mid_market": ["ach", "bank_transfer", "card"],
    "enterprise": ["bank_transfer", "ach"],
}
# Mild seasonality: stronger Q4, softer summer.
_SEASONALITY = {
    1: 0.95,
    2: 0.9,
    3: 1.0,
    4: 1.0,
    5: 1.0,
    6: 0.92,
    7: 0.88,
    8: 0.9,
    9: 1.02,
    10: 1.08,
    11: 1.15,
    12: 1.2,
}


@dataclass(frozen=True)
class SeedReport:
    account_id: uuid.UUID
    customers: int
    invoices: int
    payments: int
    member_email: str | None


class SeedError(RuntimeError):
    """Raised when seeding preconditions are not met."""


def _uid(kind: str, key: str) -> uuid.UUID:
    return uuid.uuid5(_NAMESPACE, f"{DEMO_ACCOUNT_SLUG}:{kind}:{key}")


def _weighted(rng: random.Random, table: dict[str, Any]) -> str:
    names = list(table)
    return rng.choices(names, weights=[table[n][0] for n in names], k=1)[0]


def _email_slug(name: str) -> str:
    """'Harlow & Pierce Dental Group' -> 'harlow-and-pierce-dental-group'."""
    return re.sub(r"[^a-z0-9]+", "-", name.lower().replace("&", "and")).strip("-")


def _month_start(d: date, delta: int) -> date:
    index = d.year * 12 + (d.month - 1) + delta
    return date(index // 12, index % 12 + 1, 1)


def _timestamp(d: date) -> datetime:
    return datetime.combine(d, time(9, 0), tzinfo=UTC)


def generate_dataset(
    seed: int, anchor: date, account_id: uuid.UUID
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Pure, deterministic generation of customer, invoice and payment rows."""
    rng = random.Random(seed)
    # Separate stream so partial payments do not reshuffle every other generated value.
    partial_rng = random.Random(seed * 7919 + 1)
    first_month = _month_start(anchor, -(HISTORY_MONTHS - 1))

    roster = list(_CUSTOMERS)
    rng.shuffle(roster)

    customers: list[dict[str, Any]] = []
    profiles: dict[str, tuple[str, str]] = {}
    for i, (name, industry, country, segment) in enumerate(roster):
        ref = f"CUST-{i + 1:04d}"
        payer = _weighted(rng, _PAYERS)
        profiles[ref] = (segment, payer)
        customers.append(
            {
                "id": _uid("customer", ref),
                "account_id": account_id,
                "external_ref": ref,
                "name": name,
                "email": f"ap@{_email_slug(name)}.example.com",
                "industry": industry,
                "country": country,
                "segment": segment,
                "created_at": _timestamp(first_month - timedelta(days=rng.randint(10, 400))),
            }
        )

    drafts: list[tuple[date, str, int]] = []
    for customer in customers:
        ref = customer["external_ref"]
        segment, _ = profiles[ref]
        probability, base, _ = _SEGMENTS[segment]
        size = rng.uniform(0.6, 1.6)
        for m in range(HISTORY_MONTHS):
            month = _month_start(first_month, m)
            if rng.random() > probability:
                continue
            issue = month + timedelta(days=rng.randint(0, 27))
            if issue > anchor:
                continue
            subtotal = int(base * size * _SEASONALITY[month.month] * rng.uniform(0.75, 1.25))
            subtotal = max(5_000, subtotal - subtotal % 100)  # whole dollars
            drafts.append((issue, ref, subtotal))
    drafts.sort(key=lambda d: (d[0], d[1]))

    invoices: list[dict[str, Any]] = []
    payments: list[dict[str, Any]] = []
    for seq, (issue, ref, subtotal) in enumerate(drafts, start=1):
        segment, payer = profiles[ref]
        terms = _SEGMENTS[segment][2]
        _, min_delay, max_delay, never_pay = _PAYERS[payer]
        number = f"INV-{seq:06d}"
        invoice_id = _uid("invoice", number)
        tax = (subtotal * TAX_RATE_PERCENT + 50) // 100
        total = subtotal + tax
        due = issue + timedelta(days=terms)
        status = "open"
        payments_before = len(payments)

        if rng.random() < 0.02:
            status = "void"
        elif rng.random() >= never_pay:
            pay_date = issue + timedelta(days=rng.randint(min_delay, max_delay))
            method = rng.choice(_METHODS[segment])
            if rng.random() < 0.15:
                # Two installments: a partial first payment, then the remainder.
                first_amount = (total * rng.randint(30, 60)) // 100
                first_date = issue + timedelta(days=(pay_date - issue).days // 2)
                if first_date <= anchor:
                    payments.append(
                        {
                            "id": _uid("payment", f"{number}:1"),
                            "account_id": account_id,
                            "invoice_id": invoice_id,
                            "amount_cents": first_amount,
                            "paid_on": first_date,
                            "method": method,
                            "created_at": _timestamp(first_date),
                        }
                    )
                    if pay_date <= anchor:
                        payments.append(
                            {
                                "id": _uid("payment", f"{number}:2"),
                                "account_id": account_id,
                                "invoice_id": invoice_id,
                                "amount_cents": total - first_amount,
                                "paid_on": pay_date,
                                "method": method,
                                "created_at": _timestamp(pay_date),
                            }
                        )
                        status = "paid"
            elif pay_date <= anchor:
                payments.append(
                    {
                        "id": _uid("payment", f"{number}:1"),
                        "account_id": account_id,
                        "invoice_id": invoice_id,
                        "amount_cents": total,
                        "paid_on": pay_date,
                        "method": method,
                        "created_at": _timestamp(pay_date),
                    }
                )
                status = "paid"

        already_paid = len(payments) > payments_before
        days_open = (anchor - issue).days
        if (
            status == "open"
            and not already_paid
            and days_open >= 7
            and partial_rng.random() < PARTIAL_PAYMENT_RATE
        ):
            # Customer paid part of the balance and still owes the rest.
            partial_on = issue + timedelta(days=partial_rng.randint(7, days_open))
            payments.append(
                {
                    "id": _uid("payment", f"{number}:partial"),
                    "account_id": account_id,
                    "invoice_id": invoice_id,
                    "amount_cents": (total * partial_rng.randint(25, 70)) // 100,
                    "paid_on": partial_on,
                    "method": partial_rng.choice(_METHODS[segment]),
                    "created_at": _timestamp(partial_on),
                }
            )

        invoices.append(
            {
                "id": invoice_id,
                "account_id": account_id,
                "customer_id": _uid("customer", ref),
                "invoice_number": number,
                "issue_date": issue,
                "due_date": due,
                "currency": DEMO_CURRENCY,
                "subtotal_cents": subtotal,
                "tax_cents": tax,
                "total_cents": total,
                "status": status,
                "created_at": _timestamp(issue),
            }
        )
    _mark_disputes(invoices, anchor, random.Random(seed * 104729 + 3))
    return customers, invoices, payments


def _mark_disputes(invoices: list[dict[str, Any]], anchor: date, rng: random.Random) -> None:
    """Dispute a few recent open invoices, each filed 2-14 days after its issue date."""
    for invoice in invoices:
        invoice["disputed_on"] = None
        invoice["dispute_reason"] = None
    eligible = [
        inv
        for inv in invoices
        if inv["status"] == "open"
        and 2 <= (anchor - inv["issue_date"]).days <= DISPUTE_LOOKBACK_DAYS
    ]
    chosen = rng.sample(eligible, min(DISPUTE_COUNT, len(eligible)))
    for invoice, reason in zip(chosen, rng.sample(DISPUTE_REASONS, len(chosen)), strict=True):
        latest = min(14, (anchor - invoice["issue_date"]).days)
        invoice["disputed_on"] = invoice["issue_date"] + timedelta(days=rng.randint(2, latest))
        invoice["dispute_reason"] = reason


async def seed_demo_data(
    session: AsyncSession,
    *,
    seed: int = DEFAULT_SEED,
    anchor: date = DEFAULT_ANCHOR,
    member_email: str | None = None,
    demo_user_email: str | None = None,
) -> SeedReport:
    """Idempotently (re)create the demo account's business data. Caller commits."""
    account = (
        await session.execute(select(Account).where(Account.slug == DEMO_ACCOUNT_SLUG))
    ).scalar_one_or_none()
    if account is None:
        account = Account(
            id=_uid("account", DEMO_ACCOUNT_SLUG),
            name=DEMO_ACCOUNT_NAME,
            slug=DEMO_ACCOUNT_SLUG,
            is_demo=True,
            currency=DEMO_CURRENCY,
        )
        session.add(account)
        await session.flush()
    elif not account.is_demo:
        raise SeedError(f"Account '{DEMO_ACCOUNT_SLUG}' exists but is not a demo account.")

    member: User | None = None
    if member_email:
        member = (
            await session.execute(
                select(User).where(func.lower(User.email) == member_email.strip().lower())
            )
        ).scalar_one_or_none()
        if member is None:
            raise SeedError("Member user not found. Register and verify the user first.")
        if not member.is_verified or not member.is_active:
            raise SeedError("Member user must be verified and active.")
        if member.account_id is not None and member.account_id != account.id:
            raise SeedError("Member user is already linked to a different account.")

    customers, invoices, payments = generate_dataset(seed, anchor, account.id)

    # Replace only this demo account's business rows (children first).
    await session.execute(delete(Payment).where(Payment.account_id == account.id))
    await session.execute(delete(Invoice).where(Invoice.account_id == account.id))
    await session.execute(delete(Customer).where(Customer.account_id == account.id))
    await session.execute(insert(Customer), customers)
    if invoices:
        await session.execute(insert(Invoice), invoices)
    if payments:
        await session.execute(insert(Payment), payments)

    if member is not None:
        member.account_id = account.id

    if demo_user_email:
        await ensure_demo_user(session, account, demo_user_email)

    return SeedReport(
        account_id=account.id,
        customers=len(customers),
        invoices=len(invoices),
        payments=len(payments),
        member_email=member.email if member else None,
    )


def resolve_anchor(explicit: date | None, demo_as_of: date | None, today: date) -> date:
    """The snapshot date: ``--anchor-date``, else ``DEMO_AS_OF_DATE``, else today."""
    return explicit or demo_as_of or today


async def ensure_demo_user(session: AsyncSession, account: Account, email: str) -> User:
    """Create or refresh the shared, passwordless, read-only demo user for ``account``."""
    if not account.is_demo:
        raise SeedError("The demo user may only be linked to a demo account.")
    normalized = email.strip().lower()
    user = (
        await session.execute(select(User).where(func.lower(User.email) == normalized))
    ).scalar_one_or_none()
    if user is None:
        user = User(email=normalized)
        session.add(user)
    elif user.role != DEMO_ROLE:
        raise SeedError("DEMO_USER_EMAIL belongs to a non-demo user; refusing to convert it.")
    user.full_name = "Demo Visitor"
    user.hashed_password = None
    user.role = DEMO_ROLE
    user.auth_provider = DEMO_AUTH_PROVIDER
    user.is_active = True
    user.is_verified = True
    user.account_id = account.id
    await session.flush()
    return user


async def _main(args: argparse.Namespace) -> int:
    from app.db.session import AsyncSessionLocal, async_engine

    settings = get_settings()
    anchor = resolve_anchor(args.anchor_date, settings.DEMO_AS_OF_DATE, datetime.now(UTC).date())
    if settings.ENVIRONMENT == "production":
        print("Refusing to seed synthetic data with ENVIRONMENT=production.", file=sys.stderr)
        return 2
    try:
        async with AsyncSessionLocal() as session:
            try:
                report = await seed_demo_data(
                    session,
                    seed=args.seed,
                    anchor=anchor,
                    member_email=args.member,
                    demo_user_email=settings.DEMO_USER_EMAIL if args.demo_user else None,
                )
                if args.dry_run:
                    await session.rollback()
                else:
                    await session.commit()
            except Exception:
                await session.rollback()
                raise
    except SeedError as exc:
        print(f"Seed aborted: {exc}", file=sys.stderr)
        return 1
    finally:
        await async_engine.dispose()

    mode = "DRY RUN (rolled back)" if args.dry_run else "committed"
    print(
        f"Seed {mode}: account={report.account_id} anchor={anchor.isoformat()} "
        f"customers={report.customers} "
        f"invoices={report.invoices} payments={report.payments} "
        f"member={report.member_email or '-'}"
    )
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed synthetic Orvian demo business data.")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument(
        "--anchor-date",
        type=date.fromisoformat,
        default=None,
        help="Snapshot date (YYYY-MM-DD). Default: DEMO_AS_OF_DATE, else today (UTC).",
    )
    parser.add_argument("--member", help="Email of an existing verified user to grant access.")
    parser.add_argument(
        "--demo-user",
        action="store_true",
        help="Create/refresh the shared read-only demo user (DEMO_USER_EMAIL).",
    )
    parser.add_argument("--dry-run", action="store_true", help="Generate and roll back.")
    args = parser.parse_args()
    # psycopg's async mode cannot run on Windows' default (Proactor) event loop.
    raise SystemExit(asyncio.run(_main(args), loop_factory=asyncio.SelectorEventLoop))


if __name__ == "__main__":
    main()
