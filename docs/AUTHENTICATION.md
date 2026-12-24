# Authentication Architecture & Evaluation

## Context & Requirements
Orvian requires an authentication system supporting:
- Email and password registration and login
- Mandatory email verification before accessing protected resources
- Google OAuth2 social login
- Secure password hashing (Argon2id)
- Secure session management with server-side revocation and logout
- Account-level authorization and rate limiting
- High compatibility with FastAPI, Pydantic v2, and SQLAlchemy 2 async
- Adherence to standard security protocols without rolling custom crypto or handshake mechanisms

## Evaluation of Alternatives (FastAPI Users Replacement)

`FastAPI Users` is in maintenance mode and has accumulated compatibility friction with newer async SQLAlchemy patterns and Python 3.12+ dependencies. We evaluated the leading production-grade alternatives:

### Option 1: Managed Authentication Provider — Clerk or Supabase Auth
- **Mechanics**:
  - Frontend uses official SDK (e.g., `@clerk/clerk-react` or `@supabase/supabase-js`) for pre-built, accessible UI components handling signup, login, email verification, password reset, and Google OAuth.
  - Backend verifies short-lived JWTs via JWKS using standard cryptographic libraries (`PyJWT` / `cryptography`).
- **Pros**:
  - Zero custom authentication code or session token maintenance in Python.
  - Built-in bot protection, rate limiting, MFA, and OAuth provider management.
  - Battle-tested compliance and session revocation.
- **Cons**:
  - External SaaS dependency (though generous free tiers exist).

### Option 2: Maintained Open-Source Framework — SuperTokens
- **Mechanics**:
  - Uses `supertokens-python` SDK with FastAPI middleware.
  - Provides pre-built backend recipes for EmailPassword, ThirdParty (Google), EmailVerification, and Session management.
- **Pros**:
  - Full control over user data; native FastAPI integration; robust session security (anti-CSRF tokens, rotating refresh tokens).
- **Cons**:
  - Requires running the SuperTokens core service (Docker or managed SuperTokens cloud).

### Option 3: Battle-Tested Standard Python Libraries — Authlib + pwdlib[argon2] + PyJWT + DB Sessions
- **Mechanics**:
  - **Password Hashing**: `pwdlib[argon2]` (the modern, official replacement for abandoned `passlib`, recommended by FastAPI/Pydantic maintainers).
  - **Google OAuth2 / OIDC**: `authlib` (the premier, actively maintained OAuth/OIDC client in the Python ecosystem).
  - **Sessions & Revocation**: Server-side session tokens stored in Neon PostgreSQL (`UserSession` table with expiry and revocation timestamp) set via `HttpOnly`, `Secure`, `SameSite=Lax` cookies.
  - **Email Verification & Password Reset**: Cryptographically signed timed tokens (`itsdangerous` or `PyJWT`) with dedicated database tracking.
  - **Rate Limiting**: `limits` (the library `slowapi` and Flask-Limiter are built on) on auth endpoints.
- **Pros**:
  - 100% self-contained in native Windows development without additional Docker containers or external SaaS vendor lock-in.
  - Direct integration with SQLAlchemy 2 async models and Neon PostgreSQL.
  - No custom crypto protocols: uses standard RFC-compliant Argon2id, OAuth2/OIDC, and signed tokens.
- **Cons**:
  - Requires writing standard endpoints and email-sending templates (implemented in Phase 2).

## Architectural Decision

**Option 3** is implemented in `backend/app/auth/`: it runs locally without another service and
keeps user data in our own database.

| Concern | How |
|---|---|
| Passwords | Argon2id through `pwdlib` |
| Email verification | Single-use 6-digit code; protected routes require a verified email |
| Password reset | Single-use emailed link |
| Google sign-in | `authlib` |
| Sessions | Random token in an `HttpOnly` cookie; only its hash is stored (`user_sessions`), so a session can be revoked at once |
| Account access | `users.account_id` scopes every business and document query; PostgreSQL row-level security enforces it again for the AI's queries (`docs/BUSINESS_DATA.md`) |

## Rate limits

`app/auth/limiter.py` counts requests per client IP and route with `limits`: sign-in,
registration, code verification, password reset, Google sign-in, chat, uploads and company changes. A refused
request gets 429 with `Retry-After`. Counters live in memory, or in Redis when
`RATE_LIMIT_STORAGE_URI` is set; if Redis is unreachable, the instance counts in memory for
30 seconds before trying again, so limits never switch off.

## CSRF protection

Sessions are an `HttpOnly` cookie (`orvian_session`, `SameSite=Lax`, `Secure` in production).
The frontend calls the API on its own origin (Vite proxy locally, a Vercel rewrite in
production), so both cookies are first-party.

- **Signed double-submit token.** The CSRF cookie (`orvian_csrf`, readable by scripts) holds
  `HMAC-SHA256(AUTH_SECRET_KEY, session token)`. Every state-changing request on a cookie
  session (`POST /chat`, document upload and deletion, company creation, import and deletion, chat deletion, `/auth/logout`, `/auth/logout-all`) must send the same value in
  `X-CSRF-Token`. The server recomputes it from the session cookie, so a cookie planted by
  another origin never validates, and no extra state is stored.
- **Cookie repair.** `GET /auth/me` re-issues the CSRF cookie when it is missing or was not
  derived from the current session (for example, sessions created before tokens were bound),
  so existing sign-ins keep working.
- **Login CSRF.** Sign-in endpoints take JSON bodies; FastAPI rejects `text/plain` and form
  bodies, so a cross-site page cannot submit them without a CORS preflight. `demo-login` has no
  body, so it also requires `X-Requested-With: XMLHttpRequest`, which our frontend sends on
  every request and a cross-site form cannot set.
- **CORS.** `CORS_ORIGINS` must list explicit origins. Settings refuse `*`, because credentials
  are allowed and a wildcard would let any website make authenticated requests.
- **Logout** always clears both cookies, even when the session already expired or was revoked,
  but still requires the CSRF header whenever a session cookie is present.
- Bearer-token requests (`Authorization` header) carry no ambient credentials and skip the
  CSRF check.
