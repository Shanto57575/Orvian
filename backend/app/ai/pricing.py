"""Paid-plan list prices used to estimate what each answer would cost.

Costs are tracked even when a free tier served the request, so the demo can show what the
same traffic would cost on a paid plan. Prices are USD per 1M tokens, copied from each
provider's public pricing page when this table was written; providers change them, so treat
the numbers as estimates and update this table when you change models.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class ModelPrice:
    input_per_million: float
    output_per_million: float = 0.0


CHAT_MODEL_PRICES: dict[str, ModelPrice] = {
    # Anthropic Claude (thinking tokens are billed as output tokens)
    "claude-opus-5-6": ModelPrice(4.00, 20.00),
    "claude-opus-5-5": ModelPrice(4.00, 20.00),
    "claude-sonnet-5-6": ModelPrice(2.00, 10.00),
    "claude-sonnet-5-5": ModelPrice(2.00, 10.00),
    "claude-haiku-5-5": ModelPrice(0.10, 0.50),
    # Google Gemini (paid tier)
    "gemini-3.5-flash-lite": ModelPrice(0.30, 2.50),
    "gemini-2.5-flash": ModelPrice(0.30, 2.50),
    "gemini-2.5-flash-lite": ModelPrice(0.10, 0.40),
    "gemini-2.0-flash": ModelPrice(0.10, 0.40),
    # Groq (on-demand)
    "llama-3.3-70b-versatile": ModelPrice(0.59, 0.79),
    "llama-3.1-8b-instant": ModelPrice(0.05, 0.08),
    "openai/gpt-oss-120b": ModelPrice(0.15, 0.60),
    # OpenAI
    "gpt-4o-mini": ModelPrice(0.15, 0.60),
    "gpt-4.1-mini": ModelPrice(0.40, 1.60),
}

EMBEDDING_MODEL_PRICES: dict[str, ModelPrice] = {
    "text-embedding-3-small": ModelPrice(0.02),
    "text-embedding-3-large": ModelPrice(0.13),
}


def chat_cost_usd(model: str, input_tokens: int, output_tokens: int) -> float | None:
    """Estimated paid-plan cost of one chat call, or None for a model not in the table."""
    price = CHAT_MODEL_PRICES.get(model)
    if price is None:
        return None
    return (
        input_tokens * price.input_per_million + output_tokens * price.output_per_million
    ) / 1_000_000


def embedding_cost_usd(model: str, tokens: int) -> float | None:
    """Estimated paid-plan cost of embedding ``tokens`` tokens, or None if unknown."""
    price = EMBEDDING_MODEL_PRICES.get(model)
    if price is None:
        return None
    return tokens * price.input_per_million / 1_000_000
