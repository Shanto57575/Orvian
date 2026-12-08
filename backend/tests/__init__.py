"""Backend test package.

Test isolation runs here, before ``conftest`` or any ``app`` module is imported: settings are
read at import time, so a developer's production-like backend/.env or real provider keys in
the shell must never change test behaviour or be used by tests.
"""

import os

os.environ["ORVIAN_IGNORE_ENV_FILE"] = "1"
os.environ["ENVIRONMENT"] = "test"
os.environ["SESSION_COOKIE_SECURE"] = "false"
os.environ["SESSION_COOKIE_SAMESITE"] = "lax"
os.environ["EMBEDDING_PROVIDER"] = "deterministic"
for _key in ("OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "GROQ_API_KEY"):
    os.environ.pop(_key, None)
