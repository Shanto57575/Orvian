"""Read customers, invoices and payments from CSV text into validated rows.

Pure parsing: nothing here touches the database. Every problem is reported with its file,
spreadsheet row and column, so a person can fix it; nothing is guessed. Dates must be
YYYY-MM-DD because 03/04/2026 means different days in different countries.
"""

import csv
import io
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from typing import Literal

from app.db.models import INVOICE_STATUSES, PAYMENT_METHODS

ImportFile = Literal["customers", "invoices", "payments"]

MAX_FILE_BYTES = 1_000_000
MAX_ROWS = 10_000
MAX_AMOUNT_CENTS = 10**12

_REF_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]*")
_AMOUNT_RE = re.compile(r"(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d{1,2})?")
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

# File -> column -> whether it is required.
COLUMNS: dict[ImportFile, dict[str, bool]] = {
    "customers": {
        "customer_ref": True,
        "name": True,
        "industry": False,
        "country": False,
        "segment": False,
    },
    "invoices": {
        "invoice_number": True,
        "customer_ref": True,
        "issue_date": True,
        "due_date": True,
        "total": True,
        "tax": False,
        "status": False,
        "currency": False,
    },
    "payments": {
        "payment_ref": True,
        "invoice_number": True,
        "amount": True,
        "paid_on": True,
        "method": True,
        "currency": False,
    },
}


@dataclass(frozen=True)
class CustomerRow:
    row: int
    customer_ref: str
    name: str
    industry: str
    country: str
    segment: str


@dataclass(frozen=True)
class InvoiceRow:
    row: int
    invoice_number: str
    customer_ref: str
    issue_date: date
    due_date: date
    total_cents: int
    tax_cents: int
    status: str


@dataclass(frozen=True)
class PaymentRow:
    row: int
    payment_ref: str
    invoice_number: str
    amount_cents: int
    paid_on: date
    method: str


@dataclass(frozen=True)
class Issue:
    """One problem that stops the import. ``row`` is the spreadsheet row (the header is 1)."""

    file: ImportFile
    message: str
    row: int | None = None
    column: str | None = None


@dataclass
class ParsedImport:
    customers: list[CustomerRow] = field(default_factory=list)
    invoices: list[InvoiceRow] = field(default_factory=list)
    payments: list[PaymentRow] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)
    notices: list[str] = field(default_factory=list)


class _CellError(ValueError):
    pass


class _Record:
    """One CSV row. Converting a bad cell records an issue instead of raising."""

    def __init__(self, file: ImportFile, row: int, cells: dict[str, str]) -> None:
        self.file: ImportFile = file
        self.row = row
        self._cells = cells
        self.issues: list[Issue] = []

    def fail(self, message: str, column: str | None = None) -> None:
        self.issues.append(Issue(self.file, message, self.row, column))

    def get[T](self, column: str, convert: Callable[[str], T], default: T) -> T:
        text = self._cells.get(column, "").strip()
        if not text:
            if COLUMNS[self.file][column]:
                self.fail("This cell is empty.", column)
            return default
        try:
            return convert(text)
        except _CellError as exc:
            self.fail(str(exc), column)
            return default


def _text(max_chars: int) -> Callable[[str], str]:
    def convert(text: str) -> str:
        line = " ".join(text.split())
        if len(line) > max_chars:
            raise _CellError(f"Use at most {max_chars} characters.")
        return line

    return convert


def _ref(max_chars: int) -> Callable[[str], str]:
    def convert(text: str) -> str:
        if len(text) > max_chars or not _REF_RE.fullmatch(text):
            raise _CellError(
                f"Use letters, digits and - _ . / only, without spaces, up to {max_chars} "
                "characters."
            )
        return text

    return convert


def _customer_ref(text: str) -> str:
    # The AI tools look customers up in capitals, so "c-7" and "C-7" are the same customer.
    return _ref(32)(text).upper()


def _day(text: str) -> date:
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        raise _CellError("Write the date as YYYY-MM-DD, for example 2026-03-31.")
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise _CellError("This date does not exist.") from exc


def _cents(text: str) -> int:
    if not _AMOUNT_RE.fullmatch(text):
        raise _CellError("Write the amount as a plain number, for example 1250.00.")
    whole, _, fraction = text.replace(",", "").partition(".")
    cents = int(whole) * 100 + int(fraction.ljust(2, "0"))
    if cents > MAX_AMOUNT_CENTS:
        raise _CellError("This amount is too large.")
    return cents


def _country(text: str) -> str:
    if not re.fullmatch(r"[A-Za-z]{2}", text):
        raise _CellError("Use a two-letter country code, for example US.")
    return text.upper()


def _choice(options: tuple[str, ...]) -> Callable[[str], str]:
    def convert(text: str) -> str:
        value = re.sub(r"[\s-]+", "_", text.lower())
        if value not in options:
            raise _CellError(f"Use one of: {', '.join(options)}.")
        return value

    return convert


def _check_currency(record: _Record, currency: str) -> None:
    def same(text: str) -> str:
        if text.upper() != currency:
            raise _CellError(f"Your company uses {currency}. Other currencies are not supported.")
        return currency

    record.get("currency", same, currency)


def _customer(record: _Record, _currency: str) -> CustomerRow:
    return CustomerRow(
        row=record.row,
        customer_ref=record.get("customer_ref", _customer_ref, ""),
        name=record.get("name", _text(200), ""),
        industry=record.get("industry", _text(100), ""),
        country=record.get("country", _country, ""),
        segment=record.get("segment", _text(20), ""),
    )


def _invoice(record: _Record, currency: str) -> InvoiceRow:
    _check_currency(record, currency)
    invoice = InvoiceRow(
        row=record.row,
        invoice_number=record.get("invoice_number", _ref(32), ""),
        customer_ref=record.get("customer_ref", _customer_ref, ""),
        issue_date=record.get("issue_date", _day, date.min),
        due_date=record.get("due_date", _day, date.max),
        total_cents=record.get("total", _cents, 0),
        tax_cents=record.get("tax", _cents, 0),
        status=record.get("status", _choice(INVOICE_STATUSES), "open"),
    )
    if not record.issues:
        if invoice.due_date < invoice.issue_date:
            record.fail("The due date is before the issue date.", "due_date")
        if invoice.tax_cents > invoice.total_cents:
            record.fail("The tax is more than the total. The total must include tax.", "tax")
    return invoice


def _payment(record: _Record, currency: str) -> PaymentRow:
    _check_currency(record, currency)
    payment = PaymentRow(
        row=record.row,
        payment_ref=record.get("payment_ref", _ref(64), ""),
        invoice_number=record.get("invoice_number", _ref(32), ""),
        amount_cents=record.get("amount", _cents, 0),
        paid_on=record.get("paid_on", _day, date.min),
        method=record.get("method", _choice(PAYMENT_METHODS), ""),
    )
    if not record.issues and payment.amount_cents == 0:
        record.fail("The amount must be more than zero.", "amount")
    return payment


def _records(raw: bytes, file: ImportFile, parsed: ParsedImport) -> list[_Record]:
    """Decode the file and match its columns; reports problems with the file as a whole."""

    def refuse(message: str) -> list[_Record]:
        parsed.issues.append(Issue(file, message))
        return []

    if len(raw) > MAX_FILE_BYTES:
        return refuse(f"The file must be at most {MAX_FILE_BYTES // 1_000_000} MB.")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return refuse("Save the file as “CSV UTF-8” and choose it again.")
    if _CONTROL_CHARS_RE.search(text):
        return refuse("This is not a CSV file. Save the sheet as “CSV UTF-8”.")

    first_line = text.split("\n", 1)[0]
    # Excel separates with semicolons where the comma is the decimal sign.
    delimiter = ";" if ";" in first_line and "," not in first_line else ","
    try:
        table = list(csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True))
    except csv.Error:
        return refuse("The file could not be read. Check for an unclosed quotation mark.")

    header = [re.sub(r"[\s-]+", "_", name.strip().lower()) for name in table[0]] if table else []
    known = COLUMNS[file]
    missing = [name for name, required in known.items() if required and name not in header]
    if missing:
        return refuse(f"Missing columns: {', '.join(missing)}. The first row must name them.")
    if any(header.count(name) > 1 for name in known):
        return refuse("A column appears twice. Keep one of each.")
    rows = [
        (number, cells)
        for number, cells in enumerate(table[1:], start=2)
        if any(cell.strip() for cell in cells)
    ]
    if not rows:
        return refuse("The file has no rows below the header.")
    if len(rows) > MAX_ROWS:
        return refuse(f"Import at most {MAX_ROWS:,} rows at a time. Split the file.")

    ignored = [name for name in header if name and name not in known]
    if ignored:
        listed = ", ".join(name[:40] for name in ignored[:10])
        parsed.notices.append(f"Columns in {file} that are not imported: {listed}.")

    records = []
    for number, cells in rows:
        record = _Record(file, number, dict(zip(header, cells, strict=False)))
        if any(cell.strip() for cell in cells[len(header) :]):
            record.fail("This row has more cells than the header. Put quotes around commas.")
        records.append(record)
    return records


def _parse[T](
    raw: bytes | None,
    file: ImportFile,
    parsed: ParsedImport,
    build: Callable[[_Record, str], T],
    key: Callable[[T], str],
    currency: str,
) -> list[T]:
    if raw is None:
        return []
    key_column = next(iter(COLUMNS[file]))
    rows: list[T] = []
    first_seen: dict[str, int] = {}
    for record in _records(raw, file, parsed):
        item = build(record, currency)
        name = key(item)
        if name and name in first_seen:
            record.fail(f"Row {first_seen[name]} already uses {name}.", key_column)
        first_seen.setdefault(name, record.row)
        parsed.issues.extend(record.issues)
        if not record.issues:
            rows.append(item)
    return rows


def parse_import(
    *, customers: bytes | None, invoices: bytes | None, payments: bytes | None, currency: str
) -> ParsedImport:
    parsed = ParsedImport()
    parsed.customers = _parse(
        customers, "customers", parsed, _customer, lambda c: c.customer_ref, currency
    )
    parsed.invoices = _parse(
        invoices, "invoices", parsed, _invoice, lambda i: i.invoice_number, currency
    )
    parsed.payments = _parse(
        payments, "payments", parsed, _payment, lambda p: p.payment_ref, currency
    )
    return parsed
