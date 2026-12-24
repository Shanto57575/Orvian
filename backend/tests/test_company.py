"""Creating a company, importing its records from CSV, and deleting it."""

import uuid
from datetime import date
from typing import Any

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.demo import DEMO_ROLE
from app.business.service import BusinessDataService
from app.companies import csv_import
from app.companies.csv_import import MAX_FILE_BYTES, parse_import
from app.config import BACKEND_DIR, get_settings
from app.db.models import (
    Account,
    Conversation,
    ConversationMessage,
    Customer,
    Invoice,
    Payment,
    PolicyDocument,
    User,
)
from tests.factories import build_business_fixture, create_user_with_session

URL = "/api/v1/company"
CUSTOMERS = "customer_ref,name,country\nC-1,Acme Ltd,us\nC-2,Globex,DE\n"
INVOICES = (
    "invoice_number,customer_ref,issue_date,due_date,total,tax,status\n"
    'A-1,C-1,2026-01-01,2026-01-31,"1,200.00",200,open\n'
    "A-2,c-2,2026-02-01,2026-03-01,50.5,,\n"
)
PAYMENTS = (
    "payment_ref,invoice_number,amount,paid_on,method\nP-1,A-1,1200,2026-01-20,Bank transfer\n"
)
ALL = {"customers": CUSTOMERS, "invoices": INVOICES, "payments": PAYMENTS}


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def _create(
    client: AsyncClient, token: str, name: str = "Northwind", currency: str = "USD"
) -> Response:
    return await client.post(URL, headers=_auth(token), json={"name": name, "currency": currency})


async def _import(
    client: AsyncClient, token: str, files: dict[str, str], *, save: bool = True
) -> dict[str, Any]:
    res = await client.post(
        f"{URL}/import",
        headers=_auth(token),
        files={name: (f"{name}.csv", text.encode(), "text/csv") for name, text in files.items()},
        data={"save": str(save).lower()},
    )
    assert res.status_code == 200, res.text
    body: dict[str, Any] = res.json()
    return body


async def _company(client: AsyncClient, token: str) -> dict[str, Any]:
    body: dict[str, Any] = (await client.get(URL, headers=_auth(token))).json()["company"]
    return body


async def _count(session: AsyncSession, model: Any) -> int:
    return (await session.execute(select(func.count()).select_from(model))).scalar_one()


@pytest.fixture
async def token(db_session: AsyncSession, async_client: AsyncClient) -> str:
    """A verified person who has just created the company Northwind."""
    _, token = await create_user_with_session(db_session, "owner@example.com")
    assert (await _create(async_client, token)).status_code == 201
    return token


# ---------------------------------------------------------------------------------------------
# Creating
# ---------------------------------------------------------------------------------------------
async def test_new_person_creates_one_private_company(
    async_client: AsyncClient, db_session: AsyncSession
) -> None:
    _, token = await create_user_with_session(db_session, "new@example.com")
    assert await _company(async_client, token) is None

    res = await _create(async_client, token, "  Northwind \n Traders ", "EUR")
    assert res.status_code == 201, res.text
    assert await _company(async_client, token) == {
        "name": "Northwind Traders",
        "currency": "EUR",
        "is_demo": False,
        "can_manage": True,
        "customers": 0,
        "invoices": 0,
        "payments": 0,
    }
    assert (await _create(async_client, token, "Second")).status_code == 409
    assert await _count(db_session, Account) == 1


@pytest.mark.parametrize(
    ("name", "currency"),
    [("", "USD"), (" x ", "USD"), ("...", "USD"), ("Fine", "JPY"), ("Fine", "usd")],
)
async def test_bad_company_details_are_refused(
    async_client: AsyncClient, db_session: AsyncSession, name: str, currency: str
) -> None:
    _, token = await create_user_with_session(db_session, "new@example.com")
    assert (await _create(async_client, token, name, currency)).status_code == 422
    assert await _count(db_session, Account) == 0


async def test_who_may_not_create_import_or_delete(
    async_client: AsyncClient, db_session: AsyncSession
) -> None:
    fix = await build_business_fixture(db_session)  # Its accounts are demo accounts.
    _, unverified = await create_user_with_session(db_session, "u@example.com", verified=False)
    demo, demo_token = await create_user_with_session(db_session, "demo@example.com", fix.account_a)
    await db_session.execute(update(User).where(User.id == demo.id).values(role=DEMO_ROLE))
    await db_session.commit()
    before = await _count(db_session, Customer)

    # Someone linked to the public demo company must not change it either.
    for token, expected in ((unverified, 403), (demo_token, 403), (fix.token_a, 403), ("bad", 401)):
        imported = await async_client.post(
            f"{URL}/import",
            headers=_auth(token),
            files={"customers": ("c.csv", CUSTOMERS.encode())},
            data={"save": "true"},
        )
        deleted = await async_client.post(
            f"{URL}/delete", headers=_auth(token), json={"name": "Tenant A"}
        )
        assert (imported.status_code, deleted.status_code) == (expected, expected)
    assert (await _create(async_client, unverified)).status_code == 403
    assert (await _create(async_client, demo_token)).status_code == 409
    assert await _count(db_session, Customer) == before
    assert (await _company(async_client, demo_token))["can_manage"] is False


async def test_cookie_sessions_need_the_csrf_token(
    async_client: AsyncClient, token: str, db_session: AsyncSession
) -> None:
    async_client.cookies.set(get_settings().SESSION_COOKIE_NAME, token)
    for path in ("", "/import", "/delete"):
        assert (await async_client.post(URL + path, json={"name": "X"})).status_code == 403
    assert await _count(db_session, Account) == 1


# ---------------------------------------------------------------------------------------------
# Importing
# ---------------------------------------------------------------------------------------------
async def test_preview_writes_nothing_and_saving_twice_adds_nothing(
    async_client: AsyncClient, db_session: AsyncSession, token: str
) -> None:
    preview = await _import(async_client, token, ALL, save=False)
    assert (preview["saved"], preview["issue_count"]) == (False, 0)
    assert preview["counts"]["invoices"] == {"new": 2, "updated": 0, "unchanged": 0}
    assert await _count(db_session, Customer) == 0

    assert (await _import(async_client, token, ALL))["saved"] is True
    again = await _import(async_client, token, ALL)
    assert again["counts"] == {
        "customers": {"new": 0, "updated": 0, "unchanged": 2},
        "invoices": {"new": 0, "updated": 0, "unchanged": 2},
        "payments": {"new": 0, "updated": 0, "unchanged": 1},
    }
    company = await _company(async_client, token)
    assert (company["customers"], company["invoices"], company["payments"]) == (2, 2, 1)


async def test_imported_records_answer_business_questions(
    async_client: AsyncClient, db_session: AsyncSession, token: str
) -> None:
    await _import(async_client, token, ALL)
    account_id = (await db_session.execute(select(Account.id))).scalar_one()
    service = BusinessDataService(db_session, account_id, date(2026, 3, 11))
    unpaid = await service.unpaid_invoices()
    assert [(i.invoice_number, str(i.outstanding), i.days_overdue) for i in unpaid.invoices] == [
        ("A-2", "50.50", 10)
    ]
    # A-1 was "open" in the file, but its payment covers it.
    paid = (
        await db_session.execute(select(Invoice).where(Invoice.invoice_number == "A-1"))
    ).scalar_one()
    assert (paid.status, paid.subtotal_cents, paid.tax_cents) == ("paid", 100_000, 20_000)


async def test_corrected_files_update_records_and_later_payments_settle_invoices(
    async_client: AsyncClient, db_session: AsyncSession, token: str
) -> None:
    await _import(async_client, token, {"customers": CUSTOMERS, "invoices": INVOICES})
    renamed = await _import(
        async_client, token, {"customers": CUSTOMERS.replace("Globex", "Globex GmbH")}
    )
    assert renamed["counts"]["customers"] == {"new": 0, "updated": 1, "unchanged": 1}

    settled = await _import(async_client, token, {"payments": PAYMENTS})
    assert settled["counts"]["payments"]["new"] == 1
    assert settled["counts"]["invoices"] == {"new": 0, "updated": 1, "unchanged": 0}
    invoices = await db_session.execute(select(Invoice).order_by(Invoice.invoice_number))
    assert [(i.invoice_number, i.status) for i in invoices.scalars()] == [
        ("A-1", "paid"),
        ("A-2", "open"),
    ]


HEAD = "invoice_number,customer_ref,issue_date,due_date,total,tax,status,currency\n"


@pytest.mark.parametrize(
    ("row", "column", "message"),
    [
        ("A-1,C-1,2026-02-01,2026-01-01,5,,,", "due_date", "due date is before the issue date"),
        ("A-1,C-1,01/02/2026,2026-03-01,5,,,", "issue_date", "YYYY-MM-DD"),
        ("A-1,C-1,2026-02-30,2026-03-01,5,,,", "issue_date", "does not exist"),
        ("A-1,C-1,2026-02-01,2026-03-01,-5,,,", "total", "plain number"),
        ("A-1,C-1,2026-02-01,2026-03-01,1.234,,,", "total", "plain number"),
        ('A-1,C-1,2026-02-01,2026-03-01,"12,50",,,', "total", "plain number"),
        ("A-1,C-1,2026-02-01,2026-03-01,99999999999999,,,", "total", "too large"),
        ("A-1,C-1,2026-02-01,2026-03-01,5,6,,", "tax", "more than the total"),
        ("A-1,C-1,2026-02-01,2026-03-01,5,,late,", "status", "Use one of: open, paid, void"),
        ("A-1,C-1,2026-02-01,2026-03-01,5,,,EUR", "currency", "Your company uses USD"),
        ("=A1+1,C-1,2026-02-01,2026-03-01,5,,,", "invoice_number", "letters, digits"),
        (",C-1,2026-02-01,2026-03-01,5,,,", "invoice_number", "empty"),
        ("A-1,C-9,2026-02-01,2026-03-01,5,,,", "customer_ref", "There is no customer C-9"),
        ("A-1,C-1,2026-02-01,2026-03-01,5,,,,extra", None, "more cells than the header"),
    ],
)
async def test_a_bad_row_is_named_and_stops_the_whole_import(
    async_client: AsyncClient,
    db_session: AsyncSession,
    token: str,
    row: str,
    column: str | None,
    message: str,
) -> None:
    good = "A-0,C-1,2026-02-01,2026-03-01,5,,,\n"
    report = await _import(
        async_client, token, {"customers": CUSTOMERS, "invoices": HEAD + good + "\n" + row + "\n"}
    )
    assert (report["saved"], report["issue_count"]) == (False, 1)
    issue = report["issues"][0]
    # Row 1 is the header and row 3 is blank, as in a spreadsheet.
    assert (issue["file"], issue["row"], issue["column"]) == ("invoices", 4, column)
    assert message in issue["message"]
    assert await _count(db_session, Customer) == 0


@pytest.mark.parametrize(
    ("payments", "message"),
    [
        ("P-1,A-9,5,2026-01-20,card\n", "There is no invoice A-9"),
        ("P-1,A-1,0,2026-01-20,card\n", "more than zero"),
        ("P-1,A-1,5,2026-01-20,crypto\n", "Use one of: bank_transfer"),
        ("P-1,A-1,5,2026-01-20,card\nP-1,A-1,5,2026-01-20,card\n", "Row 2 already uses P-1"),
        ("P-1,A-1,700,2026-01-20,card\nP-2,A-1,700,2026-01-21,card\n", "more than its total"),
        ("P-1,A-3,5,2026-01-20,card\n", "is void but has payments"),
    ],
)
async def test_bad_payments_are_refused(
    async_client: AsyncClient, db_session: AsyncSession, token: str, payments: str, message: str
) -> None:
    void = "A-3,C-1,2026-01-01,2026-01-31,10,,void\n"
    await _import(async_client, token, {"customers": CUSTOMERS, "invoices": INVOICES + void})
    report = await _import(
        async_client, token, {"payments": PAYMENTS.split("\n")[0] + "\n" + payments}
    )
    assert report["issue_count"] == 1, report
    assert message in report["issues"][0]["message"]
    assert await _count(db_session, Payment) == 0


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        (b"", "Missing columns: customer_ref, name"),
        (b"name\nAcme\n", "Missing columns: customer_ref"),
        (b"customer_ref,name\n", "no rows"),
        (b"customer_ref,name,name\nC-1,a,b\n", "appears twice"),
        (b"PK\x03\x04\x00\x00", "not a CSV file"),
        ("customer_ref,name\nC-1,Café\n".encode("cp1252"), "CSV UTF-8"),
        (b'customer_ref,name\nC-1,"Acme\n', "unclosed quotation mark"),
        (b"customer_ref,name\n" + b"x" * MAX_FILE_BYTES, "at most 1 MB"),
    ],
    ids=["empty", "column", "no-rows", "twice", "xlsx", "cp1252", "quote", "size"],
)
def test_unreadable_files_are_explained(raw: bytes, message: str) -> None:
    parsed = parse_import(customers=raw, invoices=None, payments=None, currency="USD")
    assert [message in issue.message for issue in parsed.issues] == [True]


def test_spreadsheet_exports_are_understood() -> None:
    """Excel adds a byte-order mark, and separates with semicolons in much of Europe."""
    raw = "\ufeffCustomer Ref;Name;Phone\r\nc-1;Acme;1\r\n;;\r\n".encode()
    parsed = parse_import(customers=raw, invoices=None, payments=None, currency="USD")
    assert parsed.issues == []
    assert [(c.customer_ref, c.name) for c in parsed.customers] == [("C-1", "Acme")]
    assert parsed.notices == ["Columns in customers that are not imported: phone."]


def test_downloadable_templates_import_without_problems() -> None:
    folder = BACKEND_DIR.parent / "frontend" / "public" / "templates"
    parsed = parse_import(
        customers=(folder / "customers.csv").read_bytes(),
        invoices=(folder / "invoices.csv").read_bytes(),
        payments=(folder / "payments.csv").read_bytes(),
        currency="USD",
    )
    assert (parsed.issues, parsed.notices) == ([], [])
    assert [len(parsed.customers), len(parsed.invoices), len(parsed.payments)] == [1, 1, 1]


def test_too_many_rows_are_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(csv_import, "MAX_ROWS", 1)
    parsed = parse_import(
        customers=CUSTOMERS.encode(), invoices=None, payments=None, currency="USD"
    )
    assert "at most 1 rows" in parsed.issues[0].message


async def test_import_never_touches_another_company(
    async_client: AsyncClient, db_session: AsyncSession, token: str
) -> None:
    """Same references, two companies: each import only sees and changes its own records."""
    _, other = await create_user_with_session(db_session, "other@example.com")
    await _create(async_client, other, "Rival")
    await _import(async_client, token, ALL)
    await _import(async_client, other, {"customers": "customer_ref,name\nC-1,Theirs\n"})

    report = await _import(async_client, other, {"payments": PAYMENTS})
    assert "There is no invoice A-1" in report["issues"][0]["message"]
    names = await db_session.execute(
        select(Customer.name).where(Customer.external_ref == "C-1").order_by(Customer.name)
    )
    assert list(names.scalars()) == ["Acme Ltd", "Theirs"]


async def test_import_needs_a_file_and_a_company(
    async_client: AsyncClient, db_session: AsyncSession, token: str
) -> None:
    empty = await async_client.post(f"{URL}/import", headers=_auth(token), data={"save": "true"})
    assert empty.status_code == 422
    _, homeless = await create_user_with_session(db_session, "none@example.com")
    res = await async_client.post(
        f"{URL}/import", headers=_auth(homeless), files={"customers": ("c.csv", b"x")}
    )
    assert res.status_code == 404


# ---------------------------------------------------------------------------------------------
# Deleting
# ---------------------------------------------------------------------------------------------
async def test_deleting_removes_everything_of_that_company_only(
    async_client: AsyncClient, db_session: AsyncSession, token: str
) -> None:
    fix = await build_business_fixture(db_session)
    await _import(async_client, token, ALL)
    owner = (
        await db_session.execute(select(User).where(User.email == "owner@example.com"))
    ).scalar_one()
    account_id = owner.account_id
    assert account_id is not None
    chat = Conversation(id=uuid.uuid4(), account_id=account_id, user_id=owner.id, title="Hi")
    db_session.add(chat)
    await db_session.flush()
    db_session.add_all(
        [
            ConversationMessage(conversation_id=chat.id, position=0, role="user", content="Hi"),
            PolicyDocument(
                account_id=account_id,
                doc_key="DOC-X",
                title="X",
                category="refunds",
                version="v1.0",
                effective_date=date(2026, 1, 1),
                filename="x.md",
                checksum_sha256="0" * 64,
            ),
        ]
    )
    await db_session.commit()
    kept = (
        await db_session.execute(select(func.count()).where(Customer.account_id == fix.account_a))
    ).scalar_one()

    wrong = await async_client.post(f"{URL}/delete", headers=_auth(token), json={"name": "north"})
    assert wrong.status_code == 422
    res = await async_client.post(
        f"{URL}/delete", headers=_auth(token), json={"name": " Northwind "}
    )
    assert res.status_code == 204, res.text

    for model in (Customer, Invoice, Payment, PolicyDocument, Conversation):
        left = select(func.count()).where(model.account_id == account_id)
        assert (await db_session.execute(left)).scalar_one() == 0
    assert await _count(db_session, ConversationMessage) == 0
    assert (
        kept
        == (
            await db_session.execute(
                select(func.count()).where(Customer.account_id == fix.account_a)
            )
        ).scalar_one()
    )
    # The person can still sign in, and may start again.
    assert await _company(async_client, token) is None
    assert (await _create(async_client, token, "Fresh")).status_code == 201


async def test_a_shared_company_cannot_be_deleted(
    async_client: AsyncClient, db_session: AsyncSession, token: str
) -> None:
    account_id = (await db_session.execute(select(Account.id))).scalar_one()
    await create_user_with_session(db_session, "colleague@example.com", account_id)
    res = await async_client.post(f"{URL}/delete", headers=_auth(token), json={"name": "Northwind"})
    assert res.status_code == 409
    assert await _count(db_session, Account) == 1
