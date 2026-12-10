"""What may reach the user while an answer is still being written.

The grounding check (``evaluate_final_answer``) runs on the finished answer and can withhold
it. Live text is allowed only once a database tool has returned data in this turn (see
``looks_ungrounded``); policy-only and tool-free answers are sent whole, after checking. If the
figure check (``unsupported_figures``) sends an answer back for a rewrite, ``discard`` emits a
``reset`` so the client clears it before the rewrite streams.

Citation tags are filtered as they stream: a tag is shown only if it names an excerpt that was
actually retrieved this turn. The finished, verified answer is always sent last and replaces
whatever was streamed.
"""

from collections.abc import Awaitable, Callable, Sequence
from typing import Any

from app.ai.llm import TextSink
from app.ai.tools import SQL_BUSINESS_TOOLS, ToolExecution

ChatEvent = dict[str, Any]
ChatEventSink = Callable[[ChatEvent], Awaitable[None]]

# Longest text held back while waiting for "]" to decide whether "[" opens a citation tag.
_MAX_PENDING_TAG = 160


def _retrieved_citation_ids(executions: Sequence[ToolExecution]) -> set[str]:
    from app.ai.orchestrator import retrieved_citation_ids

    return retrieved_citation_ids(executions)


class AnswerStream:
    """Forwards progress and (when safe) answer text for one chat turn to ``sink``."""

    def __init__(self, sink: ChatEventSink | None) -> None:
        self._sink = sink
        self._pending = ""
        self._streamed = False
        self._allowed: set[str] = set()

    @property
    def enabled(self) -> bool:
        return self._sink is not None

    async def tool_started(self, name: str) -> None:
        if self._sink is not None:
            await self._sink({"type": "step", "tool": name})

    def text_sink(self, executions: Sequence[ToolExecution]) -> TextSink | None:
        """A sink for the next model call, or None when its text must wait for checking."""
        if self._sink is None:
            return None
        if not any(ex.ok and ex.name in SQL_BUSINESS_TOOLS for ex in executions):
            return None
        self._allowed = _retrieved_citation_ids(executions)
        self._pending = ""
        return self._on_text

    async def response_finished(self, had_tool_calls: bool) -> None:
        """Call after each model response that was given a text sink."""
        if self._sink is None:
            return
        if had_tool_calls:
            # The text was a preamble to more lookups, not the answer: take it back.
            self._pending = ""
            if self._streamed:
                self._streamed = False
                await self._sink({"type": "reset"})
            return
        if self._pending:
            await self._emit(self._pending)
            self._pending = ""

    async def discard(self) -> None:
        """Take back any streamed text (the answer is being rewritten)."""
        self._pending = ""
        if self._sink is not None and self._streamed:
            self._streamed = False
            await self._sink({"type": "reset"})

    async def _on_text(self, text: str) -> None:
        await self._emit(self._filter(text))

    async def _emit(self, text: str) -> None:
        if text and self._sink is not None:
            self._streamed = True
            await self._sink({"type": "delta", "text": text})

    def _filter(self, text: str) -> str:
        from app.ai.orchestrator import CITATION_TAG_RE, split_citation_groups

        buffer = self._pending + text
        self._pending = ""
        out: list[str] = []
        i = 0
        while i < len(buffer):
            start = buffer.find("[", i)
            if start == -1:
                out.append(buffer[i:])
                break
            out.append(buffer[i:start])
            end = buffer.find("]", start)
            if end == -1:
                if len(buffer) - start <= _MAX_PENDING_TAG:
                    self._pending = buffer[start:]
                    break
                out.append("[")
                i = start + 1
                continue
            if "[" in buffer[start + 1 : end]:
                # Not a tag yet: an earlier "[" without its own "]". Re-scan from the next one.
                out.append("[")
                i = start + 1
                continue
            candidate = buffer[start : end + 1]
            # A grouped tag becomes one tag per ID; any ID not retrieved this turn is dropped.
            out.append(
                CITATION_TAG_RE.sub(
                    lambda m: m.group(0) if m.group(1) in self._allowed else "",
                    split_citation_groups(candidate),
                )
            )
            i = end + 1
        return "".join(out)
