"""Select which orchestrator answers a question: the LangGraph port or the original loop.

Both take the same keyword arguments and return the same ``ChatOutcome``; keeping the
original loop selectable lets the eval suite compare the two on identical cases.
"""

from collections.abc import Awaitable, Callable
from typing import Any, Literal

from app.ai.graph import run_chat_graph
from app.ai.orchestrator import ChatOutcome, run_chat

OrchestratorName = Literal["graph", "loop"]
ChatRunner = Callable[..., Awaitable[ChatOutcome]]

_RUNNERS: dict[str, ChatRunner] = {"graph": run_chat_graph, "loop": run_chat}


def get_chat_runner(name: OrchestratorName) -> ChatRunner:
    return _RUNNERS[name]


async def run_with(name: OrchestratorName, **kwargs: Any) -> ChatOutcome:
    return await get_chat_runner(name)(**kwargs)
