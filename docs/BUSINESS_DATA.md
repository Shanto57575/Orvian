# Orvian Business Data Foundation, Document RAG & Hybrid AI Tool Calling

## Overview
Orvian provides an AI Operations Analyst combining structured financial records with account-scoped company policy documents:
- An isolated account/tenant layer separating customer, financial, and policy document records.
- Deterministic synthetic business data (40 customers, ~480 invoices, ~480 payments).
- Five fictional company policy documents (~20 chunks) stored in Neon PostgreSQL with `pgvector` embeddings (`text-embedding-3-small`, 1536 dimensions).
- Strongly typed, read-only business and document retrieval services.
- Six strictly defined AI tools (5 SQL business tools + 1 policy RAG tool) with Pydantic validation and zero arbitrary SQL.
- A protected `/api/v1/chat` endpoint (and its streaming twin `/api/v1/chat/stream`) orchestrating the configured LLM providers with bounded tool execution, verified citations, and safe fallbacks.

## Architecture

```
User -> /api/v1/chat (FastAPI)
          |
          +--> Auth Guards: require_verified_user, validate_csrf, rate limiter
          +--> Safe Check: account_id is None -> returns no_data immediately
          +--> Read-Only DB Session: SET TRANSACTION READ ONLY (PostgreSQL)
          +--> Orchestrator (run_chat):
                 |
                 +--> OpenAIChatClient (gpt-4o-mini, temp=0, strict=True)
                 +--> Tool Dispatcher:
                        - get_revenue_summary       (SQL)
                        - list_unpaid_invoices      (SQL)
                        - get_customer_summary      (SQL)
                        - search_customers          (SQL)
                        - get_monthly_trend         (SQL)
                        - search_policy_documents   (pgvector RAG)
                 +--> BusinessDataService & DocumentRetrievalService:
                        - Scoped to user's account_id
                        - Integer cent arithmetic (BigInteger)
                        - Parameterized SQLAlchemy Core + pgvector cosine distance
                 +--> Citation & Grounding Verifier:
                        - Strips unverified citation tags
                        - Blocks ungrounded monetary or record claims
```

## Chat API: streaming, conversation memory, cost

Both endpoints take the same body and return the same verified `ChatResponse`; the web app
uses the streaming one.

- `POST /api/v1/chat`: one JSON response once the answer is complete.
- `POST /api/v1/chat/stream`: Server-Sent Events, one JSON object per `data:` line.
  - `{"type":"step","tool":"list_unpaid_invoices"}` when a lookup starts.
  - `{"type":"delta","text":"..."}` answer text as the model writes it. Text is streamed
    only after a database tool has returned data this turn; citation tags that were not retrieved this turn are removed as they
    stream, and grouped tags (`[DOC-A#C01, DOC-A#C03]`) are split into one tag per ID.
  - `{"type":"reset"}` discard the streamed text: it was a preamble before more lookups,
    or it stated an amount no tool returned and is being rewritten (once).
  - `{"type":"final","response":{...ChatResponse}}` the verified answer, which replaces
    everything streamed. Always the last event unless an error occurs.
  - `{"type":"error","code":"...","message":"...","correlation_id":"..."}`.
  - Auth, CSRF and rate limits are the same as `/api/v1/chat`. The work stops when the
    client disconnects. All three providers (Gemini, Groq, OpenAI) stream with tools
    bound; fallback to the next provider happens only before any text was sent.
- `history` (optional): up to 20 earlier `{role: "user"|"assistant", content}` turns, each
  at most 8,000 characters. The server uses only the last 6, trimmed to 1,500 characters
  each, so follow-ups such as "give me a short summary" have context. History is context,
  not a data source: the prompt requires tools to be called again for every figure, and
  the grounding check ignores figures that appear only in history.
- `usage.estimated_cost_usd` is `null` when the model has no entry in
  `app/ai/pricing.py`; the UI shows "Not available for this model" instead of `$0`.

The answer card shows the answer as Markdown (no raw HTML, no images), numbered citation
markers that open the cited policy excerpt, a plain-language "Based on" list built from
the tool results (period, totals, the invoices behind them), and a closed "Details"
section with model, response time, tokens, cost and request ID.

## Data Model

- **`accounts`**: Tenant boundary (`id`, `name`, `slug`, `is_demo`, `currency`, `created_at`).
- **`users`**: Added nullable `account_id` foreign key with `ON DELETE SET NULL`. Users without an account are safely served empty answers without LLM invocation.
- **`customers`**: Synthetic accounts-receivable customers (`external_ref`, `name`, `email`, `industry`, `country`, `segment`).
  - Constraint: `UNIQUE(account_id, external_ref)` and `UNIQUE(account_id, id)`.
- **`invoices`**: Accounts-receivable invoices (`invoice_number`, `issue_date`, `due_date`, `currency`, `subtotal_cents`, `tax_cents`, `total_cents`, `status`, `disputed_on`, `dispute_reason`).
  - Constraint: Composite foreign key `FOREIGN KEY(account_id, customer_id) REFERENCES customers(account_id, id)` ensures cross-tenant invoice linkage is rejected at the database level.
  - Checks: `subtotal_cents >= 0`, `tax_cents >= 0`, `total_cents = subtotal_cents + tax_cents`, `due_date >= issue_date`, `status IN ('open', 'paid', 'void')`; `disputed_on` and `dispute_reason` are set together, `disputed_on >= issue_date`, `dispute_reason IN ('pricing', 'duplicate_billing', 'tax_error', 'short_shipment', 'damaged_goods')` (migration 0006).
  - A dispute is a flag on the invoice, not a status: a disputed invoice is still unpaid, so it stays in outstanding balances and aging.
- **`payments`**: Applied cash payments (`amount_cents`, `paid_on`, `method`).
  - Constraint: Composite foreign key `FOREIGN KEY(account_id, invoice_id) REFERENCES invoices(account_id, id)`.
  - Checks: `amount_cents > 0`, `method IN ('bank_transfer', 'card', 'ach', 'check')`.
- **`policy_documents`**: Account-scoped company policy documents (`doc_key`, `title`, `category`, `version`, `effective_date`, `filename`, `checksum_sha256`).
  - Constraint: `UNIQUE(account_id, doc_key)` and `UNIQUE(account_id, id)`.
- **`document_chunks`**: Section-level chunks with pgvector embeddings (`chunk_id`, `chunk_index`, `section_title`, `page_number`, `content`, `token_count`, `embedding VECTOR(1536)`).
  - Constraint: Composite foreign key `FOREIGN KEY(account_id, document_id) REFERENCES policy_documents(account_id, id)` and `HNSW (embedding vector_cosine_ops)` index.

## Synthetic Data & Document Seeding

1. **Business Data Seed (`backend/scripts/seed_business_data.py`)**:
   - Uses a fixed seed (default `42`). The anchor date is the snapshot's "today": the newest invoices are issued just
     before it. It defaults to `DEMO_AS_OF_DATE` when set, otherwise today's UTC date (`--anchor-date` overrides).
   - The same seed and anchor produce identical UUID5 identifiers and rows across runs.
   - Mix (default seed): 40 hand-written fictional customers (US, CA, GB, AU; small business to enterprise), ~500
     invoices over 18 months, mostly paid, ~40 open with about a quarter partly paid, a few void. Payer profiles
     range from prompt to delinquent, so every aging bucket is populated. Emails use the reserved `example.com`.
   - Five recent open invoices are disputed, one per reason, each filed 2-14 days after issue (inside the 15-day
     window of `DOC-REFUNDS`).
   - **Keep the demo fresh:** set `DEMO_AS_OF_DATE` on the API to the anchor used for seeding. Demo accounts are then
     answered as of that date (aging, "this month"), so the snapshot never goes stale. Non-demo accounts always use
     the real date. Without it, re-seed occasionally; aging otherwise drifts as real days pass.
2. **Policy Document Seed (`backend/scripts/seed_documents.py`)**:
   - Parses the 5 Markdown policy documents in `backend/data/policies/`, chunks by section, generates embeddings, and upserts idempotently using `checksum_sha256`.

### Seeding Commands (from `backend/`):
```bash
# Seed business records and link to a verified user account
uv run python -m scripts.seed_business_data --member you@example.com

# Ingest company policy documents into the demo account
uv run python -m scripts.seed_documents
```

## Approved AI Tools

| Tool Name | Purpose | Parameters |
|-----------|---------|------------|
| `get_revenue_summary` | Invoiced revenue vs collected cash by currency for a date range | `start_date`, `end_date` |
| `list_unpaid_invoices` | Open/overdue invoices with dispute flags, aging breakdown (1-30, 31-60, 61-90, 90+), totals incl. disputed | `overdue_only`, `min_days_overdue`, `customer_ref`, `disputed_only`, `limit` (max 50) |
| `get_customer_summary` | Customer lifetime invoiced, collected, outstanding, overdue and disputed amounts | `customer_ref` |
| `search_customers` | Search customers by name or reference substring | `query` (max 100 chars), `limit` (max 10) |
| `get_monthly_trend` | Month-by-month invoiced and collected totals | `months` (max 24), `end_month` |
| `search_policy_documents` | Semantic + lexical search over account-scoped company policy documents | `query` (max 300 chars), `category`, `top_k` (max 8) |

## Safety & Invariants

1. **No Model SQL**: The model cannot provide SQL queries, table names, or raw filters. Every report is executed through precompiled SQLAlchemy expressions.
2. **Account Isolation**: `account_id` is supplied exclusively by the authenticated user's session and injected into `BusinessDataService` and `DocumentRetrievalService`. AI tool arguments forbid `account_id`.
3. **Integer Cents**: All money columns and calculations use exact integer cents to eliminate floating-point inaccuracies. Formatted as `Decimal` strings in API outputs.
4. **Bounded Iterations & Tokens**: Orchestration caps at `LLM_MAX_TOOL_ITERATIONS=5`, `LLM_MAX_TOOL_CALLS=8`, and `LLM_MAX_INPUT_TOKENS_PER_REQUEST=16000`.
5. **Anti-Hallucination & Citation Verification**: Any answer claiming account-specific monetary figures or invoice/customer IDs without executing SQL tools is replaced with a safe refusal, and any citation tag not present in the turn's retrieved chunks is stripped.
6. **Production Protection**: Both seed scripts refuse execution if `ENVIRONMENT=production`.
