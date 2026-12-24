"""Amounts in an answer must come from this turn's tool results, not the model's arithmetic."""

from collections.abc import Sequence
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.embeddings import DeterministicEmbeddingClient
from app.ai.figures import unsupported_figures
from app.ai.graph import run_chat_graph
from app.ai.llm import ChatMessage, LLMResponse, TextSink, ToolCallRequest
from app.ai.orchestrator import (
    REVISION_REQUEST,
    UNGROUNDED_ANSWER,
    run_chat,
)
from app.ai.streaming import ChatEvent
from app.ai.tools import ToolExecution, ToolSpec
from app.business.service import BusinessDataService
from app.documents.service import DocumentRetrievalService
from scripts.run_evals import EVAL_AS_OF, seed_eval_fixture

AGING = ToolExecution(
    name="list_unpaid_invoices",
    ok=True,
    arguments={"overdue_only": True},
    result={
        "as_of": "2026-12-09",
        "total_matching": 24,
        "totals": [{"currency": "USD", "invoice_count": 24, "outstanding": "125125.20"}],
        "aging": [
            {"bucket": "1-30", "currency": "USD", "invoice_count": 3, "outstanding": "43390.41"},
            {"bucket": "90+", "currency": "USD", "invoice_count": 15, "outstanding": "47930.79"},
        ],
        "invoices": [
            {"invoice_number": "INV-000020", "days_overdue": 476, "outstanding": "5585.76"},
        ],
    },
)
POLICY = ToolExecution(
    name="search_policy_documents",
    ok=True,
    arguments={},
    result={"chunks": [{"citation_id": "DOC-CREDIT#C01", "excerpt": "SMB cap: 15,000.00 USD."}]},
)


def test_amounts_copied_from_tool_results_pass() -> None:
    answer = (
        "24 invoices are overdue, 125,125.20 USD in total. The 90+ bucket holds "
        "47,930.79 USD (15 invoices), led by INV-000020 at 5,585.76 USD, 476 days late."
    )
    assert unsupported_figures(answer, [AGING]) == []


def test_amount_the_model_added_up_itself_is_flagged() -> None:
    # The live failure: tier totals summed by the model instead of read from `aging`.
    answer = "Tier 4: 15 invoices totaling 89,991.48 USD; Tier 1: 4,869.48 USD."
    assert unsupported_figures(answer, [AGING]) == ["89,991.48", "4,869.48"]


def test_sums_differences_and_rounded_copies_pass() -> None:
    answer = (
        "The 1-30 and 90+ buckets total 91,321.20 USD; 90+ exceeds 1-30 by 4,540.38 USD. "
        "Overall about 125,125 USD, a 38.3% share."
    )
    assert unsupported_figures(answer, [AGING]) == []


def test_policy_amounts_and_the_question_count_as_sources() -> None:
    answer = "Remaining credit is 9,414.24 USD under the 15,000.00 USD cap, not 100,000 USD."
    assert unsupported_figures(answer, [AGING, POLICY], "Is the cap 100,000 USD?") == []


def test_check_only_applies_after_a_database_lookup() -> None:
    assert unsupported_figures("It costs 99.99 USD.", [POLICY]) == []
    failed = ToolExecution(name="list_unpaid_invoices", ok=False, arguments={}, result=None)
    assert unsupported_figures("It costs 99.99 USD.", [failed]) == []


class Streaming:
    """Scripted model that streams each answer in two pieces, like a real provider."""

    def __init__(self, responses: Sequence[LLMResponse]) -> None:
        self._responses = list(responses)
        self.seen: list[list[ChatMessage]] = []

    @property
    def model(self) -> str:
        return "scripted"

    async def complete(
        self,
        messages: Sequence[ChatMessage],
        tools: Sequence[ToolSpec],
        on_text: TextSink | None = None,
    ) -> LLMResponse:
        self.seen.append(list(messages))
        response = self._responses.pop(0)
        if on_text is not None and response.content:
            half = len(response.content) // 2
            await on_text(response.content[:half])
            await on_text(response.content[half:])
        return response


def _revenue_lookup() -> LLMResponse:
    return LLMResponse(
        content=None,
        tool_calls=[
            ToolCallRequest(
                "c1", "get_revenue_summary", '{"start_date":"2026-09-01","end_date":"2026-09-30"}'
            )
        ],
    )


WRONG = LLMResponse(content="In September you invoiced 1,650.00 USD.")
RIGHT = LLMResponse(content="In September you invoiced 1,550.00 USD and collected 1,000.00 USD.")


async def _run(
    runner: Any, session: AsyncSession, responses: Sequence[LLMResponse]
) -> tuple[Any, Streaming, list[ChatEvent]]:
    embedder = DeterministicEmbeddingClient()
    account_id, _ = await seed_eval_fixture(session, embedder)
    events: list[ChatEvent] = []

    async def sink(event: ChatEvent) -> None:
        events.append(event)

    llm = Streaming(responses)
    outcome = await runner(
        llm=llm,
        service=BusinessDataService(session, account_id, EVAL_AS_OF),
        document_service=DocumentRetrievalService(session, account_id, embedder),
        message="What did we invoice in September 2026?",
        as_of=EVAL_AS_OF,
        max_iterations=5,
        max_tool_calls=8,
        events=sink,
    )
    return outcome, llm, events


@pytest.mark.parametrize("runner", [run_chat, run_chat_graph], ids=["loop", "graph"])
async def test_wrong_amount_is_rewritten_once_from_tool_figures(
    runner: Any, db_session: AsyncSession
) -> None:
    outcome, llm, events = await _run(runner, db_session, [_revenue_lookup(), WRONG, RIGHT])

    assert outcome.status == "ok"
    assert outcome.answer == RIGHT.content
    # The rewrite request names the unsupported figure and follows the rejected answer.
    request = llm.seen[2][-1]
    assert request["role"] == "user"
    assert request["content"] == REVISION_REQUEST.format(figures="1,650.00")
    assert llm.seen[2][-2] == {"role": "assistant", "content": WRONG.content}
    # The streamed wrong answer was taken back before the rewrite streamed.
    kinds = [e["type"] for e in events]
    assert kinds.count("reset") == 1
    streamed_after_reset = "".join(
        e["text"] for e in events[kinds.index("reset") :] if e["type"] == "delta"
    )
    assert streamed_after_reset == RIGHT.content


@pytest.mark.parametrize("runner", [run_chat, run_chat_graph], ids=["loop", "graph"])
async def test_amount_still_wrong_after_rewrite_is_withheld(
    runner: Any, db_session: AsyncSession
) -> None:
    outcome, llm, _ = await _run(runner, db_session, [_revenue_lookup(), WRONG, WRONG])

    assert outcome.status == "ungrounded"
    assert outcome.answer == UNGROUNDED_ANSWER
    assert len(llm.seen) == 3  # one rewrite only
