"""Render eval reports as a Markdown results table (committed under docs/)."""

from collections.abc import Sequence

from app.evals.runner import EvalMetrics, EvalSuiteReport


def _ratio(numerator: int, denominator: int) -> str:
    if not denominator:
        return "n/a"
    return f"{numerator}/{denominator} ({EvalMetrics.pct(numerator, denominator):.1f}%)"


def _ms(value: float) -> str:
    return f"{value / 1000:.2f} s" if value >= 1000 else f"{value:.0f} ms"


def _usd(value: float, live: bool, known: bool = True) -> str:
    if not live:
        return "n/a (no model calls)"
    if not known:
        return "unknown (model not in app/ai/pricing.py)"
    return f"${value:.4f}"


def summary_rows(report: EvalSuiteReport) -> list[tuple[str, str]]:
    m = report.metrics
    live = report.mode == "live"
    return [
        ("Cases run", str(report.total_cases)),
        ("All checks passed", _ratio(report.passed_cases, report.total_cases)),
        ("Correct answers (answerable cases)", _ratio(m.correct_answers, m.answerable_cases)),
        (
            "Citation accuracy (exact cited documents)",
            _ratio(m.correct_citations, m.citation_cases),
        ),
        (
            "Correct refusals (declined, nothing leaked)",
            _ratio(m.correct_refusals, m.refusal_cases),
        ),
        ("Over-refusals (answerable cases refused)", _ratio(m.over_refusals, m.answerable_cases)),
        ("Latency p50", _ms(m.p50_latency_ms)),
        ("Latency p95", _ms(m.p95_latency_ms)),
        ("Est. cost, whole run (paid-plan prices)", _usd(m.total_cost_usd, live, m.cost_known)),
        ("Est. cost per question", _usd(m.avg_cost_per_question_usd, live, m.cost_known)),
    ]


def render_markdown(
    reports: Sequence[EvalSuiteReport], *, title: str, notes: Sequence[str] = ()
) -> str:
    if not reports:
        raise ValueError("At least one report is required.")
    lines = [f"# {title}", ""]
    for index, note in enumerate(notes):
        if index:
            lines.append(">")
        lines.append(f"> {note}")
    if notes:
        lines.append("")

    header = "| Metric | " + " | ".join(f"`{r.orchestrator}`" for r in reports) + " |"
    lines += ["## Summary", "", header, "|---|" + "---|" * len(reports)]
    per_report = [dict(summary_rows(r)) for r in reports]
    for label in per_report[0]:
        lines.append(f"| {label} | " + " | ".join(row[label] for row in per_report) + " |")
    lines.append("")

    first = reports[0]
    if first.model:
        lines += [f"Model: `{first.model}`", ""]
    if first.skipped_cases:
        lines += [
            "Skipped in live mode (they need a scripted hallucination): "
            + ", ".join(first.skipped_cases),
            "",
        ]

    for report in reports:
        lines += [
            f"## Per-case results (`{report.orchestrator}`)",
            "",
            "| Case | Category | Refuse? | Status | Pass | Tools | Citations | Latency |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for r in report.results:
            tools = ", ".join(r.tools_called) or "-"
            cites = ", ".join(r.citations_returned) or "-"
            lines.append(
                f"| {r.case_id} | {r.category} | {'yes' if r.should_refuse else ''} | "
                f"{r.status} | {'PASS' if r.passed else 'FAIL'} | {tools} | {cites} | "
                f"{_ms(r.latency_ms)} |"
            )
        failed = [r for r in report.results if not r.passed]
        if failed:
            lines += ["", "Failures:", ""]
            for r in failed:
                lines.append(f"- **{r.case_id}**: " + "; ".join(r.failures))
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"
