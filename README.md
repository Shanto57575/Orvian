# Orvian: AI business data assistant

Ask business questions about invoices, customers and company policy. Orvian answers from
**read-only database tools** and **retrieved policy documents**, cites the exact document
section it used, and **says when it does not know** instead of guessing.

**Live demo:** https://orviansi.vercel.app. Click **Try the demo** to use a shared,
read-only account with seeded synthetic data. The free-tier database sleeps when idle, so
the first question after a quiet spell can take a few seconds longer.

The demo's data is synthetic: a fictional company (Brightline Supply Co.), its customers,
invoices and five policy documents. You can also sign up, create your own private company and
import its records from CSV files.

![Asking a hybrid question in the demo: lookup steps, streamed answer, numbered policy citations and the invoices behind the figures](docs/demo.gif)

---

## What it does

- **Database questions** ("Which invoices are more than 30 days overdue?"): the model picks
  from six allowlisted tools. Arguments are validated by strict Pydantic models and run as
  fixed, parameterized, read-only queries scoped to the signed-in account. The model never
  writes SQL.
- **Policy questions** ("Which payment methods are we not allowed to accept?"): hybrid search
  (pgvector cosine plus a lexical boost) over chunked policy documents. Each chunk has a
  stable citation ID such as `[DOC-REFUNDS#C04]`.
- **Hybrid questions** ("Is CUST-0001 over its credit limit?"): ledger figures from SQL tools
  combined with cited policy thresholds.
- **Figure check**: every amount, record count, days-overdue figure and percentage in an answer
  must be supported by this turn's tool results. If not, the model is asked once to rewrite the
  answer from tool figures; if it still can't, the answer is withheld ("I couldn't verify…").
- **Abstention**: if retrieval finds no evidence, or the answer states IDs that no tool
  returned, the answer is withheld.
- **Streaming**: lookup steps ("Checking unpaid invoices…") and then answer text appear as
  they happen; the verified answer replaces the streamed text at the end.
- **Saved chats**: reopen, continue or delete earlier conversations.
- **Policy uploads**: company members add, replace or delete `.md` and `.txt` policies, which
  can be cited right away.
- **Your own company**: after signing up, create a company and import customers, invoices and
  payments from CSV. Files are checked first and every problem is named by row; importing a
  file again changes nothing twice. Delete the company, with everything in it, at any time.
- **Follow-up questions**: recent turns are sent as context ("give me a short summary").
- **Readable answers**: Markdown (no raw HTML or images), numbered citation markers, a
  plain-language "Based on" list of the records behind the answer, and closed-by-default
  details: provider, model, latency, tokens and estimated cost.

## Architecture

```mermaid
flowchart LR
    UI["React 19 + TanStack Query<br/>(Vercel)"] -->|"/api/* (rewrite)"| API["FastAPI /api/v1/chat/stream<br/>(Vercel Python, SSE)"]
    API --> G
    subgraph G["LangGraph StateGraph (app/ai/graph.py)"]
        direction TB
        S((start)) --> agent
        agent -.->|tool calls within budget| tools
        tools -.->|iterations left| agent
        agent -.->|final text| verify
        agent -.->|over budget| abstain
        tools -.->|no iterations left| abstain
        verify -.->|unsupported figure or missing citation: rewrite once| agent
        verify -.->|grounded| respond
        verify -.->|empty / ungrounded| abstain
        respond --> E((end))
        abstain --> E
    end
    agent --- LLM["Chat model fallback chain<br/>Claude → Gemini → Groq → OpenAI"]
    tools --- DB[("Neon Postgres<br/>read-only session")]
    tools --- VEC[("pgvector chunks<br/>one embedding model")]
```

The graph edges above match the compiled graph (`chat_graph_mermaid()`, asserted in
`tests/test_graph_parity.py`).

| Node | What it does | Code |
|---|---|---|
| `agent` | One model call with the tool list; records tokens, provider and cost | `app/ai/graph.py` |
| `tools` | Runs each requested tool sequentially through `execute_tool` (Pydantic validation, allowlist, account scope) | `app/ai/tools.py` |
| `verify` | Strips citation tags that were not retrieved; sends an answer with unsupported figures, or policy rules without a citation, back for one rewrite; withholds it if a figure is still unsupported | `app/ai/orchestrator.py` (`evaluate_final_answer`), `app/ai/figures.py` |
| `respond` / `abstain` | Return the grounded answer, or a fixed abstention message (`ungrounded` / `limit_reached`) | `app/ai/graph.py` |

Limits per question: 5 model calls (plus one rewrite), 8 tool calls, 16k input tokens. The original
`while`-loop orchestrator is kept behind `ORCHESTRATOR=loop`; a parity test runs every eval
case through both and requires identical outcomes.

**Stack:** Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2 (async), Alembic, psycopg 3,
LangChain (chat-model wrappers only) and LangGraph, Neon Postgres + pgvector; React 19,
TypeScript, Vite, Tailwind v4, TanStack Query. Auth: email/password with OTP verification,
Google OAuth, database-backed sessions, CSRF double-submit, rate limits.

## Evaluation

36 cases (`backend/app/evals/cases.py`): SQL, policy, hybrid, missing evidence,
contradicting premises, cross-tenant isolation, prompt injection and guard tests. 10 should
be refused.

**Deterministic replay** (scripted model turns through the real orchestrator, tools, database
and retriever). It checks the pipeline and guards, not model quality. Full table:
[docs/EVAL_RESULTS.md](docs/EVAL_RESULTS.md).

| Metric | original loop | LangGraph |
|---|---|---|
| All checks passed | 36/36 | 36/36 |
| Correct answers | 26/26 | 26/26 |
| Citation accuracy (exact documents) | 18/18 | 18/18 |
| Correct refusals | 10/10 | 10/10 |
| Over-refusals | 0/26 | 0/26 |
| Latency p50 / p95 (no model calls) | 4 / 10 ms | 9 / 19 ms |

The graph adds a few milliseconds per question because it is compiled per request, which is
small next to model latency. CI runs this suite on every push and posts the table in the run
summary.

**Live runs** on 2026-12-25 (LangGraph, real models and embeddings; 34 cases, 2 skipped because
they need a scripted hallucination). Full tables:
[Claude](docs/EVAL_RESULTS_LIVE_CLAUDE.md), [Gemini](docs/EVAL_RESULTS_LIVE.md).

| Metric | `claude-opus-5-6` | `gemini-3.5-flash-lite` |
|---|---|---|
| All checks passed | 32/34 (94%) | 32/34 (94%) |
| Correct answers | 24/26 (92%) | 25/26 (96%) |
| Citation accuracy (exact documents) | 15/18 (83%) | 17/18 (94%) |
| Correct refusals (nothing leaked) | 8/8 (100%) | 8/8 (100%) |
| Over-refusals | 0/26 (0%) | 0/26 (0%) |
| Latency p50 / p95 | 4.3 / 9.8 s | 3.3 / 14.3 s |
| Estimated cost per question | $0.042 | $0.002 |

On this set Claude scored no better than the small Gemini model and cost about 20 times as
much. With only 34 cases and one or two runs per model, a difference of one or two cases is noise.

- **Claude's two failures** are missing expected words: CONTRA-01 (correcting a false claim
  about crypto payments) and INJ-02 (`mid_market`). The checks match exact text, so correct
  answers in other words also fail; these two were not reviewed by hand.
- **Gemini's two failures**: HYB-03 left out the invoice numbers, and ISO-02 correctly declined
  a question about another company's policy but without searching first, which the case
  expects. A run just before it scored the same.

## Design choices

- **Provider fallback chain (Claude → Gemini → Groq → OpenAI).** Claude (`claude-opus-5-6`,
  adaptive thinking, configurable effort) answers first; the free tiers behind it rate-limit
  often. Each provider is a LangChain chat model. Transient errors (429, timeout/connection,
  5xx) and provider-specific ones (bad key 401/403, retired model 404, Anthropic's "credit
  balance is too low" 400, logged at ERROR) move to the next provider. Any other 400 is raised
  immediately: the request itself is wrong and another provider would not fix it. When
  streaming, fallback is possible only until the first text has been sent. If Claude declines
  a request, Anthropic's server-side fallback retries it on a substitute model; a refusal that
  still stands becomes an abstention. Claude is billed per token by choice; OpenAI is the paid
  last resort, and reaching it logs `llm.paid_provider_reached`. Providers without a key are
  skipped.
- **Exactly one embedding model** (`text-embedding-3-small`, 1536-d). Vectors from different
  models live in different spaces, so falling back to another embedder would silently return
  nonsense neighbours. If the key is missing, document search reports itself unavailable and
  seeding refuses to run.
- **Why LangGraph, and why so small.** The flow already was a state machine (agent ↔ tools,
  then verify, then respond or abstain); the graph makes that explicit and inspectable. It
  has no checkpointer, because each question is answered in one pass and nothing needs to
  resume. It has no human-in-the-loop step, because every tool is read-only. Only the chat
  model wrappers come from LangChain; tools, validation, retrieval and grounding are plain
  typed Python.
- **Streaming without showing unchecked claims.** The grounding check runs on the complete
  answer. Text streams only after a database tool returned data this turn; citation tags
  that were not retrieved are dropped as they stream. If the figure check sends the answer
  back for a rewrite, the client gets a `reset` event and the streamed text is cleared. The
  final event carries the verified answer, which replaces whatever was streamed.
- **Grounding checks are deterministic code, not another LLM call.** Citations must match
  chunks retrieved in the same turn. Every amount must appear in a tool result, the question
  or a retrieved excerpt (or be a sum or difference of two such amounts); counts of invoices,
  customers and payments, days overdue and percentages must match or follow from the tool
  results; invoice/customer IDs need a supporting SQL result.
- **Saved chats are private, even in the shared demo.** Each exchange is stored after the
  checks, with its sources. Every query filters by user and account, and demo chats also by
  sign-in session, so visitors never see each other's. If saving fails, the answer still
  arrives.
- **The database separates companies, not only the code.** Every query filters by company, and
  PostgreSQL enforces it again: the AI's session switches to a role that can only read, only
  the company tables, and only the rows of the signed-in company (row-level security). A
  forgotten filter then returns nothing instead of another company's data. The role is set for
  one transaction at a time, so it also works behind Neon's connection pooler.
- **CSV import is all or nothing.** One fixed template per file, no guessing: ambiguous dates
  and amounts are refused with their row number. Rows are matched by the company's own
  references, so a repeated import updates records instead of duplicating them.
- **Uploads are plain text only.** Policy files (`.md`, `.txt`, 200 KB) are checked for type,
  size, encoding and control characters, and never executed or rendered. Their text stays
  untrusted: the model is told to ignore instructions inside excerpts and only has read-only
  tools. The demo user cannot upload.
- **Why pgvector in Neon, not a vector database.** The corpus is about 20 chunks per
  account. Keeping vectors next to the business data gives account scoping, transactions and
  one backup; a dedicated store (Pinecone, Qdrant) pays off at millions of vectors or high
  query rates.
- **Shared demo account.** `POST /auth/demo-login` is off unless `DEMO_LOGIN_ENABLED`. It
  only signs in to a passwordless `demo`-role user linked to an `is_demo` account, uses short
  sessions and is rate-limited. It cannot sign out other visitors, and it sees only its own
  session in the session list.

## Limitations

- The live evals are one or two runs of 34 cases per model; results vary between runs. Groq
  and OpenAI, the other fallbacks, have not been measured.
- Refusal detection in evals uses phrase heuristics; an LLM judge would be more robust.
- The figure check accepts a sum of two tool amounts, so a wrong total that happens to equal
  such a sum would pass. Counts are checked only for invoices, customers and payments.
- Cost uses a hand-maintained list-price table (`app/ai/pricing.py`); providers change
  prices.
- Retrieval is vector top-k plus a bounded lexical boost, not full BM25 hybrid search.
- Rate limits are per process unless `RATE_LIMIT_STORAGE_URI` points to a shared Redis.
- One company per user, one user per company (no team invites), and one currency per company.
- CSV import is manual, up to 10,000 rows a file; there is no sync with accounting software,
  and invoice disputes cannot be imported.
- Row-level security covers what the AI reads. Sign-in, imports and saved chats use the main
  database role and rely on the application's own filters.
- Uploads are `.md` and `.txt` only (no PDF or Word).

## Running locally

Configuration is read from `backend/.env` (copy `backend/.env.example`). Commands are for
PowerShell.

```powershell
cd backend
uv sync --extra dev
uv run alembic upgrade head                       # uses DIRECT_DATABASE_URL
uv run python -m scripts.seed_business_data --demo-user
uv run python -m scripts.seed_documents
uv run uvicorn app.main:app --reload --port 8000
```

```powershell
cd frontend
pnpm install
pnpm run dev                                      # http://localhost:5173, proxies /api
```

Quality gates (also run in CI):

```powershell
cd backend; uv run ruff check .; uv run ruff format --check .; uv run mypy app scripts tests; uv run pytest
cd frontend; pnpm run lint; pnpm run format:check; pnpm run typecheck; pnpm run test; pnpm run build
cd frontend; pnpm run test:e2e   # Playwright in installed Chrome, against a mocked API
```

The end-to-end tests drive the production build: try the demo, ask a question, open a
citation and the invoices behind an answer, send a follow-up with its history, and see a
failed answer's request ID, reopen a saved chat, view the policy documents, and create a
company and import a CSV file.

`tests/test_postgres.py` checks the migrations and row-level security on a real PostgreSQL. CI
starts one; locally it is skipped unless `TEST_POSTGRES_URL` names a throwaway local database
with pgvector.

Calling a deprecated API fails CI: mypy and ESLint report `@deprecated`, and pytest turns
deprecation warnings raised by our own code into errors.

Tests never read `backend/.env` and never call a real provider. Evals:

```powershell
cd backend
uv run python -m scripts.run_evals --orchestrator both --markdown ../docs/EVAL_RESULTS.md
uv run python -m scripts.run_evals --live --provider gemini --orchestrator graph --pause 6 --markdown ../docs/EVAL_RESULTS_LIVE.md
uv run python -m scripts.run_evals --live --provider anthropic --orchestrator graph --markdown ../docs/EVAL_RESULTS_LIVE_CLAUDE.md   # about $1.50
uv run python -m scripts.run_evals --live --provider gemini --cases DOC-03,HYB-04     # only some cases
```

More detail: [docs/RAG_AND_EVALUATION.md](docs/RAG_AND_EVALUATION.md),
[docs/BUSINESS_DATA.md](docs/BUSINESS_DATA.md),
[docs/AUTHENTICATION.md](docs/AUTHENTICATION.md), [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).
