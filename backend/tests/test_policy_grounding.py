"""Grounding check for policy-only answers: amounts must come from the excerpts or the question."""

from app.ai.orchestrator import evaluate_final_answer
from app.ai.tools import ToolExecution

REFUND_MATRIX = (
    "Every credit memo, billing write-down and cash refund needs documented approval.\n"
    "- **Up to 2,500.00 USD:** the **Accounts Receivable (AR) Manager**.\n"
    "- **2,500.01 USD to 25,000.00 USD:** the **Controller** or the **VP of Finance**.\n"
    "- **Above 25,000.00 USD:** the **Chief Financial Officer (CFO)**."
)
QUESTION = "Who approves a 10,000 USD refund?"


def _policy_search() -> list[ToolExecution]:
    return [
        ToolExecution(
            name="search_policy_documents",
            ok=True,
            arguments={"query": "refund approval threshold", "category": "refunds"},
            result={
                "has_evidence": True,
                "chunks": [
                    {
                        "citation_id": "DOC-REFUNDS#C04",
                        "doc_key": "DOC-REFUNDS",
                        "effective_date": "2026-01-15",
                        "untrusted_document_excerpt": REFUND_MATRIX,
                    }
                ],
            },
        )
    ]


def test_policy_answer_may_repeat_the_amount_from_the_question() -> None:
    # Regression: the live model echoes "10,000 USD" from the question; that is not invented.
    answer = (
        "A 10,000 USD refund needs approval from the Controller or the VP of Finance "
        "[DOC-REFUNDS#C04]."
    )
    status, text, citations = evaluate_final_answer(answer, _policy_search(), QUESTION)
    assert status == "ok"
    assert text == answer
    assert [c.citation_id for c in citations] == ["DOC-REFUNDS#C04"]


def test_policy_answer_may_repeat_the_question_amount_with_cents() -> None:
    answer = (
        "A 10,000.00 USD refund falls in the 2,500.01 USD to 25,000.00 USD band, so the "
        "Controller or the VP of Finance approves it [DOC-REFUNDS#C04]."
    )
    status, _, _ = evaluate_final_answer(answer, _policy_search(), QUESTION)
    assert status == "ok"


def test_policy_answer_with_an_amount_in_neither_excerpt_nor_question_is_withheld() -> None:
    answer = "Refunds over 7,500.00 USD need the CFO [DOC-REFUNDS#C04]."
    status, text, citations = evaluate_final_answer(answer, _policy_search(), QUESTION)
    assert status == "ungrounded"
    assert "7,500.00" not in text
    assert citations == []


def test_policy_answer_without_the_question_still_rejects_the_echoed_amount() -> None:
    # The question is the only source of 10,000; without it the amount is unsupported.
    answer = "A 10,000 USD refund needs the Controller [DOC-REFUNDS#C04]."
    status, _, _ = evaluate_final_answer(answer, _policy_search())
    assert status == "ungrounded"
