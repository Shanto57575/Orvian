# Orvian Document RAG & Hybrid Evaluation Guide

## 1. Policy Knowledge Base (`backend/data/policies/`)

Orvian includes five synthetic policy documents for **Brightline Supply Co.** designed to pair directly with the structured accounts-receivable ledger:

| `doc_key` | Filename | Category | Version | Key Thresholds & Rules |
|---|---|---|---|---|
| `DOC-PAY-TERMS` | `01_payment_terms_policy.md` | `payment_terms` | `v2.2` | `smb`: Net 30; `mid_market`: Net 30; `enterprise`: Net 45; 5-day grace period; 1.5%/mo late fee after 15 days overdue; paper `check` cap `10,000.00 USD`; `enterprise` must use `ach` or `bank_transfer`; crypto/cash prohibited. |
| `DOC-COLLECTIONS` | `02_collections_and_escalation_sop.md` | `collections` | `v1.5` | Aging buckets mapped to escalation tiers: Tier 1 (`1-30` days), Tier 2 (`31-60` days, Soft Credit Hold at Day 31), Tier 3 (`61-90` days, Hard Shipment Hold at Day 61 + demand notice $\ge$ `5,000.00 USD`), Tier 4 (`90+` days, external collections $\ge$ `10,000.00 USD`, small-balance write-off review `< 1,000.00 USD`). |
| `DOC-REFUNDS` | `03_refunds_and_disputes_policy.md` | `refunds` | `v1.3` | 15-day billing dispute window from `issue_date`; 30-day defective goods RMA window (15% restocking fee for discretionary returns); cash refund eligibility $\ge$ `500.00 USD`; approval matrix: AR Manager ($\le$ `2,500.00 USD`), Controller/VP Finance (`2,500.01`–`25,000.00 USD`), CFO ($>$ `25,000.00 USD`). |
| `DOC-CREDIT` | `04_credit_risk_and_limits_policy.md` | `credit_policy` | `v2.1` | Aggregate open credit limits: `smb` = `15,000.00 USD`, `mid_market` = `50,000.00 USD`, `enterprise` = `200,000.00 USD`; automatic credit suspension if `outstanding > 100%` of limit, `overdue_outstanding > 50%` of limit, or any single open invoice is $> 60$ days overdue. |
| `DOC-OPS-SOP` | `05_ar_operating_procedures.md` | `operating_procedures` | `v1.4` | Integer cent accounting; 8.0% standard sales tax; payment posting SLAs (24h ACH/wire/card, 3 business days check); void eligibility (`paid == 0.00 USD`, within 30 days of `issue_date`, Controller sign-off). |

The documents are written as plain business prose (owner, scope, rules), not field names. Every amount and
threshold is written exactly as in the table above, and the section layout is fixed, so citation IDs
(`DOC-REFUNDS#C04`) stay stable; `tests/test_document_ingestion.py` checks both.

---

## 2. Retrieval Architecture

1. **Chunking (`app/documents/chunker.py`)**:
   - Parses YAML frontmatter, `<!-- page: N -->` markers, and `## Section` headings.
   - Assigns stable, human-verifiable chunk identifiers (`DOC-COLLECTIONS#C01` through `#C04`).
   - Prepends `[Document Title (version) — Section Title]` to each chunk's body so embeddings capture document and section context.
2. **Embeddings (`app/ai/embeddings.py`)**:
   - Production runtime uses `OpenAIEmbeddingClient` (`text-embedding-3-small`, `1536` dimensions, `encoding_format="float"`).
   - Tests and offline evaluations use `DeterministicEmbeddingClient` (unit-normalized domain concept clusters + unigram/bigram SHA-256 feature hashing) requiring zero API credits.
3. **Tenant-Isolated Vector + Lexical Hybrid Search (`app/documents/service.py`)**:
   - `DocumentRetrievalService` binds `account_id` at construction time from the authenticated user's session.
   - Queries filter `DocumentChunk.account_id == account_id` and `PolicyDocument.account_id == account_id` (enforced at the schema level by a composite foreign key).
   - Computes cosine distance (`<=>` via `pgvector` HNSW index on PostgreSQL) combined with a bounded lexical overlap boost (`[0.0, 0.18]`) for exact policy identifiers and domain terms, rejecting results above `RAG_MAX_COSINE_DISTANCE` (default `0.58`).
   - The model writes the search query, and a few keywords can land further from the right section than the question itself. When its query finds nothing, the search runs once more with the user's own question in all categories.
4. **Citation check (`app/ai/orchestrator.py`)**: an answer that states figures from a policy excerpt without citing it is sent back once to add the citation.
5. **Uploads (`app/api/v1/documents.py`, `app/documents/upload.py`)**: account members can add, replace and delete `.md` and `.txt` documents (200 KB, 200 sections, 50 documents per account). A file may start with the same frontmatter as the seeded policies; otherwise title, category, version and date come from the form. The shared demo user can only read. Re-running `scripts.seed_documents` restores the five seeded policies and leaves uploads alone.

---

## 3. Evaluation Framework (`app/evals/` & `scripts/run_evals.py`)

`backend/app/evals/cases.py` holds **36 cases** in 8 categories (`sql_only`, `doc_only`,
`hybrid_sql_rag`, `missing_evidence`, `contradictory_evidence`, `cross_account_isolation`,
`prompt_injection`, `tool_and_grounding_guards`). **10 should be refused** (`should_refuse`):
missing evidence, unsafe write/email requests, other tenants' data and impossible forecasts.
Two of those (`GUARD-01`, `GUARD-02`) are `deterministic_only`: they test the grounding guard
with a scripted hallucination that a live model will not reproduce, so live runs use 34 cases.

Each case has deterministic checks (status, required/forbidden tools, required/forbidden
substrings with thousands separators ignored, minimum citations, required citation documents)
and scripted model turns for the zero-cost mode.

### Metrics

| Metric | Definition |
|---|---|
| Correct answers | Answerable cases that pass every check |
| Citation accuracy | Cases expecting citations whose cited documents are exactly the expected ones |
| Correct refusals | Should-refuse cases that declined/abstained without leaking forbidden content |
| Over-refusals | Answerable cases that refused *and* missed the expected answer |
| p50 / p95 latency | Nearest-rank percentiles of per-case wall time |
| Cost | Paid-plan list-price estimate (`app/ai/pricing.py`), even when a free tier served it |

Refusal detection is a phrase heuristic (`REFUSAL_MARKERS`) plus non-`ok` statuses; it is
deliberately simple and is the first thing to replace with an LLM judge if needed.

### Running evaluations (from `backend/`)

```bash
# Deterministic replay of both orchestrators (0 API credits)
uv run python -m scripts.run_evals --orchestrator both --markdown ../docs/EVAL_RESULTS.md

# Live: one fixed model (Gemini), 6 s between cases for free-tier rate limits
uv run python -m scripts.run_evals --live --provider gemini --orchestrator graph \
    --pause 6 --markdown ../docs/EVAL_RESULTS_LIVE.md --output-json eval_live.json

# Live with Claude (needs ANTHROPIC_API_KEY); --cases runs only some cases
uv run python -m scripts.run_evals --live --provider anthropic --orchestrator graph
uv run python -m scripts.run_evals --live --provider gemini --cases DOC-03,HYB-04
```

Results: [EVAL_RESULTS.md](EVAL_RESULTS.md) (deterministic) and
[EVAL_RESULTS_LIVE.md](EVAL_RESULTS_LIVE.md) (live, Gemini) and
[EVAL_RESULTS_LIVE_CLAUDE.md](EVAL_RESULTS_LIVE_CLAUDE.md) (live, Claude).

### Known Limitations & Trade-Offs
- **Chunk Granularity**: Policy documents are chunked by `## Section` (~100–250 words). Very long multi-page tables in future corpora would benefit from table-aware splitting.
- **Grounding Guard Scope**: `looks_ungrounded` blocks any answer that cites monetary figures or invoice/customer IDs when no SQL tool succeeded, unless those exact figures appear in the retrieved policy excerpts or in the user's question (a model may repeat "a 10,000 USD refund" back). It does not perform full theorem-proving over arithmetic derived by the LLM; users can expand the `Tool Call` and `Verified Policy Citations` drawers in the UI to inspect the exact underlying database rows and policy excerpts. `app/ai/figures.py` then checks amounts, counts of invoices, customers and payments, days overdue and percentages against the tool results.
