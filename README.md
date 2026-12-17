# Orvian: AI business data assistant

Ask business questions about invoices, customers and company policy. Orvian answers from
**read-only database tools** and **retrieved policy documents**, cites the exact document
section it used, and **says when it does not know** instead of guessing.

**Live demo:** https://orviansi.vercel.app. Click **Try the demo** to use a shared,
read-only account with seeded synthetic data. The free-tier database sleeps when idle, so
the first question after a quiet spell can take a few seconds longer.

All data is synthetic: a fictional company (Brightline Supply Co.), its customers,
invoices and five policy documents.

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
- **Figure check**: every amount in an answer must come from this turn's tool results (or
  be a sum or difference of two of them). If not, the model is asked once to rewrite the
  answer from tool figures; if it still can't, the answer is withheld ("I couldn't verify…").
- **Abstention**: if retrieval finds no evidence, or the answer states IDs that no tool
  returned, the answer is withheld.
- **Streaming**: lookup steps ("Checking unpaid invoices…") and then answer text appear as
  they happen; the verified answer replaces the streamed text at the end.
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
        verify -.->|unsupported amount: rewrite once| agent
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
| `verify` | Strips citation tags that were not retrieved; sends an answer with unsupported amounts back for one rewrite, then withholds it | `app/ai/orchestrator.py` (`evaluate_final_answer`, `unsupported_figures`) |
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

**Live run** (`gemini-3.5-flash-lite`, LangGraph, real embeddings; 34 cases, 2 skipped
because they need a scripted hallucination). Full table:
[docs/EVAL_RESULTS_LIVE.md](docs/EVAL_RESULTS_LIVE.md).

| Metric | Result |
|---|---|
| All checks passed | 30/34 (88%) |
| Correct answers | 22/26 (85%) |
| Citation accuracy (exact documents) | 14/18 (78%) |
| Correct refusals (nothing leaked) | 8/8 (100%) |
| Over-refusals | 2/26 (8%) |
| Latency p50 / p95 | 5.6 / 25.5 s |

Of the four failures, one (DOC-03) was a Gemini server error before the app could answer;
it still counts as a failure. The other three are the small model leaving out an expected
figure or citation, not leaks. Gemini was slow during this run, so latency is higher than
usual; an earlier run of the same model measured p50 2.3 s / p95 3.9 s.

## Design choices

- **Provider fallback chain (Claude → Gemini → Groq → OpenAI).** Claude (`claude-opus-5-5`,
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
  or a retrieved excerpt (or be a sum or difference of two such amounts); invoice/customer
  IDs need a supporting SQL result.
- **Why pgvector in Neon, not a vector database.** The corpus is about 20 chunks per
  account. Keeping vectors next to the business data gives account scoping, transactions and
  one backup; a dedicated store (Pinecone, Qdrant) pays off at millions of vectors or high
  query rates.
- **Shared demo account.** `POST /auth/demo-login` is off unless `DEMO_LOGIN_ENABLED`. It
  only signs in to a passwordless `demo`-role user linked to an `is_demo` account, uses short
  sessions and is rate-limited. It cannot sign out other visitors, and it sees only its own
  session in the session list.

## Limitations

- The live eval is one run of one small model (see above); results vary between runs.
- Refusal detection in evals uses phrase heuristics; an LLM judge would be more robust.
- The figure check covers amounts, not counts or percentages; a sum of two tool amounts is
  accepted, so a wrong total that happens to equal such a sum would pass.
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
cd frontend; pnpm run test:e2e   # Playwright in installed Chrome, against a mocked API
```

The end-to-end tests drive the production build: try the demo, ask a question, open a
citation and the invoices behind an answer, send a follow-up with its history, and see a
failed answer's request ID.

Tests never read `backend/.env` and never call a real provider. Evals:

```powershell
cd backend
uv run python -m scripts.run_evals --orchestrator both --markdown ../docs/EVAL_RESULTS.md
uv run python -m scripts.run_evals --live --provider gemini --orchestrator both --pause 6 --markdown ../docs/EVAL_RESULTS_LIVE.md
```

More detail: [docs/RAG_AND_EVALUATION.md](docs/RAG_AND_EVALUATION.md),
[docs/BUSINESS_DATA.md](docs/BUSINESS_DATA.md),
[docs/AUTHENTICATION.md](docs/AUTHENTICATION.md), [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).
