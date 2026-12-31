from __future__ import annotations

import logging

from app.core.security import mask_secret


class DesensitizeFilter(logging.Filter):
    """Strip API keys and tokens out of log records."""

    _markers = ("sk-", "Bearer ", "api_key", "password")

    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        for m in self._markers:
            if m in msg:
                msg = msg.replace(m, "***")
        record.msg = msg
        record.args = ()
        return True


def setup_logging() -> None:
    handler = logging.StreamHandler()
    handler.addFilter(DesensitizeFilter())
    handler.setFormatter(
        logging.Formatter("%(asctime)s | %(levelname)-7s | %(name)s | %(message)s")
    )
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)


def safe_log_value(value: str) -> str:
    return mask_secret(value)
