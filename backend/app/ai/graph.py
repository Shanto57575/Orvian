"""LangGraph version of the bounded tool-calling orchestrator.

Graph::

    START -> agent --(tool calls, within budget)--> tools --(iterations left)--> agent
               |                                       |
               |--(tool calls, over budget)------------+--(no iterations left)--> abstain
               |
               +--(final text)--> verify --(grounded)--> respond -> END
                                        +--(empty / ungrounded)--> abstain -> END

It is a port of ``app.ai.orchestrator.run_chat`` and must behave identically: it reuses the
same limit check, the same Pydantic-validated tool execution (``execute_tool``) and the same
grounding checks (``evaluate_final_answer``). No checkpointer is used: a request is answered
in one pass and nothing needs to be resumed. There is no human-in-the-loop step because every
tool is read-only.

Services and the LLM client are bound by closure when the graph is built, so the state holds
only plain data.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any, Literal, TypedDict, cast

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from app.ai.llm import ChatMessage, LLMClient, LLMResponse
from app.ai.orchestrator import (
    LIMIT_REACHED_ANSWER,
    ChatOutcome,
    ChatStatus,
    assistant_message_for,
    available_tool_specs,
    complete_turn,
    evaluate_final_answer,
    exceeds_limits,
    initial_messages,
    record_usage,
    revision_messages,
    revision_request,
    tool_result_message,
)
from app.ai.prompts import CompanyContext
from app.ai.streaming import AnswerStream, ChatEventSink
from app.ai.tools import ToolExecution, execute_tool
from app.business.service import BusinessDataService
from app.documents.service import DocumentRetrievalService
from app.schemas.chat import DocumentCitation

AbstainReason = Literal["limit_reached", "ungrounded"]


class ChatGraphState(TypedDict):
    messages: list[ChatMessage]
    executions: list[ToolExecution]
    last_response: LLMResponse | None
    iterations: int
    question: str
    revisions: int  # rewrites requested (unsupported figures or a missing citation)
    usage: ChatOutcome  # token/provider/cost accumulator (answer fields unused here)
    status: ChatStatus | Literal["revise"] | None
    answer: str
    citations: list[DocumentCitation]
    abstain_reason: AbstainReason | None


@dataclass(frozen=True)
class GraphLimits:
    max_iterations: int
    max_tool_calls: int
    max_input_tokens: int


def build_chat_graph(
    *,
    llm: LLMClient,
    service: BusinessDataService,
    document_service: DocumentRetrievalService | None,
    limits: GraphLimits,
    stream: AnswerStream | None = None,
) -> CompiledStateGraph[ChatGraphState, Any, ChatGraphState, ChatGraphState]:
    tool_specs = available_tool_specs(document_service)
    answer_stream = stream or AnswerStream(None)

    async def agent(state: ChatGraphState) -> dict[str, Any]:
        response = await complete_turn(
            llm, state["messages"], tool_specs, answer_stream, state["executions"]
        )
        record_usage(state["usage"], response)
        return {"last_response": response, "iterations": state["iterations"] + 1}

    def route_after_agent(state: ChatGraphState) -> Literal["tools", "verify", "abstain"]:
        response = state["last_response"]
        assert response is not None
        if not response.tool_calls:
            return "verify"
        if exceeds_limits(
            executed_calls=len(state["executions"]),
            requested_calls=len(response.tool_calls),
            input_tokens=state["usage"].input_tokens,
            max_tool_calls=limits.max_tool_calls,
            max_input_tokens=limits.max_input_tokens,
        ):
            return "abstain"
        return "tools"

    async def tools(state: ChatGraphState) -> dict[str, Any]:
        response = state["last_response"]
        assert response is not None
        messages = [*state["messages"], assistant_message_for(response)]
        executions = list(state["executions"])
        # Sequential on purpose: one read-only AsyncSession is not concurrency-safe.
        for call in response.tool_calls:
            await answer_stream.tool_started(call.name)
            execution = await execute_tool(
                service, call.name, call.arguments, document_service=document_service
            )
            executions.append(execution)
            messages.append(tool_result_message(call.id, execution))
        return {"messages": messages, "executions": executions}

    def route_after_tools(state: ChatGraphState) -> Literal["agent", "abstain"]:
        # A requested rewrite gets its own model call on top of max_iterations.
        budget = limits.max_iterations + state["revisions"]
        return "agent" if state["iterations"] < budget else "abstain"

    async def verify(state: ChatGraphState) -> dict[str, Any]:
        response = state["last_response"]
        assert response is not None
        request = revision_request(
            response, state["executions"], state["question"], state["revisions"]
        )
        if request:
            await answer_stream.discard()
            return {
                "messages": [*state["messages"], *revision_messages(response, request)],
                "revisions": state["revisions"] + 1,
                "status": "revise",
            }
        status, answer, citations = evaluate_final_answer(
            response.content, state["executions"], state["question"]
        )
        if status == "ok":
            return {"status": status, "answer": answer, "citations": citations}
        return {
            "status": status,
            "answer": answer,
            "citations": [],
            "abstain_reason": "ungrounded",
        }

    def route_after_verify(state: ChatGraphState) -> Literal["agent", "respond", "abstain"]:
        if state["status"] == "revise":
            return "agent"
        return "respond" if state["status"] == "ok" else "abstain"

    def respond(state: ChatGraphState) -> dict[str, Any]:
        return {}

    def abstain(state: ChatGraphState) -> dict[str, Any]:
        if state["abstain_reason"] == "ungrounded":
            # verify already chose the abstention message (empty vs. ungrounded).
            return {"citations": []}
        return {
            "status": "limit_reached",
            "answer": LIMIT_REACHED_ANSWER,
            "citations": [],
            "abstain_reason": "limit_reached",
        }

    graph = StateGraph(ChatGraphState)
    graph.add_node("agent", agent)
    graph.add_node("tools", tools)
    graph.add_node("verify", verify)
    graph.add_node("respond", respond)
    graph.add_node("abstain", abstain)
    graph.add_edge(START, "agent")
    graph.add_conditional_edges("agent", route_after_agent, ["tools", "verify", "abstain"])
    graph.add_conditional_edges("tools", route_after_tools, ["agent", "abstain"])
    graph.add_conditional_edges("verify", route_after_verify, ["agent", "respond", "abstain"])
    graph.add_edge("respond", END)
    graph.add_edge("abstain", END)
    return graph.compile()


async def run_chat_graph(
    *,
    llm: LLMClient,
    service: BusinessDataService,
    message: str,
    as_of: date,
    max_iterations: int,
    max_tool_calls: int,
    document_service: DocumentRetrievalService | None = None,
    max_input_tokens: int = 16000,
    history: Sequence[Mapping[str, str]] = (),
    company: CompanyContext | None = None,
    events: ChatEventSink | None = None,
) -> ChatOutcome:
    """Same contract as ``run_chat``; ``LLMError`` from the client propagates."""
    limits = GraphLimits(max_iterations, max_tool_calls, max_input_tokens)
    graph = build_chat_graph(
        llm=llm,
        service=service,
        document_service=document_service,
        limits=limits,
        stream=AnswerStream(events),
    )
    usage = ChatOutcome(answer="", status="ok")
    initial: ChatGraphState = {
        "messages": initial_messages(message, as_of, history, company),
        "executions": [],
        "last_response": None,
        "iterations": 0,
        "question": message,
        "revisions": 0,
        "usage": usage,
        "status": None,
        "answer": "",
        "citations": [],
        "abstain_reason": None,
    }
    # Each loop is two super-steps (agent + tools); the limits above end it well before this.
    final = await graph.ainvoke(initial, {"recursion_limit": 2 * max_iterations + 10})
    status = final["status"]
    assert status is not None and status != "revise"
    usage.status = status
    usage.answer = final["answer"]
    usage.citations = final["citations"]
    usage.tool_calls = final["executions"]
    return usage


def chat_graph_mermaid() -> str:
    """Mermaid diagram of the compiled graph (used to keep the README diagram honest)."""
    # Nothing is called while building, so no real client or service is needed.
    graph = build_chat_graph(
        llm=cast(LLMClient, None),
        service=cast(BusinessDataService, None),
        document_service=None,
        limits=GraphLimits(1, 1, 1),
    )
    return graph.get_graph().draw_mermaid()
