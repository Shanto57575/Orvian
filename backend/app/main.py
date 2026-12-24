"""Main entrypoint for the Orvian FastAPI application."""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1 import api_v1_router
from app.auth.limiter import limiter
from app.config import get_settings
from app.logging_config import configure_logging
from app.request_work import FinishRequestWork
from app.security_headers import SecurityHeaders

settings = get_settings()
IS_PRODUCTION = settings.ENVIRONMENT == "production"
configure_logging(settings.LOG_LEVEL, json_output=IS_PRODUCTION)


def docs_urls(production: bool) -> dict[str, str | None]:
    """Interactive docs and the schema are for development; production does not publish them."""
    if production:
        return {"docs_url": None, "redoc_url": None, "openapi_url": None}
    return {"docs_url": "/docs", "redoc_url": "/redoc", "openapi_url": "/openapi.json"}


DOCS_URLS = docs_urls(IS_PRODUCTION)

app = FastAPI(
    title=settings.PROJECT_NAME,
    description="Orvian AI Business Data Assistant Backend API",
    version="0.1.0",
    debug=settings.DEBUG,
    docs_url=DOCS_URLS["docs_url"],
    redoc_url=DOCS_URLS["redoc_url"],
    openapi_url=DOCS_URLS["openapi_url"],
)

app.state.limiter = limiter

# CORS Middleware configuration
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Outside CORS so preflight and error responses carry the headers too.
app.add_middleware(
    SecurityHeaders,
    hsts=IS_PRODUCTION,
    docs_paths=frozenset(url for url in DOCS_URLS.values() if url),
)

# Outermost: email work a request started finishes before the invocation ends (serverless).
app.add_middleware(FinishRequestWork)

# Include API v1 router
app.include_router(api_v1_router)


@app.get("/")
async def root() -> dict[str, str]:
    """Root information endpoint."""
    info = {"message": "Welcome to Orvian API", "health_url": "/api/v1/health"}
    if docs_url := DOCS_URLS["docs_url"]:
        info["docs_url"] = docs_url
    return info
