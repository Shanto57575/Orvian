"""Rate limiting configuration using slowapi.

Counters live in ``RATE_LIMIT_STORAGE_URI``: in memory by default (one process), or a shared
store such as Redis when several instances serve requests (serverless). If the shared store
is unreachable, limits fall back to memory instead of failing the request.
"""

from slowapi import Limiter
from slowapi.util import get_remote_address
from starlette.requests import Request

from app.config import get_settings

settings = get_settings()


def client_ip(request: Request) -> str:
    """The client's IP: from the platform's trusted header if configured, else the peer."""
    header = settings.CLIENT_IP_HEADER
    if header:
        first = request.headers.get(header, "").split(",")[0].strip()
        if first:
            return first
    return get_remote_address(request)


limiter = Limiter(
    key_func=client_ip,
    default_limits=[],
    headers_enabled=False,
    storage_uri=settings.RATE_LIMIT_STORAGE_URI,
    in_memory_fallback_enabled=True,
)
