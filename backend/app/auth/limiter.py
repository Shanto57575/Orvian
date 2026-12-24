"""Per-client rate limits, attached to routes as dependencies.

Counters live in ``RATE_LIMIT_STORAGE_URI``: in memory by default (one process), or a shared
Redis when several instances serve requests (serverless). If Redis is unreachable, limits fall
back to this instance's memory instead of failing the request.
"""

import logging
import time
from collections.abc import Awaitable, Callable
from typing import cast

from fastapi import HTTPException, status
from limits import RateLimitItem, parse
from limits.aio.storage import MemoryStorage, Storage
from limits.aio.strategies import FixedWindowRateLimiter
from limits.errors import StorageError
from limits.storage import storage_from_string
from starlette.requests import Request

from app.config import get_settings

settings = get_settings()
logger = logging.getLogger(__name__)

# A dead Redis must not add its connect timeout to every request.
SHARED_STORE_RETRY_SECONDS = 30.0
_SHARED_STORE_TIMEOUT_SECONDS = 1.0


def client_ip(request: Request) -> str:
    """The client's IP: from the platform's trusted header if configured, else the peer."""
    header = settings.CLIENT_IP_HEADER
    if header:
        first = request.headers.get(header, "").split(",")[0].strip()
        if first:
            return first
    return request.client.host if request.client else "unknown"


def _shared_storage(uri: str) -> Storage | None:
    """The Redis store for ``uri``, or None for the in-memory default."""
    if uri.startswith("memory://"):
        return None
    return cast(
        Storage,
        storage_from_string(
            f"async+{uri}",
            wrap_exceptions=True,
            implementation="redispy",
            socket_connect_timeout=_SHARED_STORE_TIMEOUT_SECONDS,
            socket_timeout=_SHARED_STORE_TIMEOUT_SECONDS,
        ),
    )


class RateLimiter:
    """Fixed-window limits keyed by route and client IP."""

    def __init__(self, storage_uri: str = "memory://") -> None:
        self.enabled = True
        shared = _shared_storage(storage_uri)
        self._shared = FixedWindowRateLimiter(shared) if shared is not None else None
        self._local = FixedWindowRateLimiter(MemoryStorage())
        self._shared_retry_at = 0.0

    def limit(self, rule: str) -> Callable[[Request], Awaitable[None]]:
        """A dependency allowing ``rule`` (e.g. ``"5/minute"``) requests per client.

        Use it in a route's ``dependencies=[...]``: it then runs before sign-in and database
        work, so refused requests stay cheap.
        """
        item = parse(rule)

        async def check(request: Request) -> None:
            if not self.enabled:
                return
            route = getattr(request.scope.get("route"), "path", request.url.path)
            retry_after = await self._hit(item, route, client_ip(request))
            if retry_after is None:
                return
            logger.warning("rate_limit.exceeded route=%s", route, extra={"route": route})
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Too many requests. Please try again in {retry_after} seconds.",
                headers={"Retry-After": str(retry_after)},
            )

        return check

    async def _hit(self, item: RateLimitItem, route: str, client: str) -> int | None:
        """Count one request. None when allowed, else seconds until the window resets."""
        if self._shared is not None and time.monotonic() >= self._shared_retry_at:
            try:
                return await self._count(self._shared, item, route, client)
            except StorageError as exc:
                self._shared_retry_at = time.monotonic() + SHARED_STORE_RETRY_SECONDS
                logger.error(
                    "rate_limit.shared_store_unavailable error_type=%s: using this "
                    "instance's memory",
                    type(exc.storage_error).__name__,
                )
        return await self._count(self._local, item, route, client)

    @staticmethod
    async def _count(
        strategy: FixedWindowRateLimiter, item: RateLimitItem, route: str, client: str
    ) -> int | None:
        if await strategy.hit(item, route, client):
            return None
        window = await strategy.get_window_stats(item, route, client)
        return max(1, round(window.reset_time - time.time()))


limiter = RateLimiter(settings.RATE_LIMIT_STORAGE_URI)
