# Orvian: AI business data assistant

Ask business questions about invoices, customers and company policy. Orvian answers from
**read-only database tools** and **retrieved policy documents**, cites the exact document
section it used, and **says when it does not know** instead of guessing.

**Live demo:** https://orviansi.vercel.app. Click **Try the demo** to use a shared,
read-only account with seeded synthetic data. The free-tier API sleeps when idle, so the
first request can take up to a minute; the page shows "Waking server…" meanwhile.

All data is synthetic: a fictional company (Brightline Supply Co.), its customers,
invoices and five policy documents.

---

## What it does

- **Database questions** ("Which invoices are more than 30 days overdue?"): the model picks
  from six allowlisted tools. Arguments are validated by strict Pydantic models and run as
  fixed, parameterized, read-only queries scoped to the signed-in account. The model never
  writes SQL.
- **Policy questions** ("Who approves a 10,000 USD refund?"): hybrid search
  (pgvector cosine plus a lexical boost) over chunked policy documents. Each chunk has a
  stable citation ID such as `[DOC-REFUNDS#C04]`.
- **Hybrid questions** ("Is CUST-0001 over its credit limit?"): ledger figures from SQL tools
  combined with cited policy thresholds.
- **Abstention**: if retrieval finds no evidence, or the answer states amounts/IDs that no
  tool returned, the answer is withheld ("I couldn't verify…").
- **Per-answer telemetry**: the provider and model that answered, latency, tokens, and the
  estimated cost at paid-plan prices.

## Architecture

```mermaid
flowchart LR
    UI["React 19 + TanStack Query<br/>(Vercel)"] -->|"/api/* (rewrite)"| API["FastAPI /api/v1/chat<br/>(Render)"]
    API --> G
    subgraph G["LangGraph StateGraph (app/ai/graph.py)"]
        direction TB
        S((start)) --> agent
        agent -.->|tool calls within budget| tools
        tools -.->|iterations left| agent
        agent -.->|final text| verify
        agent -.->|over budget| abstain
        tools -.->|no iterations left| abstain
        verify -.->|grounded| respond
        verify -.->|empty / ungrounded| abstain
        respond --> E((end))
        abstain --> E
    end
    agent --- LLM["Chat model fallback chain<br/>Gemini → Groq → OpenAI"]
    tools --- DB[("Neon Postgres<br/>read-only session")]
    tools --- VEC[("pgvector chunks<br/>one embedding model")]
```

The graph edges above match the compiled graph (`chat_graph_mermaid()`, asserted in
`tests/test_graph_parity.py`).

| Node | What it does | Code |
|---|---|---|
| `agent` | One model call with the tool list; records tokens, provider and cost | `app/ai/graph.py` |
| `tools` | Runs each requested tool sequentially through `execute_tool` (Pydantic validation, allowlist, account scope) | `app/ai/tools.py` |
| `verify` | Strips citation tags that were not retrieved; withholds answers with unsupported amounts/IDs | `app/ai/orchestrator.py` (`evaluate_final_answer`) |
| `respond` / `abstain` | Return the grounded answer, or a fixed abstention message (`ungrounded` / `limit_reached`) | `app/ai/graph.py` |

Limits per question: 5 model calls, 8 tool calls, 16k input tokens. The original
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
| Latency p50 / p95 (no model calls) | 12 / 36 ms | 39 / 61 ms |

The graph adds about 25 ms per question because it is compiled per request, which is small
next to model latency.

**Live run on Gemini: not run yet.** It needs API keys; until then
[docs/EVAL_RESULTS_LIVE.md](docs/EVAL_RESULTS_LIVE.md) holds the command and no numbers.
That run reports the same metrics plus p50/p95 latency and estimated cost per question.

## Design choices

- **Provider fallback chain (Gemini → Groq → OpenAI).** Free tiers rate-limit often. Each
  provider is a LangChain chat model, and they are chained with `.with_fallbacks()`. Only
  transient errors (429, timeout/connection, 5xx) move to the next provider. A 400 or an auth
  error is raised immediately, because another provider would not fix it and switching would
  hide the bug. OpenAI is the only paid provider, and reaching it logs
  `llm.paid_provider_reached`. Providers without a key are skipped.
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
- **No streaming.** The grounding check runs on the *complete* answer and can withhold it.
  Streaming tokens would show text that might then be retracted. Showing progress events
  ("searching policies…") would be compatible, but is not built.
- **Grounding checks are deterministic code, not another LLM call.** Citations must match
  chunks retrieved in the same turn. Monetary amounts and invoice/customer IDs need a
  supporting SQL tool result, or must appear verbatim in the retrieved excerpts.
- **Shared demo account.** `POST /auth/demo-login` is off unless `DEMO_LOGIN_ENABLED`. It
  only signs in to a passwordless `demo`-role user linked to an `is_demo` account, uses short
  sessions and is rate-limited. It cannot sign out other visitors, and it sees only its own
  session in the session list.

## Limitations

- The live-model eval has not been run yet, so there are no model-quality numbers (see above).
- Refusal detection in evals uses phrase heuristics; an LLM judge would be more robust.
- The grounding guard does not check arithmetic the model derives itself, such as sums of
  tool values.
- Cost uses a hand-maintained list-price table (`app/ai/pricing.py`); providers change
  prices.
- Retrieval is vector top-k plus a bounded lexical boost, not full BM25 hybrid search.
- Rate limits are in-memory, per process. Multiple workers would need Redis.
- Policy documents are seeded by script; there is no upload UI.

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
cd backend; uv run ruff check .; uv run ruff format --check .; uv run mypy app tests; uv run pytest
cd frontend; pnpm run lint; pnpm run format:check; pnpm run typecheck; pnpm run test; pnpm run build
```

Tests never read `backend/.env` and never call a real provider. Evals:

```powershell
cd backend
uv run python -m scripts.run_evals --orchestrator both --markdown ../docs/EVAL_RESULTS.md
uv run python -m scripts.run_evals --live --provider gemini --orchestrator both --pause 6 --markdown ../docs/EVAL_RESULTS_LIVE.md
```

More detail: [docs/RAG_AND_EVALUATION.md](docs/RAG_AND_EVALUATION.md),
[docs/BUSINESS_DATA.md](docs/BUSINESS_DATA.md),
[docs/AUTHENTICATION.md](docs/AUTHENTICATION.md), [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).
