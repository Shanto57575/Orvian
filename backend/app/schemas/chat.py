"""Request/response schemas for the AI operations analyst chat endpoint."""

import uuid
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class ChatHistoryTurn(BaseModel):
    """One earlier message, sent back by the client so follow-up questions have context.

    Client-supplied, so it is untrusted: it is used only as conversation context. Figures in
    an answer must still come from tools in the current turn.
    """

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=8000)


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    message: str = Field(min_length=1, max_length=2000)
    # Earlier turns, oldest first. The server keeps only the most recent few.
    history: list[ChatHistoryTurn] = Field(default_factory=list, max_length=20)
    # The saved conversation to continue; omitted for a new one.
    conversation_id: uuid.UUID | None = None


class ToolCallTrace(BaseModel):
    name: str
    ok: bool
    arguments: dict[str, Any] | None = None
    result: dict[str, Any] | None = None
    error_code: str | None = None


class DocumentCitation(BaseModel):
    citation_id: str
    doc_key: str
    document_title: str
    category: str
    version: str
    effective_date: date
    section_title: str
    page_number: int
    similarity_score: float
    excerpt: str


class ChatUsage(BaseModel):
    provider: str | None = None
    model: str
    input_tokens: int
    output_tokens: int
    embedding_tokens: int = 0
    latency_ms: int = 0
    # Paid-plan list-price estimate (chat + embeddings), even when a free tier answered.
    # None when a model that answered has no known price.
    estimated_cost_usd: float | None = 0.0


class ChatResponse(BaseModel):
    answer: str
    status: Literal["ok", "no_data", "limit_reached", "ungrounded"]
    as_of: date
    tool_calls: list[ToolCallTrace] = []
    citations: list[DocumentCitation] = []
    usage: ChatUsage | None = None
    correlation_id: str
    # Where the exchange was saved; None if it was not (see app/conversations/service.py).
    conversation_id: uuid.UUID | None = None
