"""Bounded tool-calling loop: LLM proposes tool calls, we validate and execute them.

Guarantees:
- At most ``max_iterations`` model calls, ``max_tool_calls`` tool executions, and
  ``max_input_tokens`` cumulative input tokens per request.
- Tools run sequentially on one read-only session (AsyncSession is not concurrency-safe).
- Any final answer stating account-specific monetary figures or invoice/customer IDs without
  a supporting tool result is withheld as ungrounded.
- Citations are verified against chunks actually retrieved during the turn; hallucinated
  citation tags (`[DOC-FAKE#C99]`) are stripped from the final answer and never returned.
"""

import json
import logging
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Literal

from app.ai.llm import ChatMessage, LLMClient, LLMResponse
from app.ai.pricing import chat_cost_usd
from app.ai.prompts import build_system_prompt
from app.ai.streaming import AnswerStream, ChatEventSink
from app.ai.tools import (
    DOCUMENT_RAG_TOOLS,
    SQL_BUSINESS_TOOLS,
    TOOLS,
    ToolExecution,
    ToolSpec,
    execute_tool,
)
from app.business.service import BusinessDataService
from app.documents.service import DocumentRetrievalService
from app.schemas.chat import DocumentCitation

ChatStatus = Literal["ok", "no_data", "limit_reached", "ungrounded"]

LIMIT_REACHED_ANSWER = (
    "I couldn't complete this request within the allowed number of data lookups. "
    "Please ask a narrower question (for example, one customer or one time period)."
)
logger = logging.getLogger(__name__)

UNGROUNDED_ANSWER = (
    "I couldn't verify an answer against your business data, so I'm not going to guess. "
    "Please rephrase the question, for example by naming a time period or customer."
)
EMPTY_ANSWER = "I wasn't able to produce an answer. Please try rephrasing your question."
NO_ACCOUNT_ANSWER = (
    "No business data is linked to your account yet, so there is nothing to analyze."
)

# Money-like figures: 1,234.56 | $120 | USD 120 | 120 USD
_MONEY_PATTERN = re.compile(
    r"(\d[\d,]*\.\d{2}\b)|([$€£]\s?\d)|(\b[A-Z]{3}\s?\d)|(\d[\d,]*\s?(USD|EUR|GBP)\b)"
)
_NUMERIC_TOKEN_RE = re.compile(r"\b\d[\d,]*(?:\.\d{2})?\b")
_RECORD_ID_RE = re.compile(r"\b(?:INV-[A-Z0-9-]+|CUST-\d{4})\b")
_CITATION_TAG_RE = re.compile(r"\[(DOC-[A-Z0-9-]+#C\d{2,3})\]")
CITATION_TAG_RE = _CITATION_TAG_RE
# Several IDs in one pair of brackets, e.g. "[DOC-A#C01, DOC-A#C03]".
_CITATION_ID = r"DOC-[A-Z0-9-]+#C\d{2,3}"
CITATION_GROUP_RE = re.compile(rf"\[({_CITATION_ID}(?:\s*[,;]\s*{_CITATION_ID})+)\]")


def split_citation_groups(text: str) -> str:
    """Rewrite grouped tags as one tag per ID, so each is verified on its own."""
    return CITATION_GROUP_RE.sub(
        lambda m: "".join(f"[{cid}]" for cid in re.split(r"\s*[,;]\s*", m.group(1))),
        text,
    )


# Conversation memory: the last few turns resolve follow-ups ("summarize that"). They are
# context only; figures must still come from tools in the current turn (see the prompt and
# ``looks_ungrounded``). Older turns are dropped and long answers are cut to bound tokens.
MAX_HISTORY_MESSAGES = 6
MAX_HISTORY_CHARS = 1500


@dataclass
class ChatOutcome:
    answer: str
    status: ChatStatus
    tool_calls: list[ToolExecution] = field(default_factory=list)
    citations: list[DocumentCitation] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0
    # Provider/model that produced the final model response (after any fallback).
    provider: str | None = None
    model: str | None = None
    # Paid-plan list-price estimate of all chat calls in this turn (even on a free tier).
    llm_cost_usd: float = 0.0
    # False when a model that answered is missing from the price table: the estimate is
    # then incomplete and must not be shown as a (misleadingly low) figure.
    cost_complete: bool = True


def record_usage(outcome: ChatOutcome, response: LLMResponse) -> None:
    """Accumulate tokens, provider/model and estimated cost from one model response."""
    outcome.input_tokens += response.input_tokens
    outcome.output_tokens += response.output_tokens
    if response.provider is not None:
        outcome.provider = response.provider
    if response.model is not None:
        outcome.model = response.model
        cost = chat_cost_usd(response.model, response.input_tokens, response.output_tokens)
        if cost is None:
            outcome.cost_complete = False
        else:
            outcome.llm_cost_usd += cost


def _assistant_tool_message(
    content: str | None,
    calls: Sequence[tuple[str, str, str]],
    provider_message: object | None = None,
) -> ChatMessage:
    message: ChatMessage = {
        "role": "assistant",
        "content": content,
        "tool_calls": [
            {"id": cid, "type": "function", "function": {"name": name, "arguments": args}}
            for cid, name, args in calls
        ],
    }
    if provider_message is not None:
        message["provider_message"] = provider_message
    return message


def assistant_message_for(response: LLMResponse) -> ChatMessage:
    """The assistant turn (with tool calls) to append before executing those tools."""
    return _assistant_tool_message(
        response.content,
        [(c.id, c.name, c.arguments) for c in response.tool_calls],
        response.provider_message,
    )


def _collect_retrieved_chunks(
    executions: Sequence[ToolExecution],
) -> dict[str, DocumentCitation]:
    """Gather all chunks returned by successful search_policy_documents executions."""
    by_id: dict[str, DocumentCitation] = {}
    for ex in executions:
        if not ex.ok or ex.name not in DOCUMENT_RAG_TOOLS or not ex.result:
            continue
        raw_chunks = ex.result.get("chunks")
        if not isinstance(raw_chunks, list):
            continue
        for item in raw_chunks:
            if not isinstance(item, dict):
                continue
            cid = str(item.get("citation_id", ""))
            if not cid or cid in by_id:
                continue
            eff_raw = item.get("effective_date")
            eff_date = (
                date.fromisoformat(eff_raw)
                if isinstance(eff_raw, str)
                else eff_raw
                if isinstance(eff_raw, date)
                else date(2026, 1, 1)
            )
            by_id[cid] = DocumentCitation(
                citation_id=cid,
                doc_key=str(item.get("doc_key", "")),
                document_title=str(item.get("document_title", "")),
                category=str(item.get("category", "")),
                version=str(item.get("version", "")),
                effective_date=eff_date,
                section_title=str(item.get("section_title", "")),
                page_number=int(item.get("page_number", 1)),
                similarity_score=float(item.get("similarity_score", 0.0)),
                excerpt=str(item.get("untrusted_document_excerpt", "")),
            )
    return by_id


def retrieved_citation_ids(executions: Sequence[ToolExecution]) -> set[str]:
    """Citation IDs of every excerpt actually retrieved this turn."""
    return set(_collect_retrieved_chunks(executions))


def verify_and_extract_citations(
    answer: str, executions: Sequence[ToolExecution]
) -> tuple[str, list[DocumentCitation]]:
    """Strip unverified `[DOC-...#C..]` tags and return verified DocumentCitation items."""
    available = _collect_retrieved_chunks(executions)
    cited_ids_in_order: list[str] = []
    answer = split_citation_groups(answer)

    for match in _CITATION_TAG_RE.finditer(answer):
        cid = match.group(1)
        if cid in available and cid not in cited_ids_in_order:
            cited_ids_in_order.append(cid)

    def _replace_tag(m: re.Match[str]) -> str:
        cid = m.group(1)
        return m.group(0) if cid in available else ""

    cleaned_answer = _CITATION_TAG_RE.sub(_replace_tag, answer)
    # Clean up any double spaces created by stripping invalid citation tags
    cleaned_answer = re.sub(r"  +", " ", cleaned_answer).strip()

    citations = [available[cid] for cid in cited_ids_in_order] if cited_ids_in_order else []

    return cleaned_answer, citations


def looks_ungrounded(answer: str, executions: Sequence[ToolExecution], question: str = "") -> bool:
    """True when the answer states money figures or record IDs without supporting tool data.

    An amount the user wrote in ``question`` (e.g. "a 10,000 USD refund") may be repeated: it
    is the user's own figure, not one the model invented.
    """
    sql_ok = any(ex.ok and ex.name in SQL_BUSINESS_TOOLS for ex in executions)
    if sql_ok:
        return False

    doc_chunks = _collect_retrieved_chunks(executions)
    has_money = bool(_MONEY_PATTERN.search(answer))
    has_record_id = bool(_RECORD_ID_RE.search(answer))

    if not doc_chunks:
        return has_money

    # Only document tools ran (no SQL tools). Reject if the answer invents invoice/customer IDs
    # or monetary numbers that do not appear anywhere in the retrieved policy chunks.
    combined_excerpts = " ".join(c.excerpt for c in doc_chunks.values())
    if has_record_id:
        for rec_id in _RECORD_ID_RE.findall(answer):
            if rec_id not in combined_excerpts:
                return True

    if has_money:
        excerpt_numbers = {
            n.replace(",", "") for n in _NUMERIC_TOKEN_RE.findall(f"{combined_excerpts} {question}")
        }
        # Find numbers adjacent to currency/money markers in the answer
        for m in _MONEY_PATTERN.finditer(answer):
            matched_text = m.group(0)
            for num in _NUMERIC_TOKEN_RE.findall(matched_text):
                normalized_num = num.replace(",", "")
                # Allow either exact match or integer equivalent (e.g. 10000 vs 10000.00)
                stripped_cents = (
                    normalized_num[:-3] if normalized_num.endswith(".00") else normalized_num
                )
                if (
                    normalized_num not in excerpt_numbers
                    and f"{normalized_num}.00" not in excerpt_numbers
                    and stripped_cents not in excerpt_numbers
                ):
                    return True

    return False


# --- figure check -----------------------------------------------------------------------
# A database lookup proves data was read, not that each amount in the answer came from it:
# models also add up figures themselves and get them wrong. Every amount the answer states
# must appear in this turn's tool results (or the question), or be the sum or difference of
# two amounts that do. One rewrite is requested before the answer is withheld.

MAX_REVISIONS = 1
_CURRENCY = r"(?:USD|EUR|GBP|AUD|CAD|NZD|SGD|INR|JPY|CHF)"
# Amounts in an answer: $1,234 | USD 1,234.56 | 1,234.56 | 1,234 USD (not percentages).
_ANSWER_AMOUNT_RE = re.compile(
    rf"(?:[$€£]\s?|\b{_CURRENCY}\s?)(\d[\d,]*(?:\.\d+)?)"
    r"|(\d[\d,]*\.\d{2})(?![\d%])"
    rf"|(\d[\d,]*)(?=\s?{_CURRENCY}\b)"
)
_ANY_NUMBER_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")
_MONEY_TEXT_RE = re.compile(r"-?\d+\.\d{2}")
_CENT = Decimal("0.01")

REVISION_REQUEST = (
    "Verification check (automated, not the user): your answer states these amounts, which "
    "do not appear in any tool result: {figures}. Rewrite the whole answer using only "
    "amounts copied from tool results (totals, counts, aging buckets, invoice rows). Do not "
    "add up or derive amounts yourself; call a tool if you need a total it did not return."
)


def _to_cents(text: str) -> Decimal | None:
    try:
        return Decimal(text.replace(",", "").rstrip(".")).quantize(_CENT)
    except InvalidOperation:
        return None


def _collect_numbers(value: Any, numbers: set[Decimal], money: set[Decimal]) -> None:
    """Every number in a tool result; ``money`` gets the exact two-decimal amounts."""
    if isinstance(value, bool) or value is None:
        return
    if isinstance(value, int | float):
        if (amount := _to_cents(str(value))) is not None:
            numbers.add(amount)
    elif isinstance(value, str):
        if _MONEY_TEXT_RE.fullmatch(value.strip()) and (amount := _to_cents(value)) is not None:
            money.add(amount)
        for token in _ANY_NUMBER_RE.findall(value):
            if (amount := _to_cents(token)) is not None:
                numbers.add(amount)
        # Amounts written in text, e.g. a policy limit "15,000.00 USD" in an excerpt.
        for match in _ANSWER_AMOUNT_RE.finditer(value):
            token = next(group for group in match.groups() if group).rstrip(",.")
            if (amount := _to_cents(token)) is not None:
                money.add(amount)
    elif isinstance(value, Mapping):
        for item in value.values():
            _collect_numbers(item, numbers, money)
    elif isinstance(value, list | tuple):
        for item in value:
            _collect_numbers(item, numbers, money)


def _amount_supported(
    text: str, amount: Decimal, numbers: set[Decimal], money: set[Decimal]
) -> bool:
    if amount in numbers or amount in money:
        return True
    if "." not in text and any(
        v.to_integral_value(ROUND_HALF_UP) == amount or v.to_integral_value() == amount
        for v in money
    ):
        return True  # "125,125 USD" for 125,125.20: a rounded copy, not a new figure
    # Sum or difference of two amounts the tools returned (e.g. "collected exceeded
    # invoiced by ..."). Money only: counts and dates would let near-misses through.
    return any((amount - v) in money or (v - amount) in money for v in money)


def unsupported_figures(
    answer: str, executions: Sequence[ToolExecution], question: str = ""
) -> list[str]:
    """Amounts in ``answer`` that no successful database lookup this turn supports.

    Only applies when a database tool succeeded; answers without one are handled by
    ``looks_ungrounded``.
    """
    if not any(ex.ok and ex.name in SQL_BUSINESS_TOOLS for ex in executions):
        return []
    numbers: set[Decimal] = set()
    money: set[Decimal] = set()
    for ex in executions:
        if ex.ok:
            _collect_numbers(ex.result, numbers, money)
            _collect_numbers(ex.arguments, numbers, money)
    _collect_numbers(question, numbers, money)
    unsupported: list[str] = []
    for match in _ANSWER_AMOUNT_RE.finditer(answer):
        text = next(group for group in match.groups() if group).rstrip(",.")
        amount = _to_cents(text)
        if amount is None or amount == 0:
            continue
        if not _amount_supported(text, amount, numbers, money) and text not in unsupported:
            unsupported.append(text)
    return unsupported


def revision_messages(response: LLMResponse, figures: Sequence[str]) -> list[ChatMessage]:
    """The rejected answer plus a request to rewrite it with tool figures only.

    The answer is replayed as the provider's own message when there is one, so the history
    only ever grows: Claude's thinking blocks are valid only in an unedited conversation.
    """
    rejected: ChatMessage = {"role": "assistant", "content": response.content or ""}
    if response.provider_message is not None:
        rejected["provider_message"] = response.provider_message
    return [
        rejected,
        {"role": "user", "content": REVISION_REQUEST.format(figures=", ".join(figures))},
    ]


def figures_to_revise(
    response: LLMResponse, executions: Sequence[ToolExecution], question: str, revisions: int
) -> list[str]:
    """Unsupported amounts in a final answer, if a rewrite may still be requested."""
    if revisions >= MAX_REVISIONS or response.tool_calls:
        return []
    answer, _ = verify_and_extract_citations((response.content or "").strip(), executions)
    figures = unsupported_figures(answer, executions, question)
    if figures:
        logger.info("chat.figures_unsupported count=%d revision=%d", len(figures), revisions + 1)
    return figures


def available_tool_specs(document_service: DocumentRetrievalService | None) -> list[ToolSpec]:
    """Allowlisted tools for this turn (document search only when a service is bound)."""
    return [
        spec
        for spec in TOOLS.values()
        if spec.name not in DOCUMENT_RAG_TOOLS or document_service is not None
    ]


def conversation_context(history: Sequence[Mapping[str, str]]) -> list[ChatMessage]:
    """The most recent earlier turns, trimmed, starting with a user turn."""
    recent = [
        {"role": turn["role"], "content": turn["content"]}
        for turn in history
        if turn.get("role") in ("user", "assistant") and turn.get("content")
    ][-MAX_HISTORY_MESSAGES:]
    while recent and recent[0]["role"] != "user":
        recent.pop(0)
    for turn in recent:
        if len(turn["content"]) > MAX_HISTORY_CHARS:
            turn["content"] = turn["content"][:MAX_HISTORY_CHARS].rstrip() + " …"
    return recent


def initial_messages(
    message: str, as_of: date, history: Sequence[Mapping[str, str]] = ()
) -> list[ChatMessage]:
    return [
        {"role": "system", "content": build_system_prompt(as_of)},
        *conversation_context(history),
        {"role": "user", "content": message},
    ]


async def complete_turn(
    llm: LLMClient,
    messages: Sequence[ChatMessage],
    tool_specs: Sequence[ToolSpec],
    stream: AnswerStream,
    executions: Sequence[ToolExecution],
) -> LLMResponse:
    """One model call, streaming its text only when the stream gate allows it."""
    sink = stream.text_sink(executions)
    if sink is None:
        return await llm.complete(messages, tool_specs)
    response = await llm.complete(messages, tool_specs, on_text=sink)
    await stream.response_finished(bool(response.tool_calls))
    return response


def exceeds_limits(
    *,
    executed_calls: int,
    requested_calls: int,
    input_tokens: int,
    max_tool_calls: int,
    max_input_tokens: int,
) -> bool:
    """True when executing the requested tool calls would break a per-request budget."""
    return executed_calls + requested_calls > max_tool_calls or input_tokens > max_input_tokens


def tool_result_message(call_id: str, execution: ToolExecution) -> ChatMessage:
    return {
        "role": "tool",
        "tool_call_id": call_id,
        "content": json.dumps(execution.payload, separators=(",", ":")),
    }


def evaluate_final_answer(
    content: str | None, executions: Sequence[ToolExecution], question: str = ""
) -> tuple[ChatStatus, str, list[DocumentCitation]]:
    """Grounding checks on the model's final answer: (status, answer, verified citations)."""
    raw_answer = (content or "").strip()
    if not raw_answer:
        return "ungrounded", EMPTY_ANSWER, []
    verified_answer, citations = verify_and_extract_citations(raw_answer, executions)
    if looks_ungrounded(verified_answer, executions, question):
        return "ungrounded", UNGROUNDED_ANSWER, []
    if figures := unsupported_figures(verified_answer, executions, question):
        logger.warning("chat.figures_withheld count=%d", len(figures))
        return "ungrounded", UNGROUNDED_ANSWER, []
    return "ok", verified_answer, citations


async def run_chat(
    *,
    llm: LLMClient,
    service: BusinessDataService,
    message: str,
    as_of: date,
    max_iterations: int,
    max_tool_calls: int,
    document_service: DocumentRetrievalService | None = None,
    max_input_tokens: int = 16000,
    history: Sequence[Mapping[str, str]] = (),
    events: ChatEventSink | None = None,
) -> ChatOutcome:
    """Run the bounded tool loop. ``LLMError`` from the client propagates to the caller."""
    tool_specs = available_tool_specs(document_service)
    messages = initial_messages(message, as_of, history)
    outcome = ChatOutcome(answer="", status="ok")
    stream = AnswerStream(events)
    revisions = 0

    # A requested rewrite gets its own model call on top of max_iterations.
    calls = 0
    while calls < max_iterations + revisions:
        calls += 1
        response = await complete_turn(llm, messages, tool_specs, stream, outcome.tool_calls)
        record_usage(outcome, response)

        if figures := figures_to_revise(response, outcome.tool_calls, message, revisions):
            revisions += 1
            await stream.discard()
            messages.extend(revision_messages(response, figures))
            continue

        if not response.tool_calls:
            outcome.status, outcome.answer, outcome.citations = evaluate_final_answer(
                response.content, outcome.tool_calls, message
            )
            return outcome

        if exceeds_limits(
            executed_calls=len(outcome.tool_calls),
            requested_calls=len(response.tool_calls),
            input_tokens=outcome.input_tokens,
            max_tool_calls=max_tool_calls,
            max_input_tokens=max_input_tokens,
        ):
            break

        messages.append(assistant_message_for(response))
        for call in response.tool_calls:
            await stream.tool_started(call.name)
            execution = await execute_tool(
                service,
                call.name,
                call.arguments,
                document_service=document_service,
            )
            outcome.tool_calls.append(execution)
            messages.append(tool_result_message(call.id, execution))

    outcome.answer = LIMIT_REACHED_ANSWER
    outcome.status = "limit_reached"
    return outcome
