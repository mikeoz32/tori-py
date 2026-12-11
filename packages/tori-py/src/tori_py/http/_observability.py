"""Sanitized diagnostics for framework-owned HTTP failure boundaries."""

import uuid

from tori_py.core.protocols import Logger
from tori_py.logging import clear_log_context


def log_http_emergency(logger: Logger, code: str) -> None:
    """Emit a value-free emergency event safe for untrusted request failures."""

    with clear_log_context():
        logger.error(code, event_id=str(uuid.uuid4()))


__all__ = ["log_http_emergency"]
