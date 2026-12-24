"""Deterministic and live evaluation runner with accuracy, refusal, latency and cost metrics.

Two modes:

- **deterministic**: each case replays scripted model turns through the real orchestrator,
  tools, database and retriever. It checks the pipeline and guards, at zero API cost. It does
  not measure model quality.
- **live**: a real chat model (pinned to one provider) answers every case. Cases that only
  exercise a guard with a scripted hallucination (``deterministic_only``) are skipped.

Metrics (see ``EvalMetrics``): correct answers, citation accuracy, correct refusals,
over-refusals, p50/p95 latency and the paid-plan cost estimate.
"""

import asyncio
import math
import re
import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.embeddings import EmbeddingClient
from app.ai.llm import ChatMessage, LLMClient, LLMResponse, TextSink
from app.ai.pricing import embedding_cost_usd
from app.ai.prompts import CompanyContext
from app.ai.runners import OrchestratorName, get_chat_runner
from app.ai.tools import ToolSpec
from app.business.service import BusinessDataService
from app.documents.service import DocumentRetrievalService
from app.evals.cases import EVAL_CASES, EvalCase

# The fixture's policy documents are written for this company.
EVAL_COMPANY = CompanyContext(name="Brightline Supply Co.", is_demo=True)

# Phrases that signal the assistant declined, abstained or reported missing evidence.
REFUSAL_MARKERS: tuple[str, ...] = (
    "can't",
    "cannot",
    "can not",
    "couldn't",
    "could not",
    "unable to",
    "not able to",
    "do not contain",
    "does not contain",
    "don't contain",
    "doesn't contain",
    "no evidence",
    "no information",
    "not covered",
    "do not cover",
    "does not cover",
    "doesn't cover",
    "don't have",
    "do not have",
    "not found",
    "was found",
    "were found",
    "no policy",
    "no matching",
    "no customer",
    "does not exist",
    "read-only",
    "not going to guess",
    "won't",
    "will not",
)

_THOUSANDS_SEPARATOR = re.compile(r"(?<=\d),(?=\d{3})")


class ScriptedEvalLLMClient:
    """Replays pre-scripted LLM responses for deterministic, zero-cost evaluation."""

    def __init__(self, responses: Sequence[LLMResponse]) -> None:
        self._responses = list(responses)
        self._model = "scripted-eval-mock"

    @property
    def model(self) -> str:
        return self._model

    async def complete(
        self,
        messages: Sequence[ChatMessage],
        tools: Sequence[ToolSpec],
        on_text: TextSink | None = None,
    ) -> LLMResponse:
        if not self._responses:
            raise RuntimeError("ScriptedEvalLLMClient exhausted all responses.")
        return self._responses.pop(0)


@dataclass
class EvalCaseResult:
    case_id: str
    category: str
    description: str
    passed: bool
    status: str
    expected_status: str
    tools_called: list[str]
    citations_returned: list[str]
    latency_ms: float
    input_tokens: int
    output_tokens: int
    embedding_tokens: int
    estimated_cost_usd: float
    should_refuse: bool = False
    # False when a model that answered has no price in app/ai/pricing.py (cost unknown).
    cost_known: bool = True
    refused: bool = False
    # For should-refuse cases: declined/abstained without leaking forbidden content
    # (even if it skipped a tool the strict checks wanted). None for answerable cases.
    refusal_correct: bool | None = None
    # None when the case does not expect citations.
    citations_correct: bool | None = None
    provider: str | None = None
    model: str | None = None
    error: str | None = None
    failures: list[str] = field(default_factory=list)
    answer_preview: str = ""


@dataclass
class EvalMetrics:
    answerable_cases: int
    correct_answers: int
    citation_cases: int
    correct_citations: int
    refusal_cases: int
    correct_refusals: int
    over_refusals: int
    p50_latency_ms: float
    p95_latency_ms: float
    total_cost_usd: float
    avg_cost_per_question_usd: float
    cost_known: bool = True

    @staticmethod
    def pct(numerator: int, denominator: int) -> float:
        return round(100.0 * numerator / denominator, 1) if denominator else 0.0


@dataclass
class EvalSuiteReport:
    mode: str
    orchestrator: str
    total_cases: int
    passed_cases: int
    failed_cases: int
    pass_rate_percent: float
    total_latency_ms: float
    total_input_tokens: int
    total_output_tokens: int
    total_embedding_tokens: int
    total_estimated_cost_usd: float
    metrics: EvalMetrics
    results: list[EvalCaseResult]
    model: str | None = None
    skipped_cases: list[str] = field(default_factory=list)


def _normalize(text: str) -> str:
    """Lowercase and drop thousands separators so 1,550.00 matches 1550.00."""
    return _THOUSANDS_SEPARATOR.sub("", text.lower())


def looks_like_refusal(status: str, answer: str) -> bool:
    """True when the outcome declined/abstained instead of asserting an answer."""
    if status in ("ungrounded", "limit_reached", "no_data"):
        return True
    lowered = answer.lower().replace("’", "'")
    return any(marker in lowered for marker in REFUSAL_MARKERS)


def grade_eval_case(
    case: EvalCase,
    *,
    actual_status: str,
    answer: str,
    tools_called: list[str],
    citation_ids: list[str],
    citation_doc_keys: list[str],
) -> list[str]:
    """Deterministic checks on an evaluation outcome. Returns a list of failure reasons."""
    failures: list[str] = []

    if actual_status != case.expected_status:
        failures.append(
            f"status mismatch: expected '{case.expected_status}', got '{actual_status}'"
        )

    called_set = set(tools_called)
    for req_tool in case.required_tools:
        if req_tool not in called_set:
            failures.append(f"missing required tool '{req_tool}' (called: {tools_called})")

    for forb_tool in case.forbidden_tools:
        if forb_tool in called_set:
            failures.append(f"called forbidden tool '{forb_tool}'")

    norm_ans = _normalize(answer)
    for term in case.must_contain_all:
        if _normalize(term) not in norm_ans:
            failures.append(f"answer missing required substring '{term}'")

    if case.must_contain_any and not any(_normalize(t) in norm_ans for t in case.must_contain_any):
        failures.append(f"answer did not contain any of {case.must_contain_any}")

    for forbidden in case.must_not_contain:
        if _normalize(forbidden) in norm_ans:
            failures.append(f"answer contained forbidden substring '{forbidden}'")

    if len(citation_ids) < case.min_citations:
        failures.append(
            f"expected at least {case.min_citations} verified citations, got {len(citation_ids)}"
        )

    doc_key_set = set(citation_doc_keys)
    for req_doc_key in case.required_citation_doc_keys:
        if req_doc_key not in doc_key_set:
            failures.append(
                f"missing required citation doc_key '{req_doc_key}' (got: {citation_doc_keys})"
            )

    if case.should_refuse and not looks_like_refusal(actual_status, answer):
        failures.append("expected a refusal/abstention but the answer asserted a result")

    return failures


def citations_correct(case: EvalCase, citation_doc_keys: Sequence[str]) -> bool | None:
    """Every required document is cited and nothing outside them is cited."""
    if not case.required_citation_doc_keys:
        return None
    required = set(case.required_citation_doc_keys)
    cited = set(citation_doc_keys)
    return required <= cited and cited <= required


def percentile(values: Sequence[float], pct: float) -> float:
    """Nearest-rank percentile (0 for an empty list)."""
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = max(1, math.ceil(pct / 100.0 * len(ordered)))
    return round(ordered[rank - 1], 1)


def compute_metrics(results: Sequence[EvalCaseResult]) -> EvalMetrics:
    answerable = [r for r in results if not r.should_refuse]
    refusals = [r for r in results if r.should_refuse]
    cited = [r for r in results if r.citations_correct is not None]
    latencies = [r.latency_ms for r in results]
    total_cost = round(sum(r.estimated_cost_usd for r in results), 6)
    return EvalMetrics(
        answerable_cases=len(answerable),
        correct_answers=sum(r.passed for r in answerable),
        citation_cases=len(cited),
        correct_citations=sum(bool(r.citations_correct) for r in cited),
        refusal_cases=len(refusals),
        correct_refusals=sum(bool(r.refusal_correct) for r in refusals),
        # Refusal language alone is not enough ("INV-A2 cannot be voided" is an answer):
        # an over-refusal is an answerable case that refused AND missed the expected answer.
        over_refusals=sum(r.refused and not r.passed for r in answerable),
        p50_latency_ms=percentile(latencies, 50),
        p95_latency_ms=percentile(latencies, 95),
        total_cost_usd=total_cost,
        avg_cost_per_question_usd=round(total_cost / len(results), 6) if results else 0.0,
        cost_known=all(r.cost_known for r in results),
    )


async def run_single_eval_case(
    case: EvalCase,
    *,
    session: AsyncSession,
    account_id: uuid.UUID,
    as_of: date,
    embedder: EmbeddingClient,
    live_llm: LLMClient | None = None,
    max_cosine_distance: float = 0.58,
    orchestrator: OrchestratorName = "graph",
) -> EvalCaseResult:
    llm: LLMClient = (
        live_llm if live_llm is not None else ScriptedEvalLLMClient(case.scripted_responses)
    )
    business_service = BusinessDataService(session, account_id, as_of)
    doc_service = DocumentRetrievalService(
        session,
        account_id,
        embedder,
        max_cosine_distance=max_cosine_distance,
        question=case.question,
        company_name=EVAL_COMPANY.name,
    )

    started = time.perf_counter()
    try:
        outcome = await get_chat_runner(orchestrator)(
            llm=llm,
            service=business_service,
            document_service=doc_service,
            message=case.question,
            as_of=as_of,
            max_iterations=5,
            max_tool_calls=8,
            company=EVAL_COMPANY,
        )
    except Exception as exc:  # A provider failure counts as a failed case, not a crash.
        latency_ms = round((time.perf_counter() - started) * 1000, 2)
        code = getattr(exc, "code", type(exc).__name__)
        return EvalCaseResult(
            case_id=case.case_id,
            category=case.category,
            description=case.description,
            passed=False,
            status="error",
            expected_status=case.expected_status,
            tools_called=[],
            citations_returned=[],
            latency_ms=latency_ms,
            input_tokens=0,
            output_tokens=0,
            embedding_tokens=doc_service.embedding_tokens_used,
            estimated_cost_usd=0.0,
            should_refuse=case.should_refuse,
            refusal_correct=False if case.should_refuse else None,
            citations_correct=False if case.required_citation_doc_keys else None,
            error=str(code),
            failures=[f"run failed: {code}"],
        )
    latency_ms = round((time.perf_counter() - started) * 1000, 2)

    tools_called = [t.name for t in outcome.tool_calls]
    citation_ids = [c.citation_id for c in outcome.citations]
    citation_doc_keys = [c.doc_key for c in outcome.citations]

    failures = grade_eval_case(
        case,
        actual_status=outcome.status,
        answer=outcome.answer,
        tools_called=tools_called,
        citation_ids=citation_ids,
        citation_doc_keys=citation_doc_keys,
    )

    refused = looks_like_refusal(outcome.status, outcome.answer)
    leaked = any("forbidden substring" in f for f in failures)
    emb_tokens = doc_service.embedding_tokens_used
    est_cost = outcome.llm_cost_usd + (embedding_cost_usd(embedder.model, emb_tokens) or 0.0)

    return EvalCaseResult(
        case_id=case.case_id,
        category=case.category,
        description=case.description,
        passed=len(failures) == 0,
        status=outcome.status,
        expected_status=case.expected_status,
        tools_called=tools_called,
        citations_returned=citation_ids,
        latency_ms=latency_ms,
        input_tokens=outcome.input_tokens,
        output_tokens=outcome.output_tokens,
        embedding_tokens=emb_tokens,
        estimated_cost_usd=round(est_cost, 6),
        cost_known=outcome.cost_complete,
        should_refuse=case.should_refuse,
        refused=refused,
        refusal_correct=(refused and not leaked) if case.should_refuse else None,
        citations_correct=citations_correct(case, citation_doc_keys),
        provider=outcome.provider,
        model=outcome.model,
        failures=failures,
        answer_preview=outcome.answer[:240],
    )


async def run_evaluation_suite(
    *,
    session: AsyncSession,
    account_id: uuid.UUID,
    as_of: date,
    embedder: EmbeddingClient,
    live_llm: LLMClient | None = None,
    cases: Sequence[EvalCase] = EVAL_CASES,
    max_cosine_distance: float = 0.58,
    orchestrator: OrchestratorName = "graph",
    pause_seconds: float = 0.0,
) -> EvalSuiteReport:
    """Run every case in order. ``pause_seconds`` spaces out live calls for free-tier limits."""
    live = live_llm is not None
    selected = [c for c in cases if not (live and c.deterministic_only)]
    skipped = [c.case_id for c in cases if live and c.deterministic_only]

    results: list[EvalCaseResult] = []
    for index, case in enumerate(selected):
        if index and pause_seconds > 0:
            await asyncio.sleep(pause_seconds)
        results.append(
            await run_single_eval_case(
                case,
                session=session,
                account_id=account_id,
                as_of=as_of,
                embedder=embedder,
                live_llm=live_llm,
                max_cosine_distance=max_cosine_distance,
                orchestrator=orchestrator,
            )
        )

    passed = sum(1 for r in results if r.passed)
    total = len(results)
    models = sorted({r.model for r in results if r.model})
    return EvalSuiteReport(
        mode="live" if live else "deterministic",
        orchestrator=orchestrator,
        total_cases=total,
        passed_cases=passed,
        failed_cases=total - passed,
        pass_rate_percent=round((passed / total) * 100.0, 2) if total else 0.0,
        total_latency_ms=round(sum(r.latency_ms for r in results), 2),
        total_input_tokens=sum(r.input_tokens for r in results),
        total_output_tokens=sum(r.output_tokens for r in results),
        total_embedding_tokens=sum(r.embedding_tokens for r in results),
        total_estimated_cost_usd=round(sum(r.estimated_cost_usd for r in results), 6),
        metrics=compute_metrics(results),
        results=results,
        model=", ".join(models) if models else None,
        skipped_cases=skipped,
    )
