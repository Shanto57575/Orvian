"""Small provider abstraction for tool-calling chat models.

The orchestrators depend only on ``LLMClient``. The concrete implementation is
``app.ai.providers.FallbackChatClient`` (LangChain chat models with a provider fallback
chain). Messages use the widely adopted chat format: ``system`` / ``user`` / ``assistant``
(with optional ``tool_calls``) / ``tool``.
"""

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from app.ai.tools import ToolSpec

ChatMessage = dict[str, Any]

# Receives answer text as the model produces it (streaming). Only the orchestrator's stream
# gate passes one, and only when the text cannot later be withheld by the grounding check.
TextSink = Callable[[str], Awaitable[None]]


class LLMError(Exception):
    """Provider call failed (timeout, network, auth, rate limit, or malformed response)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class ToolCallRequest:
    id: str
    name: str
    arguments: str


@dataclass(frozen=True)
class LLMResponse:
    content: str | None
    tool_calls: list[ToolCallRequest] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0
    # Which provider/model actually produced this response (after any fallback).
    provider: str | None = None
    model: str | None = None
    # The provider-native message, replayed verbatim on the next turn so provider-specific
    # fields (e.g. Gemini thought signatures on tool calls) survive the round trip.
    provider_message: Any = None


class LLMClient(Protocol):
    @property
    def model(self) -> str: ...

    async def complete(
        self,
        messages: Sequence[ChatMessage],
        tools: Sequence[ToolSpec],
        on_text: TextSink | None = None,
    ) -> LLMResponse: ...
