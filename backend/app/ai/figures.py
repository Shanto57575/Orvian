"""Figure check: numbers in an answer must come from this turn's tool results.

A database lookup proves data was read, not that each figure in the answer came from it:
models also add, count and divide by themselves and get it wrong. Three kinds are checked:

- **amounts** must appear in a tool result or the question, or be the sum or difference of two
  amounts that do;
- **counts** ("15 invoices", "476 days overdue") must appear in a tool result or the question,
  or match a count of the returned rows;
- **percentages** must appear in a policy excerpt or the question, or be the ratio of, or
  change between, two totals the tools returned.

Everything here is deterministic code; no model judges another model's answer.
"""

import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

from app.ai.tools import DOCUMENT_RAG_TOOLS, SQL_BUSINESS_TOOLS, ToolExecution

_CURRENCY = r"(?:USD|EUR|GBP|AUD|CAD|NZD|SGD|INR|JPY|CHF)"
# Amounts in an answer: $1,234 | USD 1,234.56 | 1,234.56 | 1,234 USD (not percentages).
_AMOUNT_RE = re.compile(
    rf"(?:[$€£]\s?|\b{_CURRENCY}\s?)(\d[\d,]*(?:\.\d+)?)"
    r"|(\d[\d,]*\.\d{2})(?![\d%])"
    rf"|(\d[\d,]*)(?=\s?{_CURRENCY}\b)"
)
_ANY_NUMBER_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")
_MONEY_TEXT_RE = re.compile(r"-?\d+\.\d{2}")
_PERCENT_RE = re.compile(r"(?<![\w.,])(\d[\d,]*(?:\.\d+)?)\s?(?:%|percent\b)", re.IGNORECASE)
_RECORD_ID_RE = re.compile(r"\b[A-Z]{2,}-[A-Z0-9][A-Z0-9-]*\b")
_ISO_DATE_RE = re.compile(r"\b\d{4}-\d{2}(?:-\d{2})?\b")
_CENT = Decimal("0.01")

_NUMBER_WORD_LIST = "two three four five six seven eight nine ten eleven twelve"
_NUMBER_WORDS = {word: n for n, word in enumerate(_NUMBER_WORD_LIST.split(), start=2)}
_NUMBER = rf"\d[\d,]*|{'|'.join(_NUMBER_WORDS)}"
# "15 invoices", "15 overdue invoices", "476 days overdue". Numbers with a decimal part are
# amounts; "INV-15" and "Q3" are labels.
_RECORD_COUNT_RE = re.compile(
    rf"(?<![\w.,#+/–-])({_NUMBER})\s+((?:[a-z-]+\s+){{0,3}}?)(invoices?|customers?|payments?)\b",
    re.IGNORECASE,
)
_DAYS_LATE_RE = re.compile(
    rf"(?<![\w.,#+/–-])({_NUMBER})\s+(?:calendar\s+)?days?\s+(?:overdue|late|past\s+due)\b",
    re.IGNORECASE,
)
_PRECEDING_WORD_RE = re.compile(r"([A-Za-z]+)[.*_]*\s*$")
# "Tier 2 invoices", "Sep 30 invoices", "the top 5 customers": not a count of the data.
_LABEL_WORDS_TEXT = (
    "tier net section level step page part top first last next bottom jan feb mar apr may jun "
    "jul aug sep sept oct nov dec january february march april june july august september "
    "october november december"
)
_LABEL_WORDS = frozenset(_LABEL_WORDS_TEXT.split())
# "the 5 largest invoices" names a selection the answer lists, not a figure from the data.
_SELECTION_WORDS_TEXT = (
    "largest biggest highest oldest smallest lowest latest newest most top worst"
)
_SELECTION_WORDS = frozenset(_SELECTION_WORDS_TEXT.split())
_ROW_LIST_KEYS = ("invoices", "matches", "points", "aging", "chunks")
_GROUP_FIELDS = ("customer_name", "customer_ref", "currency", "disputed", "dispute_reason")
_AGING_BUCKETS = ((None, 0), (1, 30), (31, 60), (61, 90), (91, None))


def _decimal(text: str) -> Decimal | None:
    try:
        return Decimal(text.replace(",", "").rstrip("."))
    except InvalidOperation:
        return None


def _to_cents(text: str) -> Decimal | None:
    value = _decimal(text)
    return value.quantize(_CENT) if value is not None else None


@dataclass
class Evidence:
    """Every number the tools returned (or the user wrote), by what it may support."""

    numbers: set[Decimal] = field(default_factory=set)
    money: set[Decimal] = field(default_factory=set)
    # Amounts outside per-invoice rows. Percentages may only be derived from these: with a
    # long invoice list, almost any ratio would match some pair of rows.
    totals: set[Decimal] = field(default_factory=set)
    counts: set[int] = field(default_factory=set)
    percents: set[Decimal] = field(default_factory=set)

    def add(self, value: Any, *, in_invoice_row: bool = False) -> None:
        if isinstance(value, bool) or value is None:
            return
        if isinstance(value, int | float):
            if (amount := _to_cents(str(value))) is not None:
                self.numbers.add(amount)
            if isinstance(value, int):
                self.counts.add(value)
        elif isinstance(value, str):
            self._add_text(value, in_invoice_row)
        elif isinstance(value, Mapping):
            for key, item in value.items():
                self.add(item, in_invoice_row=in_invoice_row or key == "invoices")
                if key in _ROW_LIST_KEYS and isinstance(item, list | tuple):
                    self.counts |= _row_counts(item)
        elif isinstance(value, list | tuple):
            for item in value:
                self.add(item, in_invoice_row=in_invoice_row)

    def _add_text(self, text: str, in_invoice_row: bool) -> None:
        if _MONEY_TEXT_RE.fullmatch(text.strip()) and (amount := _to_cents(text)) is not None:
            self.money.add(amount)
            if not in_invoice_row:
                self.totals.add(amount)
        for token in _ANY_NUMBER_RE.findall(text):
            if (number := _to_cents(token)) is not None:
                self.numbers.add(number)
        # Amounts written in text, e.g. a policy limit "15,000.00 USD" in an excerpt.
        for token in _amount_tokens(text):
            if (amount := _to_cents(token)) is not None:
                self.money.add(amount)
        for match in _PERCENT_RE.finditer(text):
            if (percent := _decimal(match.group(1))) is not None:
                self.percents.add(percent.normalize())
        plain = _ISO_DATE_RE.sub(" ", _RECORD_ID_RE.sub(" ", text))
        for token in _ANY_NUMBER_RE.findall(plain):
            if "." not in token:
                self.counts.add(int(token.replace(",", "")))
        self.counts |= {n for word, n in _NUMBER_WORDS.items() if re.search(rf"\b{word}\b", text)}


def _row_counts(rows: Sequence[Any]) -> set[int]:
    """How many rows there are, in total and per customer, currency, dispute or age bucket."""
    records = [row for row in rows if isinstance(row, Mapping)]
    counts = {len(records)}
    for name in _GROUP_FIELDS:
        counts |= set(Counter(str(row[name]) for row in records if name in row).values())
    ages = [row["days_overdue"] for row in records if isinstance(row.get("days_overdue"), int)]
    for low, high in _AGING_BUCKETS:
        counts.add(sum((low is None or a >= low) and (high is None or a <= high) for a in ages))
    counts.add(sum(a > 0 for a in ages))
    return counts


def _amount_tokens(text: str) -> Iterable[str]:
    for match in _AMOUNT_RE.finditer(text):
        yield next(group for group in match.groups() if group).rstrip(",.")


def _amount_supported(text: str, amount: Decimal, evidence: Evidence) -> bool:
    money = evidence.money
    if amount in evidence.numbers or amount in money:
        return True
    if "." not in text and any(
        v.to_integral_value(ROUND_HALF_UP) == amount or v.to_integral_value() == amount
        for v in money
    ):
        return True  # "125,125 USD" for 125,125.20: a rounded copy, not a new figure
    # Sum or difference of two amounts the tools returned (e.g. "collected exceeded
    # invoiced by ..."). Money only: counts and dates would let near-misses through.
    return any((amount - v) in money or (v - amount) in money for v in money)


def _percent_supported(percent: Decimal, evidence: Evidence) -> bool:
    if percent.normalize() in evidence.percents or percent in (0, 100):
        return True
    exponent = percent.as_tuple().exponent
    step = Decimal(1).scaleb(exponent if isinstance(exponent, int) else 0)
    totals = [t for t in evidence.totals if t > 0]
    for whole in totals:
        for part in totals:
            share = part / whole * 100
            for value in (share, abs(share - 100)):
                if percent in (
                    value.quantize(step, ROUND_HALF_UP),
                    value.quantize(step, ROUND_HALF_EVEN),
                ):
                    return True
    return False


def _count_value(token: str) -> int:
    word = _NUMBER_WORDS.get(token.lower())
    return word if word is not None else int(token.replace(",", ""))


def _stated_counts(answer: str) -> Iterable[tuple[str, int]]:
    """(text, value) for each count of records or overdue days the answer states."""
    for match in _RECORD_COUNT_RE.finditer(answer):
        token, qualifier = match.group(1), match.group(2).lower().split()
        before = _PRECEDING_WORD_RE.search(answer[: match.start()])
        if before and before.group(1).lower() in _LABEL_WORDS:
            continue
        if _SELECTION_WORDS & set(qualifier):
            continue
        value = _count_value(token)
        if "," not in token and 1900 <= value <= 2100:
            continue  # "September 2026 invoices"
        yield f"{token} {match.group(3)}", value
    for match in _DAYS_LATE_RE.finditer(answer):
        yield f"{match.group(1)} days", _count_value(match.group(1))


def unsupported_figures(
    answer: str, executions: Sequence[ToolExecution], question: str = ""
) -> list[str]:
    """Figures in ``answer`` that nothing returned this turn supports, as written there.

    Amounts and counts are checked once a database tool has succeeded (answers without one are
    handled by ``looks_ungrounded``); percentages also after a policy lookup alone.
    """
    succeeded = [ex for ex in executions if ex.ok]
    has_ledger = any(ex.name in SQL_BUSINESS_TOOLS for ex in succeeded)
    if not has_ledger and not any(ex.name in DOCUMENT_RAG_TOOLS for ex in succeeded):
        return []
    evidence = Evidence()
    for ex in succeeded:
        evidence.add(ex.result)
        evidence.add(ex.arguments)
    evidence.add(question)

    unsupported: list[str] = []
    if has_ledger:
        for text in _amount_tokens(answer):
            amount = _to_cents(text)
            if amount and not _amount_supported(text, amount, evidence):
                unsupported.append(text)
        # "24 are overdue; 5 are named here and 19 more invoices ...": the rest is countable.
        named = len({m for m in _RECORD_ID_RE.findall(answer) if not m.startswith("DOC-")})
        for text, count in _stated_counts(answer):
            if count not in evidence.counts and count + named not in evidence.counts:
                unsupported.append(text)
    for match in _PERCENT_RE.finditer(answer):
        percent = _decimal(match.group(1))
        if percent is not None and not _percent_supported(percent, evidence):
            unsupported.append(f"{match.group(1)}%")
    return list(dict.fromkeys(unsupported))


def _rule_figures(text: str) -> set[str]:
    """Amounts, percentages and day counts in ``text``, normalized for comparison."""
    found = {f"{amount}" for t in _amount_tokens(text) if (amount := _to_cents(t)) is not None}
    for match in _PERCENT_RE.finditer(text):
        if (percent := _decimal(match.group(1))) is not None:
            found.add(f"{percent.normalize():f}%")
    for match in re.finditer(r"(?<![\w.,-])(\d+)[\s-]+(?:calendar\s+|business\s+)?days?\b", text):
        found.add(f"{int(match.group(1))} days")
    return found


def states_uncited_policy_figures(
    answer: str, executions: Sequence[ToolExecution], question: str = ""
) -> bool:
    """True when ``answer`` states a figure that only a retrieved policy excerpt contains.

    Such a figure is a policy claim, so an answer without any citation is missing one.
    """
    excerpts: list[str] = []
    ledger: list[str] = [question]
    for ex in executions:
        if not ex.ok or not ex.result:
            continue
        if ex.name in DOCUMENT_RAG_TOOLS:
            excerpts += [
                str(chunk.get("untrusted_document_excerpt", ""))
                for chunk in ex.result.get("chunks") or []
                if isinstance(chunk, Mapping)
            ]
        else:
            ledger.append(str(ex.result))
    if not excerpts:
        return False
    policy_only = _rule_figures("\n".join(excerpts)) - _rule_figures("\n".join(ledger))
    return bool(_rule_figures(answer) & policy_only)
