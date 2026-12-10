"""Work a request starts but must not hold its response for (email delivery).

Emails are sent after the response so that response time does not reveal whether an account
exists. Fire-and-forget ``asyncio`` tasks are not enough on serverless hosts (Vercel): once the
response is sent the instance may be suspended and the task never finishes. Tasks registered
with ``track`` are awaited by ``FinishRequestWork`` after the response has been sent, so the
invocation stays alive until they are done, like Starlette's ``BackgroundTasks``.
"""

import asyncio
from contextvars import ContextVar
from typing import Any

from starlette.types import ASGIApp, Receive, Scope, Send

_request_tasks: ContextVar[set[asyncio.Task[Any]] | None] = ContextVar(
    "orvian_request_tasks", default=None
)


def track(task: asyncio.Task[Any]) -> asyncio.Task[Any]:
    """Have the current request wait for ``task`` after its response (no-op outside one)."""
    tasks = _request_tasks.get()
    if tasks is not None:
        tasks.add(task)
    return task


class FinishRequestWork:
    """ASGI middleware: after the response is sent, await the tasks the request tracked."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        tasks: set[asyncio.Task[Any]] = set()
        token = _request_tasks.set(tasks)
        try:
            await self.app(scope, receive, send)
        finally:
            _request_tasks.reset(token)
            if tasks:
                # Each task logs its own failures; one failing must not affect the others.
                await asyncio.gather(*tasks, return_exceptions=True)
