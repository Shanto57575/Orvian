"""Health check and service status endpoints."""

import asyncio
import logging
from typing import Literal

from fastapi import APIRouter, Depends, Response, status
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.session import get_db_session

router = APIRouter()
logger = logging.getLogger(__name__)
settings = get_settings()

# Long enough for a suspended Neon compute to wake, short enough for the frontend's 8 s wait.
DATABASE_CHECK_TIMEOUT_SECONDS = 6.0


class HealthResponse(BaseModel):
    """Schema for health status response."""

    status: Literal["healthy", "unhealthy"]
    database: Literal["ok", "unavailable"]
    project: str
    environment: str
    debug: bool


class LivenessResponse(BaseModel):
    status: Literal["alive"] = "alive"


async def _database_ok(db: AsyncSession) -> bool:
    try:
        async with asyncio.timeout(DATABASE_CHECK_TIMEOUT_SECONDS):
            await db.execute(text("SELECT 1"))
    except (SQLAlchemyError, OSError, TimeoutError) as exc:
        # The type only: driver messages can name the host and user.
        logger.error("health.database_unavailable error_type=%s", type(exc).__name__)
        return False
    return True


@router.get("", response_model=HealthResponse, responses={503: {"model": HealthResponse}})
async def check_health(
    response: Response, db: AsyncSession = Depends(get_db_session)
) -> HealthResponse:
    """Whether the service can answer requests: 200, or 503 when the database is unreachable."""
    database_ok = await _database_ok(db)
    if not database_ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return HealthResponse(
        status="healthy" if database_ok else "unhealthy",
        database="ok" if database_ok else "unavailable",
        project=settings.PROJECT_NAME,
        environment=settings.ENVIRONMENT,
        debug=settings.DEBUG,
    )


@router.get("/live", response_model=LivenessResponse)
async def check_liveness() -> LivenessResponse:
    """The process is up. No database query, so frequent probes do not keep Neon awake."""
    return LivenessResponse()
