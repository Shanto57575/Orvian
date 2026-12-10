"""The LangGraph orchestrator must behave exactly like the original bounded loop."""

import uuid
from collections.abc import Sequence
from datetime import date
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.embeddings import DeterministicEmbeddingClient
from app.ai.graph import chat_graph_mermaid, run_chat_graph
from app.ai.llm import ChatMessage, LLMError, LLMResponse, TextSink, ToolCallRequest
from app.ai.orchestrator import (
    EMPTY_ANSWER,
    LIMIT_REACHED_ANSWER,
    UNGROUNDED_ANSWER,
    ChatOutcome,
    run_chat,
)
from app.ai.tools import ToolSpec
from app.business.service import BusinessDataService
from app.documents.service import DocumentRetrievalService
from app.evals.cases import EVAL_CASES, EvalCase
from scripts.run_evals import EVAL_AS_OF, seed_eval_fixture


class Scripted:
    def __init__(self, responses: Sequence[LLMResponse | Exception]) -> None:
        self._responses = list(responses)
        self.calls = 0

    @property
    def model(self) -> str:
        return "scripted"

    async def complete(
        self,
        messages: Sequence[ChatMessage],
        tools: Sequence[ToolSpec],
        on_text: TextSink | None = None,
    ) -> LLMResponse:
        self.calls += 1
        item = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def _summary(outcome: ChatOutcome) -> dict[str, Any]:
    return {
        "status": outcome.status,
        "answer": outcome.answer,
        "tools": [(t.name, t.ok, t.arguments, t.error_code) for t in outcome.tool_calls],
        "citations": [c.citation_id for c in outcome.citations],
        "tokens": (outcome.input_tokens, outcome.output_tokens),
        "provider": (outcome.provider, outcome.model),
    }


async def _run_both(
    session: AsyncSession, account_id: Any, case: EvalCase, embedder: DeterministicEmbeddingClient
) -> tuple[dict[str, Any], dict[str, Any]]:
    results = []
    for runner in (run_chat, run_chat_graph):
        outcome = await runner(
            llm=Scripted(case.scripted_responses),
            service=BusinessDataService(session, account_id, EVAL_AS_OF),
            document_service=DocumentRetrievalService(session, account_id, embedder),
            message=case.question,
            as_of=EVAL_AS_OF,
            max_iterations=5,
            max_tool_calls=8,
        )
        results.append(_summary(outcome))
    return results[0], results[1]


async def test_graph_matches_loop_on_every_eval_case(db_session: AsyncSession) -> None:
    embedder = DeterministicEmbeddingClient()
    account_id, _ = await seed_eval_fixture(db_session, embedder)
    for case in EVAL_CASES:
        loop_result, graph_result = await _run_both(db_session, account_id, case, embedder)
        assert graph_result == loop_result, case.case_id


def _tool_call(index: int) -> LLMResponse:
    return LLMResponse(
        content=None,
        tool_calls=[ToolCallRequest(f"c{index}", "search_customers", '{"query":"acme"}')],
        input_tokens=10,
        output_tokens=5,
    )


async def _both(
    responses: Sequence[LLMResponse | Exception],
    session: AsyncSession,
    **limits: Any,
) -> list[ChatOutcome]:
    outcomes = []
    for runner in (run_chat, run_chat_graph):
        outcomes.append(
            await runner(
                llm=Scripted(responses),
                service=BusinessDataService(session, _ACCOUNT, date(2026, 10, 22)),
                message="q",
                as_of=date(2026, 10, 22),
                **limits,
            )
        )
    return outcomes


_ACCOUNT = uuid.uuid4()


async def test_iteration_limit_abstains_identically(db_session: AsyncSession) -> None:
    outcomes = await _both(
        [_tool_call(i) for i in range(3)], db_session, max_iterations=2, max_tool_calls=8
    )
    for outcome in outcomes:
        assert outcome.status == "limit_reached"
        assert outcome.answer == LIMIT_REACHED_ANSWER
        assert len(outcome.tool_calls) == 2
    assert _summary(outcomes[0]) == _summary(outcomes[1])


async def test_tool_call_budget_abstains_before_executing(db_session: AsyncSession) -> None:
    outcomes = await _both(
        [_tool_call(0), _tool_call(1)], db_session, max_iterations=5, max_tool_calls=1
    )
    for outcome in outcomes:
        assert outcome.status == "limit_reached"
        assert len(outcome.tool_calls) == 1
    assert _summary(outcomes[0]) == _summary(outcomes[1])


async def test_input_token_budget_abstains(db_session: AsyncSession) -> None:
    outcomes = await _both(
        [_tool_call(0), _tool_call(1)],
        db_session,
        max_iterations=5,
        max_tool_calls=8,
        max_input_tokens=15,
    )
    assert [o.status for o in outcomes] == ["limit_reached", "limit_reached"]
    assert _summary(outcomes[0]) == _summary(outcomes[1])


@pytest.mark.parametrize(
    ("content", "status", "answer"),
    [
        ("", "ungrounded", EMPTY_ANSWER),
        ("Acme owes 1,250.00 USD.", "ungrounded", UNGROUNDED_ANSWER),
        ("I don't have evidence for that.", "ok", "I don't have evidence for that."),
    ],
)
async def test_final_answer_checks_match(
    db_session: AsyncSession, content: str, status: str, answer: str
) -> None:
    outcomes = await _both(
        [LLMResponse(content=content)], db_session, max_iterations=5, max_tool_calls=8
    )
    for outcome in outcomes:
        assert (outcome.status, outcome.answer, outcome.citations) == (status, answer, [])


async def test_llm_error_propagates_from_graph(db_session: AsyncSession) -> None:
    with pytest.raises(LLMError):
        await run_chat_graph(
            llm=Scripted([LLMError("rate_limited")]),
            service=BusinessDataService(db_session, _ACCOUNT, date(2026, 10, 22)),
            message="q",
            as_of=date(2026, 10, 22),
            max_iterations=5,
            max_tool_calls=8,
        )


def test_graph_shape() -> None:
    diagram = chat_graph_mermaid()
    for edge in (
        "__start__ --> agent",
        "agent -.-> tools",
        "agent -.-> verify",
        "agent -.-> abstain",
        "tools -.-> agent",
        "tools -.-> abstain",
        "verify -.-> agent",
        "verify -.-> respond",
        "verify -.-> abstain",
        "respond --> __end__",
        "abstain --> __end__",
    ):
        assert edge in diagram
