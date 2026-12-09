"""Protected AI operations analyst chat endpoint."""

import logging
import re
import time
import uuid
from datetime import UTC, date, datetime

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.embeddings import EmbeddingClient, build_embedding_client
from app.ai.llm import LLMClient, LLMError
from app.ai.orchestrator import NO_ACCOUNT_ANSWER
from app.ai.pricing import embedding_cost_usd
from app.ai.providers import build_fallback_client
from app.ai.runners import get_chat_runner
from app.auth.demo import business_as_of
from app.auth.dependencies import require_verified_user, validate_csrf
from app.auth.limiter import limiter
from app.business.service import BusinessDataService
from app.config import get_settings
from app.db.models import User
from app.db.session import get_read_only_db_session
from app.documents.service import DocumentRetrievalService
from app.schemas.chat import ChatRequest, ChatResponse, ChatUsage, ToolCallTrace

router = APIRouter()
logger = logging.getLogger(__name__)
settings = get_settings()

_REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9-]{8,64}$")


def get_llm_client() -> LLMClient | None:
    """Chat client over the provider fallback chain, or None when no provider key is set."""
    return build_fallback_client(settings)


def get_embedding_client() -> EmbeddingClient:
    """The single configured embedding model (never falls back to another model)."""
    return build_embedding_client(settings)


def get_as_of_date() -> date:
    """Business 'today' (UTC). Overridable in tests for deterministic results."""
    return datetime.now(UTC).date()


def _correlation_id(request: Request) -> str:
    incoming = request.headers.get("X-Request-ID", "")
    return incoming if _REQUEST_ID_PATTERN.match(incoming) else uuid.uuid4().hex


def _error(status_code: int, code: str, message: str, correlation_id: str) -> HTTPException:
    return HTTPException(
        status_code=status_code,
        detail={"code": code, "message": message, "correlation_id": correlation_id},
        headers={"X-Request-ID": correlation_id},
    )


@router.post("", response_model=ChatResponse, dependencies=[Depends(validate_csrf)])
@limiter.limit(settings.CHAT_RATE_LIMIT)
async def chat(
    request: Request,
    response: Response,
    data: ChatRequest,
    user: User = Depends(require_verified_user),
    db: AsyncSession = Depends(get_read_only_db_session),
    llm: LLMClient | None = Depends(get_llm_client),
    embedder: EmbeddingClient = Depends(get_embedding_client),
    as_of: date = Depends(get_as_of_date),
) -> ChatResponse:
    """Answer a business question using only approved, account-scoped read-only tools."""
    correlation_id = _correlation_id(request)
    response.headers["X-Request-ID"] = correlation_id

    if user.account_id is None:
        return ChatResponse(
            answer=NO_ACCOUNT_ANSWER,
            status="no_data",
            as_of=as_of,
            correlation_id=correlation_id,
        )

    if llm is None:
        raise _error(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "llm_not_configured",
            "The AI assistant is not configured on this server (no LLM provider API key).",
            correlation_id,
        )

    as_of = await business_as_of(db, user.account_id, as_of, settings.DEMO_AS_OF_DATE)
    service = BusinessDataService(db, user.account_id, as_of)
    document_service = DocumentRetrievalService(
        db,
        user.account_id,
        embedder,
        max_cosine_distance=settings.RAG_MAX_COSINE_DISTANCE,
    )
    started = time.perf_counter()
    try:
        outcome = await get_chat_runner(settings.ORCHESTRATOR)(
            llm=llm,
            service=service,
            document_service=document_service,
            message=data.message,
            as_of=as_of,
            max_iterations=settings.LLM_MAX_TOOL_ITERATIONS,
            max_tool_calls=settings.LLM_MAX_TOOL_CALLS,
            max_input_tokens=settings.LLM_MAX_INPUT_TOKENS_PER_REQUEST,
        )
    except LLMError as exc:
        logger.warning(
            "chat.llm_error code=%s correlation_id=%s",
            exc.code,
            correlation_id,
            extra={"correlation_id": correlation_id, "error_code": exc.code},
        )
        raise _error(
            status.HTTP_502_BAD_GATEWAY,
            "llm_unavailable",
            "The AI provider is temporarily unavailable. Please try again shortly.",
            correlation_id,
        ) from exc
    except Exception as exc:
        logger.exception("chat.internal_error", extra={"correlation_id": correlation_id})
        raise _error(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "internal_error",
            "Something went wrong while answering. Please try again.",
            correlation_id,
        ) from exc

    latency_ms = round((time.perf_counter() - started) * 1000)
    embedding_tokens = document_service.embedding_tokens_used
    embedding_cost = embedding_cost_usd(embedder.model, embedding_tokens) or 0.0
    estimated_cost = round(outcome.llm_cost_usd + embedding_cost, 6)
    answered_model = outcome.model or llm.model

    # Telemetry only: no message text, tool results or answer content is logged.
    logger.info(
        "chat.completed",
        extra={
            "correlation_id": correlation_id,
            "user_id": str(user.id),
            "account_id": str(user.account_id),
            "status": outcome.status,
            "tools": [t.name for t in outcome.tool_calls],
            "citations_count": len(outcome.citations),
            "latency_ms": latency_ms,
            "input_tokens": outcome.input_tokens,
            "output_tokens": outcome.output_tokens,
            "embedding_tokens": embedding_tokens,
            "provider": outcome.provider,
            "model": answered_model,
            "estimated_cost_usd": estimated_cost,
            "orchestrator": settings.ORCHESTRATOR,
        },
    )

    return ChatResponse(
        answer=outcome.answer,
        status=outcome.status,
        as_of=as_of,
        tool_calls=[
            ToolCallTrace(
                name=t.name,
                ok=t.ok,
                arguments=t.arguments,
                result=t.result,
                error_code=t.error_code,
            )
            for t in outcome.tool_calls
        ],
        citations=outcome.citations,
        usage=ChatUsage(
            provider=outcome.provider,
            model=answered_model,
            input_tokens=outcome.input_tokens,
            output_tokens=outcome.output_tokens,
            embedding_tokens=embedding_tokens,
            latency_ms=latency_ms,
            estimated_cost_usd=estimated_cost,
        ),
        correlation_id=correlation_id,
    )
