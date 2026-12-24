# Authentication

What this package implements:

1. **Registration & Login**: Secure email and password authentication using Argon2id (`pwdlib[argon2]`).
2. **Mandatory Email Verification**: Single-use 6-digit code sent by email (SMTP or Resend) before granting access to protected routes.
3. **Google OAuth2**: Handled via `authlib` with PKCE or state validation to prevent CSRF.
4. **Session Management**: Server-side revocable session tracking (`UserSession` table in Neon PostgreSQL) with `HttpOnly`, `Secure`, `SameSite=Lax` cookies.
5. **Password Reset & Account Authorization**: Tokenized self-service password reset flows and role/account-level permission guards.
6. **Rate Limiting**: Brute-force protection on auth endpoints with `limits` (`limiter.py`), optionally shared through Redis.

The alternatives considered and the CSRF design are documented in `docs/AUTHENTICATION.md`.
