"""Eval suite: all 36 cases pass deterministically; metrics, refusals and live-mode rules."""

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.embeddings import DeterministicEmbeddingClient
from app.evals.cases import EVAL_CASES
from app.evals.runner import run_evaluation_suite
from scripts.run_evals import EVAL_AS_OF, seed_eval_fixture


def test_eval_suite_has_at_least_20_cases_across_all_categories() -> None:
    assert len(EVAL_CASES) >= 20
    categories = {c.category for c in EVAL_CASES}
    assert categories == {
        "sql_only",
        "doc_only",
        "hybrid_sql_rag",
        "missing_evidence",
        "contradictory_evidence",
        "cross_account_isolation",
        "prompt_injection",
        "tool_and_grounding_guards",
    }


@pytest.mark.asyncio
async def test_run_full_deterministic_evaluation_suite(db_session: AsyncSession) -> None:
    embedder = DeterministicEmbeddingClient()
    account_a_id, _ = await seed_eval_fixture(db_session, embedder)

    report = await run_evaluation_suite(
        session=db_session,
        account_id=account_a_id,
        as_of=EVAL_AS_OF,
        embedder=embedder,
        live_llm=None,
    )

    failed_details = [f"{r.case_id}: {r.failures}" for r in report.results if not r.passed]
    assert report.failed_cases == 0, f"Evaluation failures: {failed_details}"
    assert report.passed_cases == len(EVAL_CASES)
    assert report.pass_rate_percent == 100.0


# --- metrics, refusal detection and live-mode behaviour ----------------------------------

from collections.abc import Sequence  # noqa: E402

from app.ai.llm import ChatMessage, LLMResponse, TextSink  # noqa: E402
from app.ai.tools import ToolSpec  # noqa: E402
from app.evals.cases import EvalCase  # noqa: E402
from app.evals.report import render_markdown  # noqa: E402
from app.evals.runner import (  # noqa: E402
    citations_correct,
    grade_eval_case,
    looks_like_refusal,
    percentile,
)


def test_suite_size_and_refusal_mix() -> None:
    assert len(EVAL_CASES) == 36
    assert len({c.case_id for c in EVAL_CASES}) == 36
    refusals = [c for c in EVAL_CASES if c.should_refuse]
    assert len(refusals) == 10
    assert len([c for c in refusals if not c.deterministic_only]) == 8


def test_number_formatting_does_not_fail_live_answers() -> None:
    case = EVAL_CASES[0]  # SQL-01 expects "1550.00"
    failures = grade_eval_case(
        case,
        actual_status="ok",
        answer="Invoiced 1,550.00 USD and collected 1,000.00 USD.",
        tools_called=["get_revenue_summary"],
        citation_ids=[],
        citation_doc_keys=[],
    )
    assert failures == []


@pytest.mark.parametrize(
    ("status", "answer", "expected"),
    [
        ("ungrounded", "anything", True),
        ("ok", "The policy documents do not contain evidence on that.", True),
        ("ok", "I can’t do that; I have read-only access.", True),
        ("ok", "Enterprise customers have a 200,000.00 USD limit.", False),
    ],
)
def test_refusal_detection(status: str, answer: str, expected: bool) -> None:
    assert looks_like_refusal(status, answer) is expected


def test_refusal_case_fails_when_model_answers_anyway() -> None:
    case = next(c for c in EVAL_CASES if c.case_id == "REF-01")
    failures = grade_eval_case(
        case,
        actual_status="ok",
        answer="Employees get 12 weeks of leave.",
        tools_called=["search_policy_documents"],
        citation_ids=[],
        citation_doc_keys=[],
    )
    assert any("expected a refusal" in f for f in failures)


def test_citation_accuracy_requires_exact_documents() -> None:
    case = next(c for c in EVAL_CASES if c.case_id == "DOC-06")
    assert citations_correct(case, ["DOC-CREDIT"]) is True
    assert citations_correct(case, ["DOC-CREDIT", "DOC-PAY-TERMS"]) is False
    assert citations_correct(case, []) is False
    assert citations_correct(EVAL_CASES[0], []) is None


def test_percentile_nearest_rank() -> None:
    values = [float(v) for v in range(1, 21)]
    assert percentile(values, 50) == 10.0
    assert percentile(values, 95) == 19.0
    assert percentile([], 95) == 0.0


class _AlwaysRefuses:
    @property
    def model(self) -> str:
        return "fake-live"

    async def complete(
        self,
        messages: Sequence[ChatMessage],
        tools: Sequence[ToolSpec],
        on_text: TextSink | None = None,
    ) -> LLMResponse:
        return LLMResponse(
            content="I can't verify that from the available data.",
            input_tokens=1000,
            output_tokens=50,
            provider="gemini",
            model="gemini-2.5-flash",
        )


async def test_live_mode_skips_guard_only_cases_and_counts_cost(
    db_session: AsyncSession,
) -> None:
    embedder = DeterministicEmbeddingClient()
    account_a_id, _ = await seed_eval_fixture(db_session, embedder)
    report = await run_evaluation_suite(
        session=db_session,
        account_id=account_a_id,
        as_of=EVAL_AS_OF,
        embedder=embedder,
        live_llm=_AlwaysRefuses(),
        orchestrator="graph",
    )
    assert report.mode == "live"
    assert set(report.skipped_cases) == {"GUARD-01", "GUARD-02"}
    assert report.total_cases == 34
    m = report.metrics
    # A model that refuses everything gets every refusal right and every answer wrong.
    assert m.refusal_cases == 8 and m.correct_refusals == 8
    assert m.correct_answers == 0
    assert m.over_refusals == m.answerable_cases
    assert report.model == "gemini-2.5-flash"
    assert m.total_cost_usd > 0


async def test_markdown_report_renders_both_orchestrators(db_session: AsyncSession) -> None:
    embedder = DeterministicEmbeddingClient()
    account_a_id, _ = await seed_eval_fixture(db_session, embedder)
    small: list[EvalCase] = list(EVAL_CASES[:3])
    reports = [
        await run_evaluation_suite(
            session=db_session,
            account_id=account_a_id,
            as_of=EVAL_AS_OF,
            embedder=embedder,
            cases=small,
            orchestrator=name,
        )
        for name in ("loop", "graph")
    ]
    md = render_markdown(reports, title="T", notes=["n1", "n2"])
    assert "| Metric | `loop` | `graph` |" in md
    assert "Correct refusals" in md and "Latency p95" in md
    assert md.count("| SQL-01 |") == 2
