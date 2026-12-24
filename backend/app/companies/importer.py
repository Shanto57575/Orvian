"""Compare parsed CSV rows with a company's saved records, and save them all or not at all.

Records are matched by the company's own references, so importing the same file twice changes
nothing and importing a corrected file updates what changed. Records missing from a file are
left alone.
"""

import uuid
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.companies.csv_import import ImportFile, Issue, ParsedImport
from app.db.models import Account, Customer, Invoice, Payment

MAX_RECORDS_PER_TABLE = 50_000

Values = dict[str, Any]
Entity = type[Customer] | type[Invoice] | type[Payment]


@dataclass
class TableChanges:
    new: list[Values] = field(default_factory=list)
    updated: list[Values] = field(default_factory=list)
    unchanged: int = 0


@dataclass
class ImportPlan:
    changes: dict[ImportFile, TableChanges]
    issues: list[Issue]
    notices: list[str]


def _add(changes: TableChanges, saved: Values | None, values: Values) -> uuid.UUID:
    """File ``values`` under new, updated or unchanged; returns the record's ID."""
    record_id: uuid.UUID = saved["id"] if saved else uuid.uuid4()
    if saved is None:
        changes.new.append({"id": record_id, **values})
    elif any(saved[name] != value for name, value in values.items()):
        changes.updated.append({"id": record_id, **values})
    else:
        changes.unchanged += 1
    return record_id


async def _saved(session: AsyncSession, model: Entity, account: Account) -> list[Values]:
    table = model.__table__
    rows = await session.execute(select(table).where(table.c.account_id == account.id))
    return [dict(row) for row in rows.mappings()]


async def plan_import(session: AsyncSession, account: Account, parsed: ParsedImport) -> ImportPlan:
    """What importing ``parsed`` would change, and everything that prevents it."""
    customers = {c["external_ref"]: c for c in await _saved(session, Customer, account)}
    invoices = {i["invoice_number"]: i for i in await _saved(session, Invoice, account)}
    payments = await _saved(session, Payment, account)
    payments_by_ref = {p["external_ref"]: p for p in payments if p["external_ref"]}
    numbers_by_id = {i["id"]: number for number, i in invoices.items()}

    changes: dict[ImportFile, TableChanges] = {
        "customers": TableChanges(),
        "invoices": TableChanges(),
        "payments": TableChanges(),
    }
    issues = list(parsed.issues)
    # Rows refused for another reason must not also be reported as "not found" by the rows
    # that refer to them, so cross-checks run only once every row reads correctly.
    if issues:
        return ImportPlan(changes, issues, parsed.notices)

    customer_ids = {ref: c["id"] for ref, c in customers.items()}
    for customer in parsed.customers:
        customer_ids[customer.customer_ref] = _add(
            changes["customers"],
            customers.get(customer.customer_ref),
            {
                "external_ref": customer.customer_ref,
                "name": customer.name,
                "industry": customer.industry,
                "country": customer.country,
                "segment": customer.segment,
            },
        )

    # What each invoice's payments will add up to once this import is saved.
    paid: dict[str, int] = defaultdict(int)
    replaced = {p.payment_ref for p in parsed.payments}
    for saved in payments:
        if saved["external_ref"] not in replaced:
            paid[numbers_by_id[saved["invoice_id"]]] += saved["amount_cents"]
    for payment in parsed.payments:
        paid[payment.invoice_number] += payment.amount_cents

    # Invoices after the import, from the file or already saved: number -> (total, status).
    after = {n: (i["total_cents"], i["status"]) for n, i in invoices.items()}
    after |= {i.invoice_number: (i.total_cents, i.status) for i in parsed.invoices}

    def problem(number: str) -> str | None:
        total, status = after[number]
        if status == "void" and paid[number]:
            return f"Invoice {number} is void but has payments."
        if paid[number] > total:
            return f"The payments for invoice {number} add up to more than its total."
        return None

    def final_status(number: str) -> str:
        total, status = after[number]
        return "paid" if status == "open" and paid[number] == total else status

    reported: set[str] = set()
    invoice_ids = {number: i["id"] for number, i in invoices.items()}
    for invoice in parsed.invoices:
        number = invoice.invoice_number
        customer_id = customer_ids.get(invoice.customer_ref)
        if customer_id is None:
            issues.append(
                Issue(
                    "invoices",
                    f"There is no customer {invoice.customer_ref}. Add it to the customers file.",
                    invoice.row,
                    "customer_ref",
                )
            )
            continue
        message = problem(number)
        if message:
            reported.add(number)
            issues.append(Issue("invoices", message, invoice.row, "total"))
        invoice_ids[number] = _add(
            changes["invoices"],
            invoices.get(number),
            {
                "invoice_number": number,
                "customer_id": customer_id,
                "issue_date": invoice.issue_date,
                "due_date": invoice.due_date,
                "currency": account.currency,
                "subtotal_cents": invoice.total_cents - invoice.tax_cents,
                "tax_cents": invoice.tax_cents,
                "total_cents": invoice.total_cents,
                "status": final_status(number),
            },
        )

    in_file = {i.invoice_number for i in parsed.invoices}
    settled: set[str] = set()
    for payment in parsed.payments:
        number = payment.invoice_number
        if number not in after:
            issues.append(
                Issue(
                    "payments",
                    f"There is no invoice {number}. Add it to the invoices file.",
                    payment.row,
                    "invoice_number",
                )
            )
            continue
        message = problem(number)
        if message and number not in reported:
            reported.add(number)
            issues.append(Issue("payments", message, payment.row, "amount"))
        if number not in invoice_ids:
            continue  # Its invoice row was refused above.
        _add(
            changes["payments"],
            payments_by_ref.get(payment.payment_ref),
            {
                "external_ref": payment.payment_ref,
                "invoice_id": invoice_ids[number],
                "amount_cents": payment.amount_cents,
                "paid_on": payment.paid_on,
                "method": payment.method,
            },
        )
        # A payment can settle an invoice that is saved but not in the invoices file.
        if number not in in_file and final_status(number) != after[number][1]:
            settled.add(number)
    changes["invoices"].updated.extend(
        {"id": invoice_ids[number], "status": "paid"} for number in sorted(settled)
    )

    saved_counts = {
        "customers": len(customers),
        "invoices": len(invoices),
        "payments": len(payments),
    }
    for file, table in changes.items():
        if saved_counts[file] + len(table.new) > MAX_RECORDS_PER_TABLE:
            issues.append(
                Issue(file, f"A company can hold {MAX_RECORDS_PER_TABLE:,} {file} at most.")
            )

    notices = list(parsed.notices)
    touched = in_file | {p.invoice_number for p in parsed.payments}
    unexplained = sum(
        1 for n in touched if n in after and after[n][1] == "paid" and paid[n] < after[n][0]
    )
    if unexplained:
        notices.append(
            f"{unexplained:,} paid invoice{'s have' if unexplained > 1 else ' has'} no payments "
            "for the full amount. Collected cash counts only the payments you import."
        )
    return ImportPlan(changes, issues, notices)


async def save_import(session: AsyncSession, account: Account, plan: ImportPlan) -> None:
    """Write the plan in the caller's transaction. Only valid for a plan without issues."""
    assert not plan.issues
    now = datetime.now(UTC)
    defaults: dict[ImportFile, Values] = {
        # Orvian has no use for customer emails, so the import does not take them.
        "customers": {"email": ""},
        "invoices": {},
        "payments": {},
    }
    models: tuple[tuple[ImportFile, Entity], ...] = (
        ("customers", Customer),
        ("invoices", Invoice),
        ("payments", Payment),
    )
    for file, model in models:
        changes = plan.changes[file]
        if changes.new:
            common = {"account_id": account.id, "created_at": now, **defaults[file]}
            await session.execute(insert(model), [common | values for values in changes.new])
        # Rows that set the same columns go to the database as one batch.
        by_columns: dict[tuple[str, ...], list[Values]] = defaultdict(list)
        for values in changes.updated:
            by_columns[tuple(values)].append(values)
        for batch in by_columns.values():
            await session.execute(update(model), batch)


def counts(plan: ImportPlan) -> dict[ImportFile, Counter[str]]:
    return {
        file: Counter(new=len(c.new), updated=len(c.updated), unchanged=c.unchanged)
        for file, c in plan.changes.items()
    }
