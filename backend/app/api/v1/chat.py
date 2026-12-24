"""Protected AI operations analyst chat endpoint."""

import asyncio
import json
import logging
import re
import time
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.embeddings import EmbeddingClient, build_embedding_client
from app.ai.llm import LLMClient, LLMError
from app.ai.orchestrator import NO_ACCOUNT_ANSWER
from app.ai.pricing import embedding_cost_usd
from app.ai.prompts import CompanyContext
from app.ai.providers import build_fallback_client
from app.ai.runners import get_chat_runner
from app.ai.streaming import ChatEvent, ChatEventSink
from app.api.v1.conversations import get_conversation_service
from app.auth.demo import business_as_of
from app.auth.dependencies import require_verified_user, validate_csrf
from app.auth.limiter import limiter
from app.business.service import BusinessDataService
from app.config import get_settings
from app.conversations.service import ConversationService
from app.db.models import Account, User
from app.db.session import get_read_only_db_session, scope_to_account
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


LLM_UNAVAILABLE_MESSAGE = "The AI provider is temporarily unavailable. Please try again shortly."
INTERNAL_ERROR_MESSAGE = "Something went wrong while answering. Please try again."


def _precheck(user: User, llm: LLMClient | None, correlation_id: str) -> None:
    if llm is None:
        raise _error(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "llm_not_configured",
            "The AI assistant is not configured on this server (no LLM provider API key).",
            correlation_id,
        )


async def _answer(
    *,
    data: ChatRequest,
    user: User,
    db: AsyncSession,
    llm: LLMClient,
    embedder: EmbeddingClient,
    as_of: date,
    correlation_id: str,
    conversations: ConversationService,
    events: ChatEventSink | None = None,
) -> ChatResponse:
    """Run the orchestrator for one question. ``LLMError`` and other failures propagate."""
    assert user.account_id is not None
    await scope_to_account(db, user.account_id)
    account = await db.get_one(Account, user.account_id)
    as_of = business_as_of(account, as_of, settings.DEMO_AS_OF_DATE)
    service = BusinessDataService(db, user.account_id, as_of)
    document_service = DocumentRetrievalService(
        db,
        user.account_id,
        embedder,
        max_cosine_distance=settings.RAG_MAX_COSINE_DISTANCE,
        question=data.message,
        company_name=account.name,
    )
    started = time.perf_counter()
    outcome = await get_chat_runner(settings.ORCHESTRATOR)(
        llm=llm,
        service=service,
        document_service=document_service,
        message=data.message,
        as_of=as_of,
        max_iterations=settings.LLM_MAX_TOOL_ITERATIONS,
        max_tool_calls=settings.LLM_MAX_TOOL_CALLS,
        max_input_tokens=settings.LLM_MAX_INPUT_TOKENS_PER_REQUEST,
        history=[turn.model_dump() for turn in data.history],
        company=CompanyContext(name=account.name, is_demo=account.is_demo),
        events=events,
    )

    latency_ms = round((time.perf_counter() - started) * 1000)
    embedding_tokens = document_service.embedding_tokens_used
    embedding_cost = embedding_cost_usd(embedder.model, embedding_tokens) or 0.0
    estimated_cost = (
        round(outcome.llm_cost_usd + embedding_cost, 6) if outcome.cost_complete else None
    )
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
            "history_messages": len(data.history),
            "streamed": events is not None,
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

    result = ChatResponse(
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
    result.conversation_id = await conversations.record_turn(
        data.conversation_id, data.message, result
    )
    return result


def _no_account_response(as_of: date, correlation_id: str) -> ChatResponse:
    return ChatResponse(
        answer=NO_ACCOUNT_ANSWER,
        status="no_data",
        as_of=as_of,
        correlation_id=correlation_id,
    )


@router.post(
    "",
    response_model=ChatResponse,
    dependencies=[Depends(limiter.limit(settings.CHAT_RATE_LIMIT)), Depends(validate_csrf)],
)
async def chat(
    request: Request,
    response: Response,
    data: ChatRequest,
    user: User = Depends(require_verified_user),
    db: AsyncSession = Depends(get_read_only_db_session),
    llm: LLMClient | None = Depends(get_llm_client),
    embedder: EmbeddingClient = Depends(get_embedding_client),
    as_of: date = Depends(get_as_of_date),
    conversations: ConversationService = Depends(get_conversation_service),
) -> ChatResponse:
    """Answer a business question using only approved, account-scoped read-only tools."""
    correlation_id = _correlation_id(request)
    response.headers["X-Request-ID"] = correlation_id

    if user.account_id is None:
        return _no_account_response(as_of, correlation_id)
    _precheck(user, llm, correlation_id)
    assert llm is not None

    try:
        return await _answer(
            data=data,
            user=user,
            db=db,
            llm=llm,
            embedder=embedder,
            as_of=as_of,
            correlation_id=correlation_id,
            conversations=conversations,
        )
    except LLMError as exc:
        logger.warning(
            "chat.llm_error code=%s correlation_id=%s",
            exc.code,
            correlation_id,
            extra={"correlation_id": correlation_id, "error_code": exc.code},
        )
        raise _error(
            status.HTTP_502_BAD_GATEWAY, "llm_unavailable", LLM_UNAVAILABLE_MESSAGE, correlation_id
        ) from exc
    except Exception as exc:
        logger.exception("chat.internal_error", extra={"correlation_id": correlation_id})
        raise _error(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "internal_error",
            INTERNAL_ERROR_MESSAGE,
            correlation_id,
        ) from exc


def _sse(event: ChatEvent) -> bytes:
    return f"data: {json.dumps(event, separators=(',', ':'), default=str)}\n\n".encode()


@router.post(
    "/stream",
    dependencies=[Depends(limiter.limit(settings.CHAT_RATE_LIMIT)), Depends(validate_csrf)],
)
async def chat_stream(
    request: Request,
    data: ChatRequest,
    user: User = Depends(require_verified_user),
    db: AsyncSession = Depends(get_read_only_db_session),
    llm: LLMClient | None = Depends(get_llm_client),
    embedder: EmbeddingClient = Depends(get_embedding_client),
    as_of: date = Depends(get_as_of_date),
    conversations: ConversationService = Depends(get_conversation_service),
) -> Response:
    """Same answer as ``POST /chat``, sent as Server-Sent Events while it is produced.

    Events (one JSON object per ``data:`` line): ``step`` (a lookup started), ``delta``
    (answer text, only once it cannot be withheld), ``reset`` (discard streamed text),
    ``final`` (the verified ``ChatResponse``; replaces anything streamed) and ``error``.
    Problems found before answering (auth, CSRF, no provider) are ordinary JSON errors.
    """
    correlation_id = _correlation_id(request)
    headers = {
        "X-Request-ID": correlation_id,
        "Cache-Control": "no-cache, no-transform",
        "X-Accel-Buffering": "no",
    }
    if user.account_id is None:
        final = _no_account_response(as_of, correlation_id)

        async def no_account() -> AsyncIterator[bytes]:
            yield _sse({"type": "final", "response": final.model_dump(mode="json")})

        return StreamingResponse(no_account(), media_type="text/event-stream", headers=headers)
    _precheck(user, llm, correlation_id)
    assert llm is not None

    queue: asyncio.Queue[ChatEvent | None] = asyncio.Queue()

    async def produce() -> None:
        try:
            result = await _answer(
                data=data,
                user=user,
                db=db,
                llm=llm,
                embedder=embedder,
                as_of=as_of,
                correlation_id=correlation_id,
                conversations=conversations,
                events=queue.put,
            )
            await queue.put({"type": "final", "response": result.model_dump(mode="json")})
        except LLMError as exc:
            logger.warning(
                "chat.llm_error code=%s correlation_id=%s",
                exc.code,
                correlation_id,
                extra={"correlation_id": correlation_id, "error_code": exc.code},
            )
            await queue.put(
                {
                    "type": "error",
                    "code": "llm_unavailable",
                    "message": LLM_UNAVAILABLE_MESSAGE,
                    "correlation_id": correlation_id,
                }
            )
        except Exception:
            logger.exception("chat.internal_error", extra={"correlation_id": correlation_id})
            await queue.put(
                {
                    "type": "error",
                    "code": "internal_error",
                    "message": INTERNAL_ERROR_MESSAGE,
                    "correlation_id": correlation_id,
                }
            )
        finally:
            await queue.put(None)

    async def events() -> AsyncIterator[bytes]:
        task = asyncio.create_task(produce())
        try:
            while (event := await queue.get()) is not None:
                yield _sse(event)
        finally:
            # The client went away (Stop, closed tab): stop calling the model.
            task.cancel()

    return StreamingResponse(events(), media_type="text/event-stream", headers=headers)
