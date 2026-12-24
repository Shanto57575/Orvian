"""Logging setup. Without it Python drops INFO records, including the per-answer usage and
cost telemetry (``chat.completed``).

Production writes one JSON object per line, so a log viewer can filter on fields such as
``correlation_id`` or ``estimated_cost_usd``; development writes readable text. Callers must
never pass message text, document contents or credentials as fields.
"""

import json
import logging
import logging.config
from datetime import UTC, datetime
from typing import Any

# Attributes every LogRecord has; anything else came from ``extra=``.
_STANDARD_ATTRS = frozenset(vars(logging.makeLogRecord({}))) | {"message", "asctime", "taskName"}


def _extra_fields(record: logging.LogRecord) -> dict[str, Any]:
    return {k: v for k, v in vars(record).items() if k not in _STANDARD_ATTRS}


class JsonFormatter(logging.Formatter):
    """One JSON object per record: time, level, logger, message and the ``extra`` fields."""

    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            **_extra_fields(record),
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, default=str, ensure_ascii=False)


class TextFormatter(logging.Formatter):
    """Readable single line with the ``extra`` fields appended as key=value."""

    def __init__(self) -> None:
        super().__init__("%(asctime)s %(levelname)-7s %(name)s: %(message)s")

    def formatMessage(self, record: logging.LogRecord) -> str:
        line = super().formatMessage(record)
        fields = " ".join(f"{k}={v}" for k, v in _extra_fields(record).items())
        return f"{line} {fields}" if fields else line


def configure_logging(level: str, *, json_output: bool) -> None:
    """Send ``app.*`` records at ``level`` and everyone else's warnings to stderr.

    Libraries stay at WARNING because some log request URLs or payloads at INFO.
    """
    logging.config.dictConfig(
        {
            "version": 1,
            "disable_existing_loggers": False,
            "formatters": {"default": {"()": JsonFormatter if json_output else TextFormatter}},
            "handlers": {"stderr": {"class": "logging.StreamHandler", "formatter": "default"}},
            "root": {"level": "WARNING", "handlers": ["stderr"]},
            "loggers": {"app": {"level": level}},
        }
    )
