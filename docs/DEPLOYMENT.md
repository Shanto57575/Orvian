# Deployment

| Part | Host | Source |
|---|---|---|
| Frontend (React build) | Vercel frontend project, https://orviansi.vercel.app | `frontend/`, built on push to `main` |
| API (FastAPI) | Vercel project `orvian-api`, https://orvian-api.vercel.app (Python, Fluid compute) | `backend/`, built on push to `main` |
| Database | Neon Postgres + pgvector | migrations in `backend/alembic/versions` |

The browser calls only the frontend origin. `frontend/vercel.json` rewrites `/api/*` to
`orvian-api`, so session and CSRF cookies are first-party and `SameSite=Lax` works. All other
paths fall back to `index.html`.

The API moved from a Render web service to Vercel on 2026-12-10 (no cold start: health answers
in about 1 s instead of a minute after idle). Checked against Vercel's limits:

- **Bundle**: the Linux runtime dependencies (LangChain, LangGraph, provider SDKs, psycopg)
  unpack to about 176 MB. Vercel's Python limit is 500 MB.
- **Duration**: Hobby allows 300 s per request (the default with Fluid compute). A chat answer
  is bounded by 5 model calls plus one rewrite with a 30 s timeout each; typical answers take
  2-5 s. SSE streams through the frontend rewrite (checked live: first event after about 1 s).
- **Email after the response**: verification and reset emails are sent after the response (no
  timing signal). `FinishRequestWork` (`app/request_work.py`) keeps the invocation alive until
  they finish, since a serverless instance may be frozen once the response is sent.
- **Rate limits**: in-memory counters are per instance. Set `RATE_LIMIT_STORAGE_URI` to a shared
  Redis (Upstash free tier) to share them; without it each instance counts on its own. If Redis
  is unreachable, the instance counts in memory for 30 seconds and tries again.
- **Startup**: no startup hooks; the database pool is created lazily.

## Owner checklist

Do these in order. Each item says **where** it is done. Values are never written here, only
variable names.

1. **Neon dashboard**: copy two connection strings for the production branch: the **pooled**
   string (host contains `-pooler`) and the **direct** string. Both must end in
   `sslmode=require`. Confirm `vector` appears under Extensions.

2. **Laptop terminal** (PowerShell, in `backend/`): apply migrations to the production database.
   Process environment variables override `backend/.env`.
   ```powershell
   $env:DATABASE_URL = "<pooled string>"
   $env:DIRECT_DATABASE_URL = "<direct string>"
   uv run alembic current        # expect: 0008_company_workspaces (head)
   uv run alembic upgrade head   # if not at head; migrations so far are additive
   ```
   Do this **before** deploying. Without 0008 every question fails, because the database role
   that limits the AI to one company (`orvian_reader`) does not exist yet. The runtime string
   and the direct string must use the same database role, as Neon gives them.

3. **Laptop terminal**, same shell: seed the synthetic company, the shared demo user and the
   policy documents. The seed scripts refuse `ENVIRONMENT=production`, so set `development` for
   this shell only. `seed_documents` needs `OPENAI_API_KEY` (the embedding model is OpenAI's).
   ```powershell
   $env:ENVIRONMENT = "development"
   $env:DEMO_AS_OF_DATE = "<YYYY-MM-DD>"   # set the same value on Vercel (item 5)
   $env:OPENAI_API_KEY = "<key>"
   uv run python -m scripts.seed_business_data --demo-user
   uv run python -m scripts.seed_documents --force
   ```
   Both scripts are idempotent. Close the shell afterwards.

4. **Vercel dashboard → Add New → Project**, import this repository (once per project):

   | Setting | Frontend | API |
   |---|---|---|
   | Project name | the one serving `orviansi.vercel.app` | `orvian-api` (the URL in `frontend/vercel.json`) |
   | Framework Preset | Vite | FastAPI (detected from `app/main.py`) |
   | Root Directory | `frontend` | `backend` |
   | Build / Install | defaults | defaults (dependencies from `pyproject.toml` and `uv.lock`) |
   | Environment variables | none | item 5 |

5. **Vercel → `orvian-api` → Settings → Environment Variables** (Production). Use type
   **Secret** for keys, passwords and the database URL, **Config** for the rest. A `.env` block
   pasted into the Key box is split into variables.

   | Variable | Notes |
   |---|---|
   | `ENVIRONMENT` | `production`. Forces secure cookies and needs a strong secret key. |
   | `DATABASE_URL` | Neon **pooled** string, `sslmode=require` |
   | `AUTH_SECRET_KEY` | 32 or more random characters. Startup fails without it in production. Changing it signs everyone out. |
   | `FRONTEND_URL` | `https://orviansi.vercel.app` |
   | `CORS_ORIGINS` | JSON list: `["https://orviansi.vercel.app"]` |
   | `SESSION_COOKIE_SECURE`, `SESSION_COOKIE_SAMESITE` | `true`, `lax` (cookies are first-party through the rewrite) |
   | `DB_POOL_SIZE`, `DB_MAX_OVERFLOW` | `2`, `3`: small pools per serverless instance; Neon's pooler multiplexes them |
   | `LLM_PROVIDERS` | `anthropic,gemini,groq,openai`. Providers without a key are skipped. |
   | `ANTHROPIC_API_KEY`, `ANTHROPIC_MODEL` | Key from the Anthropic Console (billed from its credit balance); model `claude-opus-5-6`. When the balance runs out, chat falls back to the next provider. |
   | `ANTHROPIC_EFFORT`, `ANTHROPIC_MAX_OUTPUT_TOKENS` | Optional. `medium` and `8000` by default. |
   | `GEMINI_API_KEY`, `GEMINI_MODEL` | Free key from Google AI Studio; model `gemini-3.5-flash-lite` |
   | `GROQ_API_KEY`, `GROQ_MODEL` | Free key from the Groq console; model `openai/gpt-oss-120b` |
   | `OPENAI_API_KEY`, `OPENAI_MODEL` | Paid last resort for chat, **and** required for embeddings |
   | `EMBEDDING_PROVIDER`, `EMBEDDING_MODEL` | `openai`, `text-embedding-3-small` (must match the seeded documents) |
   | `ORCHESTRATOR` | `graph` (or `loop`) |
   | `DEMO_LOGIN_ENABLED`, `DEMO_AS_OF_DATE` | `true`; the date used in item 3 |
   | `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET`, `GOOGLE_OAUTH_REDIRECT_URI` | Redirect: `https://orviansi.vercel.app/api/v1/auth/google/callback` |
   | `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM_EMAIL`, `SMTP_FROM_NAME` (or `RESEND_API_KEY`) | Email verification and password reset |
   | `RATE_LIMIT_STORAGE_URI` | Optional. `rediss://default:<token>@<host>:6379` from Upstash. Unset: per-instance memory. |
   | `CLIENT_IP_HEADER` | Optional. Only once checked that the header holds the visitor's IP behind the rewrite. Unset: visitors share limits. |

   Variables apply to the next deployment: **Deployments → … → Redeploy** after changing them.

6. **Google Cloud console** (only if Google sign-in is used): the OAuth client's authorised
   redirect URI must be exactly the `GOOGLE_OAUTH_REDIRECT_URI` above.

7. **Laptop terminal**: confirm the live path (PowerShell).
   ```powershell
   Invoke-RestMethod https://orviansi.vercel.app/api/v1/health   # expect status healthy, database ok
   # Demo login, then one question through the rewrite (expect status ok and a citation):
   $s = New-Object Microsoft.PowerShell.Commands.WebRequestSession
   Invoke-RestMethod -Method Post https://orviansi.vercel.app/api/v1/auth/demo-login -WebSession $s -Headers @{ 'X-Requested-With' = 'XMLHttpRequest' } | Out-Null
   $csrf = $s.Cookies.GetCookies('https://orviansi.vercel.app')['orvian_csrf'].Value
   $r = Invoke-RestMethod -Method Post https://orviansi.vercel.app/api/v1/chat -WebSession $s -Headers @{ 'X-CSRF-Token' = $csrf; 'X-Requested-With' = 'XMLHttpRequest' } -ContentType 'application/json' -Body '{"message":"Who approves a 10,000 USD refund?"}'
   $r.status; $r.citations.citation_id; $r.usage | Format-List provider, model, latency_ms
   ```
   A 403 from `demo-login` means the `X-Requested-With` header is missing. A 404 means
   `DEMO_LOGIN_ENABLED` is not `true`. A 503 means the demo user was not seeded (item 3).

## Operational notes

- **Health**: `GET /api/v1/health` runs a query and answers 503 when the database is down; point
  uptime monitors at it. `GET /api/v1/health/live` only says the process is up.
- **Logs**: one JSON object per line in production (`LOG_LEVEL`, default `INFO`), with the
  request's `correlation_id`. Questions, answers, documents and SQL values are not logged.
- **Security headers**: the API sets them in `app/security_headers.py`, the site in
  `frontend/vercel.json`. A new external script, font or API needs its origin added to the
  Content-Security-Policy there.
- **API docs** (`/docs`, `/openapi.json`) are off when `ENVIRONMENT=production`.
- **Cold starts**: Vercel starts a new instance in seconds. Neon's free compute still suspends
  after 5 idle minutes; the first query after that takes a few seconds to connect.
- **Cost**: reaching OpenAI for chat logs the warning `llm.paid_provider_reached`. Filter the
  `orvian-api` logs (Vercel → Logs) for it to see how often the free providers were exhausted.
- **Rollback**: Vercel → `orvian-api` → Deployments → pick the previous deployment → **Promote
  to Production** (instant). The migrations used so far are additive, so the previous code still
  runs against the new schema.
