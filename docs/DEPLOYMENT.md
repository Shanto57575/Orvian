# Deployment

| Part | Host | Source |
|---|---|---|
| Frontend (React build) | Vercel, https://orviansi.vercel.app | `frontend/`, built by Vercel on push to `main` |
| API (FastAPI) | Render web service, https://orvian-ovbw.onrender.com | `backend/` |
| Database | Neon Postgres + pgvector | migrations in `backend/alembic/versions` |

The browser calls only the Vercel origin. `frontend/vercel.json` rewrites `/api/*` to Render,
so session and CSRF cookies are first-party and `SameSite=Lax` works. All other paths fall back to
`index.html`.

## Status when this document was written (2026-12-09)

- `main` was pushed to GitHub, which triggers the Vercel build.
- The live Render API was **stale**. `GET /openapi.json` listed only auth and health routes, with
  no `/api/v1/chat`, even though `main` has had that route since 23 October. Render is either not
  auto-deploying from `main`, or its builds are failing. Item 4 below fixes this.
- The database in the local `backend/.env` is at migration `0005_document_rag`; `main` now adds
  `0006_invoice_disputes`, so item 2 must run `upgrade head` before re-seeding. Item 2
  checks that this is the same database Render uses.

## Owner checklist

Do these in order. Each item says **where** it is done. Values are never written here, only
variable names.

1. **Neon dashboard**: open the project and copy two connection strings for the production branch:
   the **pooled** string (host contains `-pooler`) and the **direct** string. Both must end in
   `sslmode=require`. Confirm `vector` appears under Extensions (migration 0005 also runs
   `CREATE EXTENSION IF NOT EXISTS vector`).

2. **Laptop terminal** (PowerShell, in `backend/`): point a shell at the production database and
   apply migrations. Process environment variables override `backend/.env`.
   ```powershell
   $env:DATABASE_URL = "<pooled string>"
   $env:DIRECT_DATABASE_URL = "<direct string>"
   uv run alembic current        # expect: 0006_invoice_disputes (head)
   uv run alembic upgrade head   # if not at head; 0004-0006 are additive (0006 adds two nullable columns)
   ```
   Do this **before** item 4: the new API code reads the 0006 columns, so deploying it to an
   unmigrated database breaks invoice questions.

3. **Laptop terminal**, same shell: seed the synthetic company, the shared demo user and the
   policy documents. The seed scripts refuse `ENVIRONMENT=production`, so set `development` for
   this shell only. `seed_documents` needs `OPENAI_API_KEY`, because the one embedding model is
   OpenAI's. `--force` re-embeds any chunks written by the old offline fallback.
   ```powershell
   $env:ENVIRONMENT = "development"
   $env:DEMO_AS_OF_DATE = "<YYYY-MM-DD>"   # e.g. today; set the same value on Render (item 5)
   $env:OPENAI_API_KEY = "<key>"
   uv run python -m scripts.seed_business_data --demo-user
   uv run python -m scripts.seed_documents --force
   ```
   Both scripts are idempotent. The business seed replaces only the demo account's customers,
   invoices and payments, and never deletes users or sessions. Close the shell afterwards.

4. **Render dashboard**, in the `orvian-ovbw` web service:
   - **Settings**:
     - Root Directory: `backend`
     - Branch: `main`
     - Auto-Deploy: **Yes**
   - **Build Command**: `pip install uv && uv sync --frozen`
     (this installs runtime dependencies only; dev tools are an optional extra).
   - **Start Command**:
     `uv run --no-sync uvicorn app.main:app --host 0.0.0.0 --port $PORT`
   - **Environment**: set the variables listed below, then **Manual Deploy → Deploy latest
     commit**. Check that the deploy log shows the latest commit hash from `main`.
   - If a deploy fails, the **Events/Logs** tab shows why. Likely causes are a missing variable,
     or Python other than 3.12; set `PYTHON_VERSION` to `3.12.8`.

5. **Render dashboard → Environment**: the variables Render needs (names only).

   | Variable | Notes |
   |---|---|
   | `ENVIRONMENT` | `production`. Forces secure cookies and needs a strong secret key. |
   | `PYTHON_VERSION` | `3.12.8` |
   | `DATABASE_URL` | Neon **pooled** string, `sslmode=require` |
   | `DIRECT_DATABASE_URL` | Neon **direct** string. Used only by Alembic, but harmless to set. |
   | `AUTH_SECRET_KEY` | 32 or more random characters. Startup fails without it in production. |
   | `FRONTEND_URL` | `https://orviansi.vercel.app` |
   | `CORS_ORIGINS` | JSON list: `["https://orviansi.vercel.app"]` |
   | `SESSION_COOKIE_SAMESITE` | `lax` (the cookies are first-party through the rewrite) |
   | `LLM_PROVIDERS` | `gemini,groq,openai`. Providers without a key are skipped. |
   | `GEMINI_API_KEY`, `GEMINI_MODEL` | Free key from Google AI Studio. Model defaults to `gemini-3.5-flash-lite`. |
   | `GROQ_API_KEY`, `GROQ_MODEL` | Free key from the Groq console. Model defaults to `openai/gpt-oss-120b`. |
   | `OPENAI_API_KEY`, `OPENAI_MODEL` | Paid last resort for chat, **and** required for embeddings |
   | `EMBEDDING_PROVIDER` | `openai`. Never `deterministic` in production. |
   | `EMBEDDING_MODEL` | `text-embedding-3-small`; must match the model the documents were seeded with |
   | `ORCHESTRATOR` | `graph` (or `loop` to switch back to the original orchestrator) |
   | `DEMO_LOGIN_ENABLED` | `true` to show a working **Try the demo** button |
   | `DEMO_USER_EMAIL` | Optional. Must match the email used in item 3 (default `demo-visitor@orvian.local`). |
   | `DEMO_AS_OF_DATE` | Recommended: the date the demo was seeded with in item 3 (`YYYY-MM-DD`). Demo accounts are answered as of that date, so aging and "this month" never go stale. |
   | `DEMO_SESSION_HOURS`, `DEMO_LOGIN_RATE_LIMIT`, `CHAT_RATE_LIMIT` | Optional; defaults are 2 h, `5/minute`, `10/minute` |
   | `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET`, `GOOGLE_OAUTH_REDIRECT_URI` | Redirect: `https://orviansi.vercel.app/api/v1/auth/google/callback` |
   | `RESEND_API_KEY` or `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM_EMAIL`, `SMTP_FROM_NAME` | Email verification and password reset |

   **Delete** `LLM_MODEL` if it is still set; it was replaced by the per-provider `*_MODEL`
   variables (an unknown variable is ignored, but stale names mislead).

6. **Google Cloud console** (only if Google sign-in is used): the OAuth client's authorised
   redirect URI must be exactly the `GOOGLE_OAUTH_REDIRECT_URI` above.

7. **Vercel dashboard**, Orvian project:
   - Root Directory is `frontend`.
   - The latest Production deployment is built from the newest `main` commit (Deployments tab).
     If it is not, click **Redeploy**.
   - No environment variables are needed, because the API URL lives in `vercel.json`.

8. **Laptop terminal**: confirm that `/api/v1/chat` works live (PowerShell). The first call can
   take about a minute while the free Render instance wakes up.
   ```powershell
   # Route is deployed (expect True). Ask Render directly: Vercel serves index.html for non-/api paths.
   (Invoke-RestMethod https://orvian-ovbw.onrender.com/openapi.json).paths.PSObject.Properties.Name -contains '/api/v1/chat'
   # Chat requires a session (expect 401, not 404):
   try { Invoke-WebRequest -Method Post https://orviansi.vercel.app/api/v1/chat -ContentType 'application/json' -Body '{"message":"hi"}' } catch { $_.Exception.Response.StatusCode.value__ }
   # Demo login, then one real question through the Vercel rewrite (expect status ok and a DOC-REFUNDS citation):
   $s = New-Object Microsoft.PowerShell.Commands.WebRequestSession
   Invoke-RestMethod -Method Post https://orviansi.vercel.app/api/v1/auth/demo-login -WebSession $s -Headers @{ 'X-Requested-With' = 'XMLHttpRequest' } | Out-Null
   $csrf = $s.Cookies.GetCookies('https://orviansi.vercel.app')['orvian_csrf'].Value
   $r = Invoke-RestMethod -Method Post https://orviansi.vercel.app/api/v1/chat -WebSession $s -Headers @{ 'X-CSRF-Token' = $csrf } -ContentType 'application/json' -Body '{"message":"Who approves a 10,000 USD refund?"}'
   $r.status; $r.citations.citation_id; $r.usage | Format-List provider, model, latency_ms, estimated_cost_usd
   ```
   A 403 from `demo-login` means the `X-Requested-With` header is missing (see
   `docs/AUTHENTICATION.md`). A 404 means `DEMO_LOGIN_ENABLED` is not `true`. A 503 means the demo user
   was not seeded (item 3). Finally, check in a browser: open https://orviansi.vercel.app,
   click **Try the demo** and ask "Who approves a
   10,000 USD refund?". The answer should cite `DOC-REFUNDS` and show provider, model, latency
   and estimated cost under it.

9. **Laptop terminal** (in `backend/`, after adding a free Gemini key to `backend/.env`): run
   the live eval and commit the results.
   ```powershell
   uv run python -m scripts.run_evals --live --provider gemini --orchestrator both --pause 6 --markdown ../docs/EVAL_RESULTS_LIVE.md
   ```
   This makes about 2 × 34 questions with several model calls each. The free tier may hit its
   daily limit; a rate-limited case is recorded as failed, not skipped. Afterwards update the
   "Live run" line in `README.md`.

## Option: API on Vercel instead of Render

The same FastAPI app runs as a second Vercel project (Python runtime, Fluid compute), next to
the frontend project. It avoids Render's one-minute cold start; Vercel instances start in
seconds. Checked against Vercel's limits:

- **Bundle**: the Linux runtime dependencies (LangChain, LangGraph, provider SDKs, psycopg)
  unpack to about 176 MB. Vercel's Python limit is 500 MB.
- **Duration**: Hobby allows 300 s per request (the default with Fluid compute). A chat
  answer is bounded by 5 model calls plus one rewrite with a 30 s timeout each; typical
  answers take 2-4 s. SSE streaming is supported on the Python runtime.
- **Email after the response**: verification and reset emails are sent after the response
  (no timing signal). `FinishRequestWork` (`app/request_work.py`) keeps the invocation alive
  until they finish, since a serverless instance may be frozen once the response is sent.
- **Rate limits**: in-memory counters are per instance. Set `RATE_LIMIT_STORAGE_URI` to a
  shared Redis (Upstash free tier) to share them; without it each instance counts on its own.
- **Startup**: no startup hooks; the database pool is created lazily. The Windows event-loop
  line in `app/main.py` only runs on Windows.

**Vercel dashboard → Add New → Project**, import this repository a second time:

| Setting | Value |
|---|---|
| Project name | `orvian-api` (gives `https://orvian-api.vercel.app`, the URL in `frontend/vercel.json`) |
| Framework Preset | FastAPI (detected from `app/main.py`) |
| Root Directory | `backend` |
| Build / Install command | defaults (dependencies come from `pyproject.toml` and `uv.lock`) |
| Fluid compute | on (default for new projects) |

Environment variables: the same as the Render table above, except `PYTHON_VERSION`, plus:

| Variable | Notes |
|---|---|
| `RATE_LIMIT_STORAGE_URI` | Optional. `rediss://default:<token>@<host>:6379` from Upstash. Unset: per-instance memory. |
| `CLIENT_IP_HEADER` | Optional. `x-real-ip` once checked that it holds the visitor's IP behind the frontend rewrite. Unset: visitors share limits, as on Render. |

`FRONTEND_URL`, `CORS_ORIGINS`, `SESSION_COOKIE_SAMESITE=lax` and the Google redirect URI stay
on the frontend origin: the browser still calls only `https://orviansi.vercel.app/api/*`.

Order: create the API project and set its variables first, check
`https://orvian-api.vercel.app/api/v1/health`, then deploy the frontend whose `vercel.json`
points there. If the project name differs, change the one URL in `frontend/vercel.json`. To
roll back, point that URL at Render again. Migrations still run from a laptop against
`DIRECT_DATABASE_URL`.

## Operational notes

- **Cold starts**: the free Render instance sleeps after 15 minutes without traffic and takes about
  a minute to wake. The UI polls `/api/v1/health` and shows "Waking server…" with a retry button.
- **Keeping it awake (free)**: create an HTTP monitor in UptimeRobot (free plan checks every 5
  minutes) or cron-job.org for `https://orvian-ovbw.onrender.com/api/v1/health`, every 5-10
  minutes. That endpoint does not touch the database, so Neon can still suspend between questions.
  One always-on service uses about 744 of Render's 750 free hours per month; those hours are shared by
  every free service in the workspace, and running out suspends them all until the next month, so
  keep only this one free service awake. Render may still restart free instances at any time.
- **Always on (paid)**: the Starter instance (about 7 USD per month) never sleeps.
- **Rate limits** are in memory, per process, and keyed on the connecting address. Behind the
  Vercel rewrite that address is a proxy, so visitors share limits. Keep a single worker. Use
  Redis and trusted forwarded headers before scaling out.
- **Cost**: reaching OpenAI for chat logs the warning `llm.paid_provider_reached`. Filter Render
  logs for it to see how often the free providers were exhausted.
- **Rollback**: Render → Deploys → pick the previous deploy → Rollback. The migrations used so
  far are additive, so the previous code still runs against the new schema.
