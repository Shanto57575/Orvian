"""Chat-model provider chain built on LangChain, with ``.with_fallbacks()``.

Providers are tried in ``LLM_PROVIDERS`` order (default: Anthropic Claude -> Gemini free tier
-> Groq free tier -> OpenAI paid). A provider whose API key is missing is skipped. A call moves
to the next provider on a *transient* failure (HTTP 429, a timeout/connection failure, or a
5xx) and on a failure that belongs to that provider alone: a rejected key (401/403), a missing
or retired model (404), or Anthropic's "credit balance is too low" (a 400 that only this
account has). Those are logged as errors, so falling back never hides them. Anything else,
such as a 400 for a malformed request, is raised immediately: every provider would reject it.

Reaching OpenAI logs a warning: it is the paid *last resort*. Anthropic is paid too, but it is
the deliberate first choice, so answering from it is not an alarm.

Only chat models fall back. Embeddings deliberately use a single model (see
``app.ai.embeddings``): vectors from different models are not comparable.
"""

import json
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, cast

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import (
    AIMessage,
    AIMessageChunk,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langchain_core.runnables import Runnable, RunnableLambda

from app.ai.llm import ChatMessage, LLMError, LLMResponse, TextSink, ToolCallRequest
from app.ai.tools import ToolSpec
from app.config import Settings

logger = logging.getLogger(__name__)

PAID_PROVIDERS = frozenset({"openai"})

# Exception class-name fragments that mean "try the next provider".
_TRANSIENT_NAME_HINTS = (
    "ratelimit",
    "timeout",
    "apiconnection",
    "connecterror",
    "connectionerror",
    "internalserver",
    "serviceunavailable",
    "resourceexhausted",
    "deadlineexceeded",
    "modelapierror",
)
_AUTH_NAME_HINTS = ("authentication", "permissiondenied")
# Anthropic answers an exhausted prepaid balance with HTTP 400 and this text.
_BILLING_TEXT_HINTS = ("credit balance is too low",)
# Server-side refusal fallback: if Claude declines for policy reasons, Anthropic retries the
# request on its default substitute model instead of returning an empty refusal.
ANTHROPIC_FALLBACK_BETA = "server-side-fallback-2026-07-01"


@dataclass(frozen=True)
class ProviderConfig:
    name: str
    model: str
    api_key: str


class ProviderUnavailableError(Exception):
    """A provider failed transiently (429 / timeout / 5xx); the next one should be tried."""

    def __init__(self, provider: str, reason: str) -> None:
        super().__init__(f"{provider}: {reason}")
        self.provider = provider
        self.reason = reason


@dataclass(frozen=True)
class _ProviderResult:
    provider: str
    model: str
    message: AIMessage


def _status_code(exc: BaseException) -> int | None:
    for attr in ("status_code", "code", "http_status"):
        value = getattr(exc, attr, None)
        if isinstance(value, int) and 100 <= value <= 599:
            return value
    response = getattr(exc, "response", None)
    value = getattr(response, "status_code", None)
    if isinstance(value, int) and 100 <= value <= 599:
        return value
    return None


def _exception_chain(exc: BaseException) -> list[BaseException]:
    chain: list[BaseException] = []
    current: BaseException | None = exc
    while current is not None and current not in chain and len(chain) < 8:
        chain.append(current)
        current = current.__cause__ or current.__context__
    return chain


def transient_failure_reason(exc: BaseException) -> str | None:
    """Return 'rate_limited' | 'timeout' | 'server_error' for fallback-worthy errors, else None.

    Provider SDKs and their LangChain wrappers raise different exception types, so this
    inspects the whole cause chain for an HTTP status code or a well-known class name.
    """
    for err in _exception_chain(exc):
        if isinstance(err, TimeoutError):
            return "timeout"
        status = _status_code(err)
        if status == 429:
            return "rate_limited"
        if status == 408:
            return "timeout"
        if status is not None and status >= 500:
            return "server_error"
        if status is not None and 400 <= status < 500:
            return None
        name = type(err).__name__.lower()
        if any(hint in name for hint in _TRANSIENT_NAME_HINTS):
            if "ratelimit" in name or "resourceexhausted" in name:
                return "rate_limited"
            if "timeout" in name or "deadline" in name or "connect" in name:
                return "timeout"
            return "server_error"
    return None


def provider_config_failure_reason(exc: BaseException) -> str | None:
    """Return 'auth_failed' | 'model_unavailable' for a failure only this provider has, else None.

    A revoked key or a retired model on one provider says nothing about the next one, which has
    its own key and model, so these are worth falling back on.
    """
    if _is_auth_failure(exc):
        return "auth_failed"
    for err in _exception_chain(exc):
        status = _status_code(err)
        if status == 404:
            return "model_unavailable"
        if status == 400 and any(hint in str(err).lower() for hint in _BILLING_TEXT_HINTS):
            return "billing_unavailable"
    return None


def _is_auth_failure(exc: BaseException) -> bool:
    for err in _exception_chain(exc):
        if _status_code(err) in (401, 403):
            return True
        name = type(err).__name__.lower()
        if any(hint in name for hint in _AUTH_NAME_HINTS):
            return True
    return False


def configured_providers(settings: Settings) -> list[ProviderConfig]:
    """Providers in fallback order, skipping any without an API key."""
    available = {
        "anthropic": (settings.ANTHROPIC_API_KEY, settings.ANTHROPIC_MODEL),
        "gemini": (settings.GEMINI_API_KEY, settings.GEMINI_MODEL),
        "groq": (settings.GROQ_API_KEY, settings.GROQ_MODEL),
        "openai": (settings.OPENAI_API_KEY, settings.OPENAI_MODEL),
    }
    configs: list[ProviderConfig] = []
    for name in settings.llm_provider_order:
        key, model = available[name]
        if key:
            configs.append(ProviderConfig(name=name, model=model, api_key=key))
    return configs


def build_chat_model(
    config: ProviderConfig, settings: Settings, *, last_in_chain: bool = True
) -> BaseChatModel:
    """Instantiate the LangChain chat model for one provider (deterministic settings).

    Only the last provider in the fallback chain retries: retrying an overloaded provider
    before handing over doubles the wait (a full timeout per attempt) when the next
    provider could answer at once.
    """
    timeout = float(settings.LLM_TIMEOUT_SECONDS)
    retries = settings.LLM_MAX_RETRIES if last_in_chain else 0
    max_tokens = settings.LLM_MAX_OUTPUT_TOKENS
    if config.name == "anthropic":
        from langchain_anthropic import ChatAnthropic

        # No temperature: current Claude models reject non-default sampling parameters, and
        # thinking cannot be switched off; effort controls its depth instead.
        # Keyword names are the model's field aliases, which is what its type stub accepts.
        return ChatAnthropic(
            model_name=config.model,
            api_key=config.api_key,  # type: ignore[arg-type]
            max_tokens_to_sample=settings.ANTHROPIC_MAX_OUTPUT_TOKENS,
            timeout=timeout,
            max_retries=retries,
            thinking={"type": "adaptive"},
            effort=settings.ANTHROPIC_EFFORT,
            stop=None,
            betas=[ANTHROPIC_FALLBACK_BETA],
            model_kwargs={"fallbacks": "default"},
        )
    if config.name == "gemini":
        from langchain_google_genai import ChatGoogleGenerativeAI

        return ChatGoogleGenerativeAI(
            model=config.model,
            google_api_key=config.api_key,
            temperature=0,
            max_output_tokens=max_tokens,
            timeout=timeout,
            max_retries=retries,
        )
    if config.name == "groq":
        from langchain_groq import ChatGroq

        return ChatGroq(
            model=config.model,
            api_key=config.api_key,  # type: ignore[arg-type]
            temperature=0,
            max_tokens=max_tokens,
            timeout=timeout,
            max_retries=retries,
        )
    if config.name == "openai":
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(
            model=config.model,
            api_key=config.api_key,  # type: ignore[arg-type]
            temperature=0,
            max_completion_tokens=max_tokens,
            timeout=timeout,
            max_retries=retries,
        )
    raise ValueError(f"Unknown provider '{config.name}'")


# --------------------------------------------------------------------------------------
# Tool schemas and message conversion
# --------------------------------------------------------------------------------------

_DROPPED_SCHEMA_KEYS = {"title", "additionalProperties", "pattern", "format", "default"}


def _portable_schema(node: Any) -> Any:
    """Reduce a Pydantic JSON schema to the subset Gemini, Groq and OpenAI all accept.

    Dropped keywords (pattern, format, ...) are only hints to the model: every argument is
    still validated server-side by the tool's strict Pydantic model before execution.
    ``anyOf: [X, null]`` (an optional field) becomes plain ``X``; such fields are never in
    ``required``, so the model may omit them and the Pydantic default applies.
    """
    if isinstance(node, list):
        return [_portable_schema(item) for item in node]
    if not isinstance(node, dict):
        return node
    any_of = node.get("anyOf")
    if isinstance(any_of, list):
        non_null = [
            opt for opt in any_of if not (isinstance(opt, dict) and opt.get("type") == "null")
        ]
        if len(non_null) == 1 and isinstance(non_null[0], dict):
            merged = {**{k: v for k, v in node.items() if k != "anyOf"}, **non_null[0]}
            return _portable_schema(merged)
    return {k: _portable_schema(v) for k, v in node.items() if k not in _DROPPED_SCHEMA_KEYS}


def tool_definitions(tools: Sequence[ToolSpec]) -> list[dict[str, Any]]:
    """OpenAI-format function definitions that every LangChain chat model can bind."""
    return [
        {
            "type": "function",
            "function": {
                "name": spec.name,
                "description": spec.description,
                "parameters": _portable_schema(spec.args_model.model_json_schema()),
            },
        }
        for spec in tools
    ]


def to_langchain_messages(messages: Sequence[ChatMessage]) -> list[BaseMessage]:
    """Convert the orchestrator's chat-format dicts to LangChain messages."""
    converted: list[BaseMessage] = []
    for msg in messages:
        role = msg.get("role")
        if role == "system":
            converted.append(SystemMessage(content=str(msg.get("content") or "")))
        elif role == "user":
            converted.append(HumanMessage(content=str(msg.get("content") or "")))
        elif role == "assistant":
            native = msg.get("provider_message")
            if isinstance(native, AIMessage):
                converted.append(native)
                continue
            tool_calls = []
            for call in msg.get("tool_calls") or []:
                fn = call.get("function", {})
                try:
                    args = json.loads(fn.get("arguments") or "{}")
                except json.JSONDecodeError:
                    args = {}
                tool_calls.append(
                    {
                        "id": call.get("id"),
                        "name": fn.get("name", ""),
                        "args": args if isinstance(args, dict) else {},
                        "type": "tool_call",
                    }
                )
            converted.append(
                AIMessage(content=str(msg.get("content") or ""), tool_calls=tool_calls)
            )
        elif role == "tool":
            converted.append(
                ToolMessage(
                    content=str(msg.get("content") or ""),
                    tool_call_id=str(msg.get("tool_call_id") or ""),
                )
            )
        else:
            raise ValueError(f"Unsupported message role: {role!r}")
    return converted


def _to_llm_response(result: _ProviderResult) -> LLMResponse:
    message = result.message
    if message.response_metadata.get("stop_reason") == "refusal":
        # Claude declined (even after any server-side fallback). Return no text and no tool
        # calls, so the orchestrator abstains instead of using a partial answer.
        logger.warning(
            "llm.refusal provider=%s model=%s",
            result.provider,
            result.model,
            extra={"provider": result.provider, "model": result.model},
        )
        usage_meta: Mapping[str, Any] = message.usage_metadata or {}
        return LLMResponse(
            content=None,
            input_tokens=int(usage_meta.get("input_tokens", 0) or 0),
            output_tokens=int(usage_meta.get("output_tokens", 0) or 0),
            provider=result.provider,
            model=result.model,
        )
    calls = [
        ToolCallRequest(
            id=str(tc.get("id") or f"call_{index}"),
            name=str(tc.get("name", "")),
            arguments=json.dumps(tc.get("args") or {}, separators=(",", ":")),
        )
        for index, tc in enumerate(message.tool_calls)
    ]
    usage: Mapping[str, Any] = message.usage_metadata or {}
    text = message.text
    return LLMResponse(
        content=text if text else None,
        tool_calls=calls,
        input_tokens=int(usage.get("input_tokens", 0) or 0),
        output_tokens=int(usage.get("output_tokens", 0) or 0),
        provider=result.provider,
        model=result.model,
        provider_message=message,
    )


# --------------------------------------------------------------------------------------
# Fallback client
# --------------------------------------------------------------------------------------


def _provider_runnable(
    config: ProviderConfig, model: BaseChatModel, tools: list[dict[str, Any]]
) -> Runnable[list[BaseMessage], _ProviderResult]:
    bound = model.bind_tools(tools) if tools else model

    async def _call(messages: list[BaseMessage]) -> _ProviderResult:
        if config.name in PAID_PROVIDERS:
            logger.warning(
                "llm.paid_provider_reached",
                extra={"provider": config.name, "model": config.model},
            )
        try:
            message = await bound.ainvoke(messages)
        except Exception as exc:
            reason = transient_failure_reason(exc)
            if reason is not None:
                logger.warning(
                    "llm.provider_unavailable provider=%s model=%s reason=%s",
                    config.name,
                    config.model,
                    reason,
                    extra={"provider": config.name, "model": config.model, "reason": reason},
                )
                raise ProviderUnavailableError(config.name, reason) from exc
            reason = provider_config_failure_reason(exc)
            if reason is None:
                raise
            # Not transient: an operator must fix the key or model. Say so loudly, then let
            # the next provider answer so one stale setting does not take chat down.
            logger.error(
                "llm.provider_misconfigured provider=%s model=%s reason=%s: check %s_API_KEY "
                "and %s_MODEL",
                config.name,
                config.model,
                reason,
                config.name.upper(),
                config.name.upper(),
                extra={"provider": config.name, "model": config.model, "reason": reason},
            )
            raise ProviderUnavailableError(config.name, reason) from exc
        if not isinstance(message, AIMessage):
            raise LLMError("empty_response")
        return _ProviderResult(provider=config.name, model=config.model, message=message)

    return RunnableLambda(_call, name=f"chat:{config.name}")


class FallbackChatClient:
    """``LLMClient`` over an ordered chain of LangChain chat models."""

    def __init__(self, models: Sequence[tuple[ProviderConfig, BaseChatModel]]) -> None:
        if not models:
            raise ValueError("At least one chat provider is required.")
        self._models = list(models)

    @property
    def model(self) -> str:
        """Primary (first-choice) model; the model that answered is on each response."""
        return self._models[0][0].model

    @property
    def providers(self) -> list[str]:
        return [config.name for config, _ in self._models]

    def build_chain(self, tools: Sequence[ToolSpec]) -> Runnable[list[BaseMessage], Any]:
        definitions = tool_definitions(tools)
        runnables = [_provider_runnable(cfg, model, definitions) for cfg, model in self._models]
        primary, fallbacks = runnables[0], runnables[1:]
        if not fallbacks:
            return primary
        return primary.with_fallbacks(fallbacks, exceptions_to_handle=(ProviderUnavailableError,))

    async def complete(
        self,
        messages: Sequence[ChatMessage],
        tools: Sequence[ToolSpec],
        on_text: TextSink | None = None,
    ) -> LLMResponse:
        if on_text is not None:
            return await self._complete_streaming(messages, tools, on_text)
        chain = self.build_chain(tools)
        try:
            result = await chain.ainvoke(to_langchain_messages(messages))
        except LLMError:
            raise
        except ProviderUnavailableError as exc:
            # Every provider in the chain failed; the code is the first provider's reason.
            raise LLMError(exc.reason) from exc
        except Exception as exc:
            if _is_auth_failure(exc):
                raise LLMError("auth_failed") from exc
            logger.warning(
                "llm.provider_error error_type=%s",
                type(exc).__name__,
                extra={"error_type": type(exc).__name__},
            )
            raise LLMError("provider_error") from exc
        return _to_llm_response(cast(_ProviderResult, result))

    async def _complete_streaming(
        self, messages: Sequence[ChatMessage], tools: Sequence[ToolSpec], on_text: TextSink
    ) -> LLMResponse:
        """Stream one model call, falling back on the same failures as ``complete``.

        A provider can be skipped only before it has produced text: once words have reached
        the user, a mid-answer failure is reported instead of silently restarting elsewhere.
        """
        definitions = tool_definitions(tools)
        lc_messages = to_langchain_messages(messages)
        first_reason: str | None = None
        for config, model in self._models:
            if config.name in PAID_PROVIDERS:
                logger.warning(
                    "llm.paid_provider_reached provider=%s model=%s",
                    config.name,
                    config.model,
                    extra={"provider": config.name, "model": config.model},
                )
            bound = model.bind_tools(definitions) if definitions else model
            aggregate: AIMessageChunk | None = None
            # A model without native streaming yields one complete AIMessage instead.
            whole: AIMessage | None = None
            emitted = False
            try:
                async for chunk in bound.astream(lc_messages):
                    if isinstance(chunk, AIMessageChunk):
                        aggregate = chunk if aggregate is None else aggregate + chunk
                    elif isinstance(chunk, AIMessage):
                        whole = chunk
                    else:
                        continue
                    text = chunk.text
                    if text:
                        emitted = True
                        await on_text(text)
            except Exception as exc:
                reason = transient_failure_reason(exc) or provider_config_failure_reason(exc)
                if emitted or reason is None:
                    if _is_auth_failure(exc):
                        raise LLMError("auth_failed") from exc
                    logger.warning(
                        "llm.provider_error provider=%s error_type=%s",
                        config.name,
                        type(exc).__name__,
                        extra={"provider": config.name, "error_type": type(exc).__name__},
                    )
                    raise LLMError("provider_error") from exc
                log = (
                    logger.error
                    if reason in ("auth_failed", "model_unavailable", "billing_unavailable")
                    else logger.warning
                )
                log(
                    "llm.provider_unavailable provider=%s model=%s reason=%s",
                    config.name,
                    config.model,
                    reason,
                    extra={"provider": config.name, "model": config.model, "reason": reason},
                )
                first_reason = first_reason or reason
                continue
            if whole is not None:
                return _to_llm_response(
                    _ProviderResult(provider=config.name, model=config.model, message=whole)
                )
            if aggregate is None:
                raise LLMError("empty_response")
            message = AIMessage(
                content=aggregate.content,
                additional_kwargs=aggregate.additional_kwargs,
                response_metadata=aggregate.response_metadata,
                tool_calls=aggregate.tool_calls,
                usage_metadata=aggregate.usage_metadata,
                id=aggregate.id,
            )
            return _to_llm_response(
                _ProviderResult(provider=config.name, model=config.model, message=message)
            )
        raise LLMError(first_reason or "provider_error")


def build_fallback_client(settings: Settings) -> FallbackChatClient | None:
    """Fallback client for every configured provider, or None if no key is configured."""
    configs = configured_providers(settings)
    if not configs:
        return None
    return FallbackChatClient(
        [
            (cfg, build_chat_model(cfg, settings, last_in_chain=index == len(configs) - 1))
            for index, cfg in enumerate(configs)
        ]
    )
