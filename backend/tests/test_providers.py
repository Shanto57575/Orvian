"""Tests for the LangChain provider fallback chain, pricing and the single embedding model."""

import logging
from typing import Any

import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import ValidationError

from app.ai.embeddings import (
    DeterministicEmbeddingClient,
    EmbeddingError,
    UnconfiguredEmbeddingClient,
    build_embedding_client,
)
from app.ai.llm import LLMError, LLMResponse
from app.ai.orchestrator import ChatOutcome, record_usage, revision_messages
from app.ai.pricing import chat_cost_usd, embedding_cost_usd
from app.ai.providers import (
    ANTHROPIC_FALLBACK_BETA,
    FallbackChatClient,
    ProviderConfig,
    build_chat_model,
    build_fallback_client,
    configured_providers,
    provider_config_failure_reason,
    to_langchain_messages,
    tool_definitions,
    transient_failure_reason,
)
from app.ai.tools import TOOLS
from app.config import Settings


class FakeHTTPError(Exception):
    def __init__(self, status_code: int) -> None:
        super().__init__(f"HTTP {status_code}")
        self.status_code = status_code


class FakeCreditBalanceError(FakeHTTPError):
    """Anthropic's answer when the prepaid credit balance is used up."""

    def __init__(self) -> None:
        super().__init__(400)
        self.args = (
            "Error code: 400 - Your credit balance is too low to access the Anthropic API.",
        )


class APITimeoutError(Exception):
    """Named like the OpenAI/Groq SDK timeout error."""


class FakeChatModel(BaseChatModel):
    """Scripted chat model: each call pops an AIMessage to return or an exception to raise."""

    script: list[Any]
    calls: int = 0

    @property
    def _llm_type(self) -> str:
        return "fake"

    def bind_tools(self, tools: Any, **kwargs: Any) -> "FakeChatModel":
        return self

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        self.calls += 1
        item = self.script.pop(0)
        if isinstance(item, BaseException):
            raise item
        return ChatResult(generations=[ChatGeneration(message=item)])


def _answer(text: str = "Answer.", tokens: tuple[int, int] = (100, 20)) -> AIMessage:
    return AIMessage(
        content=text,
        usage_metadata={
            "input_tokens": tokens[0],
            "output_tokens": tokens[1],
            "total_tokens": tokens[0] + tokens[1],
        },
    )


def _client(*models: tuple[str, FakeChatModel]) -> FallbackChatClient:
    return FallbackChatClient(
        [(ProviderConfig(name=name, model=f"{name}-model", api_key="k"), m) for name, m in models]
    )


MESSAGES = [{"role": "system", "content": "s"}, {"role": "user", "content": "q"}]


# --- provider selection ------------------------------------------------------------------


def test_configured_providers_skips_missing_keys_and_keeps_order() -> None:
    settings = Settings(GEMINI_API_KEY=None, GROQ_API_KEY="g", OPENAI_API_KEY="o")
    assert [p.name for p in configured_providers(settings)] == ["groq", "openai"]


def test_llm_providers_setting_can_pin_one_provider() -> None:
    settings = Settings(LLM_PROVIDERS="gemini", GEMINI_API_KEY="x", OPENAI_API_KEY="o")
    assert [p.name for p in configured_providers(settings)] == ["gemini"]


def test_anthropic_is_first_choice_when_its_key_is_set() -> None:
    settings = Settings(ANTHROPIC_API_KEY="a", GEMINI_API_KEY="g", OPENAI_API_KEY="o")
    providers = configured_providers(settings)
    assert [p.name for p in providers] == ["anthropic", "gemini", "openai"]
    assert providers[0].model == "claude-opus-5-6"


def test_anthropic_request_uses_adaptive_thinking_without_sampling_params() -> None:
    settings = Settings(ANTHROPIC_API_KEY="a", ANTHROPIC_EFFORT="low")
    config = configured_providers(settings)[0]
    model = build_chat_model(config, settings)
    payload = model._get_request_payload([HumanMessage(content="q")])  # type: ignore[attr-defined]
    assert payload["model"] == "claude-opus-5-6"
    assert payload["thinking"] == {"type": "adaptive"}
    assert payload["output_config"]["effort"] == "low"
    assert payload["max_tokens"] == settings.ANTHROPIC_MAX_OUTPUT_TOKENS
    assert payload["fallbacks"] == "default"
    assert payload["betas"] == [ANTHROPIC_FALLBACK_BETA]
    # Current Claude models reject non-default sampling parameters with a 400.
    assert "temperature" not in payload
    assert "top_p" not in payload


def test_no_keys_means_no_providers() -> None:
    assert configured_providers(Settings()) == []


def test_only_the_last_provider_retries() -> None:
    # Retrying an overloaded provider before handing over costs a full timeout per attempt.
    settings = Settings(GEMINI_API_KEY="x", GROQ_API_KEY="g", OPENAI_API_KEY="o", LLM_MAX_RETRIES=2)
    client = build_fallback_client(settings)
    assert client is not None
    # max_retries is on each concrete chat model, not on BaseChatModel.
    retries = {cfg.name: getattr(model, "max_retries") for cfg, model in client._models}  # noqa: B009
    assert retries == {"gemini": 0, "groq": 0, "openai": 2}


@pytest.mark.parametrize("value", ["gemini,claude", "groq,groq"])
def test_invalid_provider_list_rejected(value: str) -> None:
    with pytest.raises(ValidationError):
        Settings(LLM_PROVIDERS=value)


# --- error classification ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("exc", "expected"),
    [
        (FakeHTTPError(429), "rate_limited"),
        (FakeHTTPError(500), "server_error"),
        (FakeHTTPError(503), "server_error"),
        (FakeHTTPError(408), "timeout"),
        (TimeoutError(), "timeout"),
        (APITimeoutError(), "timeout"),
        (FakeHTTPError(400), None),
        (FakeHTTPError(401), None),
        (ValueError("bad"), None),
    ],
)
def test_transient_failure_reason(exc: BaseException, expected: str | None) -> None:
    assert transient_failure_reason(exc) == expected


def test_transient_failure_reason_follows_cause_chain() -> None:
    try:
        try:
            raise FakeHTTPError(429)
        except FakeHTTPError as inner:
            raise RuntimeError("wrapped by an SDK") from inner
    except RuntimeError as outer:
        assert transient_failure_reason(outer) == "rate_limited"


# --- fallback chain ----------------------------------------------------------------------


async def test_rate_limited_primary_falls_back_to_next_provider() -> None:
    gemini = FakeChatModel(script=[FakeHTTPError(429)])
    groq = FakeChatModel(script=[_answer("From Groq.")])
    response = await _client(("gemini", gemini), ("groq", groq)).complete(MESSAGES, [])
    assert response.content == "From Groq."
    assert response.provider == "groq"
    assert response.model == "groq-model"
    assert (response.input_tokens, response.output_tokens) == (100, 20)
    assert gemini.calls == 1 and groq.calls == 1


@pytest.mark.parametrize("status", [500, 503])
async def test_server_error_falls_back(status: int) -> None:
    gemini = FakeChatModel(script=[FakeHTTPError(status)])
    groq = FakeChatModel(script=[_answer()])
    response = await _client(("gemini", gemini), ("groq", groq)).complete(MESSAGES, [])
    assert response.provider == "groq"


async def test_timeout_falls_back() -> None:
    gemini = FakeChatModel(script=[APITimeoutError()])
    groq = FakeChatModel(script=[_answer()])
    response = await _client(("gemini", gemini), ("groq", groq)).complete(MESSAGES, [])
    assert response.provider == "groq"


async def test_non_transient_error_does_not_fall_back() -> None:
    gemini = FakeChatModel(script=[FakeHTTPError(400)])
    groq = FakeChatModel(script=[_answer()])
    with pytest.raises(LLMError) as err:
        await _client(("gemini", gemini), ("groq", groq)).complete(MESSAGES, [])
    assert err.value.code == "provider_error"
    assert groq.calls == 0


@pytest.mark.parametrize("status", [401, 403, 404])
async def test_provider_specific_failure_falls_back_and_logs_error(
    status: int, caplog: pytest.LogCaptureFixture
) -> None:
    """A revoked key or retired model on one provider must not take chat down."""
    gemini = FakeChatModel(script=[FakeHTTPError(status)])
    groq = FakeChatModel(script=[_answer("From Groq.")])
    with caplog.at_level(logging.ERROR, logger="app.ai.providers"):
        response = await _client(("gemini", gemini), ("groq", groq)).complete(MESSAGES, [])
    assert response.content == "From Groq."
    assert groq.calls == 1
    record = next(r for r in caplog.records if r.levelno == logging.ERROR)
    assert "provider=gemini" in record.getMessage()
    assert "GEMINI_MODEL" in record.getMessage()


@pytest.mark.parametrize(("status", "code"), [(401, "auth_failed"), (404, "model_unavailable")])
async def test_provider_specific_failure_everywhere_is_reported(status: int, code: str) -> None:
    client = _client(
        ("gemini", FakeChatModel(script=[FakeHTTPError(status)])),
        ("groq", FakeChatModel(script=[FakeHTTPError(status)])),
    )
    with pytest.raises(LLMError) as err:
        await client.complete(MESSAGES, [])
    assert err.value.code == code


def test_provider_config_failure_reason() -> None:
    assert provider_config_failure_reason(FakeHTTPError(401)) == "auth_failed"
    assert provider_config_failure_reason(FakeHTTPError(403)) == "auth_failed"
    assert provider_config_failure_reason(FakeHTTPError(404)) == "model_unavailable"
    assert provider_config_failure_reason(FakeHTTPError(400)) is None
    assert provider_config_failure_reason(FakeCreditBalanceError()) == "billing_unavailable"
    assert provider_config_failure_reason(FakeHTTPError(429)) is None


@pytest.mark.parametrize("streaming", [False, True])
async def test_exhausted_anthropic_credit_falls_back(streaming: bool) -> None:
    """Running out of prepaid Claude credit must hand over to the next provider, not fail."""
    anthropic = FakeChatModel(script=[FakeCreditBalanceError()])
    gemini = FakeChatModel(script=[_answer("From Gemini.")])

    async def on_text(text: str) -> None:
        return None

    response = await _client(("anthropic", anthropic), ("gemini", gemini)).complete(
        MESSAGES, [], on_text=on_text if streaming else None
    )
    assert response.content == "From Gemini."
    assert response.provider == "gemini"


async def test_refusal_returns_no_text_or_tool_calls() -> None:
    refused = AIMessage(
        content="Partial",
        tool_calls=[{"id": "c1", "name": "list_customers", "args": {}, "type": "tool_call"}],
        response_metadata={"stop_reason": "refusal"},
        usage_metadata={"input_tokens": 50, "output_tokens": 5, "total_tokens": 55},
    )
    client = _client(("anthropic", FakeChatModel(script=[refused])))
    response = await client.complete(MESSAGES, [])
    assert response.content is None
    assert response.tool_calls == []
    assert (response.input_tokens, response.output_tokens) == (50, 5)


def test_rewrite_request_replays_the_native_answer() -> None:
    """History only grows: the rejected answer is sent back as the provider's own message."""
    native = AIMessage(content=[{"type": "text", "text": "Total 9,999.00 USD."}])
    response = LLMResponse("Total 9,999.00 USD.", [], 10, 5, "anthropic", "m", native)
    rejected, request = revision_messages(response, "Rewrite without 9,999.00.")
    assert to_langchain_messages([rejected])[0] is native
    assert request["role"] == "user"


async def test_all_providers_unavailable_raises_llm_error() -> None:
    client = _client(
        ("gemini", FakeChatModel(script=[FakeHTTPError(429)])),
        ("groq", FakeChatModel(script=[FakeHTTPError(503)])),
        ("openai", FakeChatModel(script=[FakeHTTPError(429)])),
    )
    with pytest.raises(LLMError) as err:
        await client.complete(MESSAGES, [])
    assert err.value.code == "rate_limited"


async def test_reaching_openai_logs_warning(caplog: pytest.LogCaptureFixture) -> None:
    client = _client(
        ("gemini", FakeChatModel(script=[FakeHTTPError(429)])),
        ("openai", FakeChatModel(script=[_answer()])),
    )
    with caplog.at_level(logging.WARNING, logger="app.ai.providers"):
        response = await client.complete(MESSAGES, [])
    assert response.provider == "openai"
    assert any(r.message == "llm.paid_provider_reached" for r in caplog.records)


async def test_free_provider_success_does_not_warn(caplog: pytest.LogCaptureFixture) -> None:
    client = _client(("gemini", FakeChatModel(script=[_answer()])))
    with caplog.at_level(logging.WARNING, logger="app.ai.providers"):
        await client.complete(MESSAGES, [])
    assert not any(r.message == "llm.paid_provider_reached" for r in caplog.records)


async def test_tool_calls_are_converted_to_json_arguments() -> None:
    message = AIMessage(
        content="",
        tool_calls=[{"id": "c1", "name": "search_customers", "args": {"query": "acme"}}],
    )
    response = await _client(("gemini", FakeChatModel(script=[message]))).complete(MESSAGES, [])
    assert response.content is None
    assert [(c.id, c.name, c.arguments) for c in response.tool_calls] == [
        ("c1", "search_customers", '{"query":"acme"}')
    ]
    assert response.provider_message is message


# --- message conversion and schemas ------------------------------------------------------


def test_message_conversion_reuses_native_provider_message() -> None:
    native = AIMessage(content="", tool_calls=[{"id": "c1", "name": "t", "args": {}}])
    converted = to_langchain_messages(
        [
            {"role": "user", "content": "q"},
            {"role": "assistant", "content": None, "tool_calls": [], "provider_message": native},
            {"role": "tool", "tool_call_id": "c1", "content": "{}"},
        ]
    )
    assert isinstance(converted[0], HumanMessage)
    assert converted[1] is native
    assert isinstance(converted[2], ToolMessage) and converted[2].tool_call_id == "c1"


def test_message_conversion_rebuilds_tool_calls_from_chat_format() -> None:
    converted = to_langchain_messages(
        [
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "c9",
                        "type": "function",
                        "function": {"name": "search_customers", "arguments": '{"query":"a"}'},
                    }
                ],
            }
        ]
    )
    assert isinstance(converted[0], AIMessage)
    assert converted[0].tool_calls[0]["args"] == {"query": "a"}


def test_message_conversion_rejects_unknown_role() -> None:
    with pytest.raises(ValueError):
        to_langchain_messages([{"role": "developer", "content": "x"}])


def test_tool_definitions_are_portable_across_providers() -> None:
    definitions = tool_definitions(list(TOOLS.values()))
    as_text = str(definitions)
    for keyword in ("anyOf", "additionalProperties", "pattern", "'title'"):
        assert keyword not in as_text
    by_name = {d["function"]["name"]: d["function"]["parameters"] for d in definitions}
    unpaid = by_name["list_unpaid_invoices"]
    assert "customer_ref" in unpaid["properties"]
    assert "customer_ref" not in unpaid.get("required", [])
    assert unpaid["properties"]["customer_ref"]["type"] == "string"


# --- pricing -----------------------------------------------------------------------------


def test_cost_is_estimated_even_for_free_tier_models() -> None:
    cost = chat_cost_usd("gemini-2.5-flash", 1_000_000, 1_000_000)
    assert cost == pytest.approx(0.30 + 2.50)
    assert chat_cost_usd("unknown-model", 10, 10) is None
    assert embedding_cost_usd("text-embedding-3-small", 1_000_000) == pytest.approx(0.02)
    assert chat_cost_usd("claude-opus-5-6", 1_000_000, 1_000_000) == pytest.approx(4.0 + 20.0)


def test_record_usage_accumulates_cost_across_providers() -> None:
    outcome = ChatOutcome(answer="", status="ok")
    record_usage(outcome, LLMResponse(None, [], 1000, 100, "gemini", "gemini-2.5-flash"))
    record_usage(outcome, LLMResponse("a", [], 2000, 50, "openai", "gpt-4o-mini"))
    assert (outcome.input_tokens, outcome.output_tokens) == (3000, 150)
    assert (outcome.provider, outcome.model) == ("openai", "gpt-4o-mini")
    expected = (1000 * 0.30 + 100 * 2.50 + 2000 * 0.15 + 50 * 0.60) / 1_000_000
    assert outcome.llm_cost_usd == pytest.approx(expected)


# --- single embedding model --------------------------------------------------------------


async def test_missing_embedding_key_disables_search_instead_of_falling_back() -> None:
    client = build_embedding_client(Settings(EMBEDDING_PROVIDER="openai"))
    assert isinstance(client, UnconfiguredEmbeddingClient)
    assert client.model == "text-embedding-3-small"
    with pytest.raises(EmbeddingError) as err:
        await client.embed_texts(["late fee"])
    assert err.value.code == "not_configured"


def test_deterministic_embedder_only_when_explicitly_configured() -> None:
    settings = Settings(EMBEDDING_PROVIDER="deterministic", OPENAI_API_KEY="o")
    assert isinstance(build_embedding_client(settings), DeterministicEmbeddingClient)


async def test_streaming_falls_back_before_any_text_and_streams_the_answer() -> None:
    gemini = FakeChatModel(script=[FakeHTTPError(503)])
    groq = FakeChatModel(script=[_answer("Streamed from Groq.")])
    received: list[str] = []

    async def on_text(text: str) -> None:
        received.append(text)

    response = await _client(("gemini", gemini), ("groq", groq)).complete(
        MESSAGES, [], on_text=on_text
    )

    assert "".join(received) == "Streamed from Groq."
    assert response.content == "Streamed from Groq."
    assert response.provider == "groq"
    assert (response.input_tokens, response.output_tokens) == (100, 20)


async def test_streaming_reports_a_bad_request_without_fallback() -> None:
    gemini = FakeChatModel(script=[FakeHTTPError(400)])
    groq = FakeChatModel(script=[_answer()])

    async def on_text(text: str) -> None:
        return None

    with pytest.raises(LLMError) as err:
        await _client(("gemini", gemini), ("groq", groq)).complete(MESSAGES, [], on_text=on_text)
    assert err.value.code == "provider_error"
    assert groq.calls == 0
