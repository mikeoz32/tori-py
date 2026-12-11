"""Structured logging and driver-neutral correlation context."""

from __future__ import annotations

import contextvars
import logging as std_logging
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from types import TracebackType

from tori_py.core.modules import DeferredModule, ModuleSpec
from tori_py.core.protocols import Logger
from tori_py.core.providers import FactoryProvider

_RESERVED_FIELDS = frozenset(
    {
        "application",
        "module",
        "provider",
        "route",
        "scope",
        "request_id",
        "resource_state",
    }
)
_correlation: contextvars.ContextVar[Mapping[str, object] | None] = (
    contextvars.ContextVar(
        "tori_py_log_correlation",
        default=None,
    )
)
_application_logger: contextvars.ContextVar[Logger | None] = contextvars.ContextVar(
    "tori_py_application_logger",
    default=None,
)
_sanitized_logging: contextvars.ContextVar[bool] = contextvars.ContextVar(
    "tori_py_sanitized_logging",
    default=False,
)
_emitting_namespace: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "tori_py_emitting_logger_namespace",
    default=None,
)

type _ExceptionInfo = (
    bool
    | BaseException
    | tuple[type[BaseException], BaseException, TracebackType | None]
    | tuple[None, None, None]
    | None
)


@dataclass(frozen=True, slots=True)
class LogContext:
    """Immutable framework fields carried by the current execution context."""

    fields: Mapping[str, object]


def current_log_context() -> LogContext:
    return LogContext(dict(_correlation.get() or {}))


@contextmanager
def use_log_context(**fields: object) -> Iterator[LogContext]:
    """Temporarily add correlation fields and reset them on exit."""

    previous = dict(_correlation.get() or {})
    merged = {**previous, **fields}
    token = _correlation.set(merged)
    try:
        yield LogContext(dict(merged))
    finally:
        _correlation.reset(token)


@contextmanager
def clear_log_context() -> Iterator[None]:
    """Suppress ambient and bound fields for sanitized emergency records."""

    correlation_token = _correlation.set({})
    sanitized_token = _sanitized_logging.set(True)
    try:
        yield
    finally:
        _sanitized_logging.reset(sanitized_token)
        _correlation.reset(correlation_token)


@contextmanager
def use_application_logger(logger: Logger) -> Iterator[None]:
    """Route lazy Tori loggers through one application's Logger service."""

    token = _application_logger.set(logger)
    try:
        yield
    finally:
        _application_logger.reset(token)


class PythonLogger:
    """Logger implementation that emits reserved fields through ``extra``."""

    def __init__(
        self,
        logger: std_logging.Logger | None = None,
        fields: Mapping[str, object] | None = None,
        *,
        level: int | None = None,
        use_namespace: bool = False,
    ) -> None:
        self._logger = logger or std_logging.getLogger("tori_py")
        self._fields = dict(fields or {})
        self._level = level
        self._use_namespace = use_namespace

    def bind(self, **fields: object) -> PythonLogger:
        accepted = {
            key: value for key, value in fields.items() if key not in _RESERVED_FIELDS
        }
        return PythonLogger(
            self._logger,
            {**self._fields, **accepted},
            level=self._level,
            use_namespace=self._use_namespace,
        )

    def debug(
        self,
        message: str,
        *,
        stacklevel: int = 1,
        extra: Mapping[str, object] | None = None,
        exc_info: _ExceptionInfo = None,
        **fields: object,
    ) -> None:
        self._write(std_logging.DEBUG, message, fields, extra, exc_info, stacklevel)

    def info(
        self,
        message: str,
        *,
        stacklevel: int = 1,
        extra: Mapping[str, object] | None = None,
        exc_info: _ExceptionInfo = None,
        **fields: object,
    ) -> None:
        self._write(std_logging.INFO, message, fields, extra, exc_info, stacklevel)

    def warning(
        self,
        message: str,
        *,
        stacklevel: int = 1,
        extra: Mapping[str, object] | None = None,
        exc_info: _ExceptionInfo = None,
        **fields: object,
    ) -> None:
        self._write(std_logging.WARNING, message, fields, extra, exc_info, stacklevel)

    def error(
        self,
        message: str,
        *,
        stacklevel: int = 1,
        extra: Mapping[str, object] | None = None,
        exc_info: _ExceptionInfo = None,
        **fields: object,
    ) -> None:
        self._write(std_logging.ERROR, message, fields, extra, exc_info, stacklevel)

    def exception(
        self,
        message: str,
        *,
        stacklevel: int = 1,
        extra: Mapping[str, object] | None = None,
        exc_info: _ExceptionInfo = None,
        **fields: object,
    ) -> None:
        self._write(
            std_logging.ERROR,
            message,
            fields,
            extra,
            True if exc_info is None else exc_info,
            stacklevel,
        )

    def _write(
        self,
        level: int,
        message: str,
        fields: Mapping[str, object],
        extra: Mapping[str, object] | None = None,
        exc_info: _ExceptionInfo = None,
        stacklevel: int = 1,
    ) -> None:
        context = dict(_correlation.get() or {})
        accepted = {
            key: value for key, value in fields.items() if key not in _RESERVED_FIELDS
        }
        accepted_extra = {
            key: value
            for key, value in (extra or {}).items()
            if key not in _RESERVED_FIELDS
        }
        if _sanitized_logging.get():
            merged = {**accepted_extra, **accepted}
        else:
            merged = {**context, **self._fields, **accepted_extra, **accepted}
        logger = self._logger
        namespace = fields.get("logger")
        if namespace is None:
            namespace = _emitting_namespace.get()
        if self._use_namespace and isinstance(namespace, str):
            logger = std_logging.getLogger(namespace)
        if _sanitized_logging.get():
            merged.pop("logger", None)
        record_fields = merged if _sanitized_logging.get() else {"tori_py": merged}
        if self._level is not None and level < self._level:
            return
        if isinstance(exc_info, BaseException):
            exc_info = (
                type(exc_info),
                exc_info,
                exc_info.__traceback__,
            )
        logger.log(
            level,
            message,
            extra=record_fields,
            exc_info=exc_info,
            stacklevel=stacklevel + 2,
        )


@dataclass(frozen=True, slots=True)
class _LazyLogger:
    """Resolve the active application logger only when a message is emitted."""

    namespace: str
    fields: Mapping[str, object] | None = None

    def bind(self, **fields: object) -> _LazyLogger:
        accepted = {
            key: value for key, value in fields.items() if key not in _RESERVED_FIELDS
        }
        return _LazyLogger(self.namespace, {**(self.fields or {}), **accepted})

    def debug(
        self,
        message: str,
        *,
        stacklevel: int = 1,
        extra: Mapping[str, object] | None = None,
        exc_info: _ExceptionInfo = None,
        **fields: object,
    ) -> None:
        self._write(
            "debug", std_logging.DEBUG, message, fields, extra, exc_info, stacklevel
        )

    def info(
        self,
        message: str,
        *,
        stacklevel: int = 1,
        extra: Mapping[str, object] | None = None,
        exc_info: _ExceptionInfo = None,
        **fields: object,
    ) -> None:
        self._write(
            "info", std_logging.INFO, message, fields, extra, exc_info, stacklevel
        )

    def warning(
        self,
        message: str,
        *,
        stacklevel: int = 1,
        extra: Mapping[str, object] | None = None,
        exc_info: _ExceptionInfo = None,
        **fields: object,
    ) -> None:
        self._write(
            "warning", std_logging.WARNING, message, fields, extra, exc_info, stacklevel
        )

    def error(
        self,
        message: str,
        *,
        stacklevel: int = 1,
        extra: Mapping[str, object] | None = None,
        exc_info: _ExceptionInfo = None,
        **fields: object,
    ) -> None:
        self._write(
            "error", std_logging.ERROR, message, fields, extra, exc_info, stacklevel
        )

    def exception(
        self,
        message: str,
        *,
        stacklevel: int = 1,
        extra: Mapping[str, object] | None = None,
        exc_info: _ExceptionInfo = None,
        **fields: object,
    ) -> None:
        self._write(
            "exception",
            std_logging.ERROR,
            message,
            fields,
            extra,
            True if exc_info is None else exc_info,
            stacklevel,
        )

    def _write(
        self,
        method_name: str,
        level: int,
        message: str,
        fields: Mapping[str, object],
        extra: Mapping[str, object] | None = None,
        exc_info: _ExceptionInfo = None,
        stacklevel: int = 1,
    ) -> None:
        accepted = {
            key: value for key, value in fields.items() if key not in _RESERVED_FIELDS
        }
        accepted_extra = {
            key: value
            for key, value in (extra or {}).items()
            if key not in _RESERVED_FIELDS
        }
        accepted_bound = {
            key: value
            for key, value in (self.fields or {}).items()
            if key not in _RESERVED_FIELDS
        }
        if _sanitized_logging.get():
            accepted_bound = {}
        accepted = {**accepted_extra, **accepted_bound, **accepted}
        logger = _application_logger.get()
        if logger is None:
            std_logger = std_logging.getLogger(self.namespace)
            record_fields = (
                accepted if _sanitized_logging.get() else {"tori_py": accepted}
            )
            log = getattr(std_logger, method_name)
            if exc_info is None:
                log(message, extra=record_fields, stacklevel=stacklevel + 2)
            else:
                log(
                    message,
                    extra=record_fields,
                    exc_info=exc_info,
                    stacklevel=stacklevel + 2,
                )
            return
        write = getattr(logger, method_name)
        namespace_token = _emitting_namespace.set(self.namespace)
        try:
            if not _sanitized_logging.get():
                accepted["logger"] = self.namespace
            if exc_info is None:
                write(message, stacklevel=stacklevel + 2, **accepted)
            else:
                write(
                    message,
                    exc_info=exc_info,
                    stacklevel=stacklevel + 2,
                    **accepted,
                )
        finally:
            _emitting_namespace.reset(namespace_token)


def get_logger(name: str) -> _LazyLogger:
    """Return a namespace-only logger that follows the active Tori app."""

    return _LazyLogger(name)


class LoggingModule:
    """Opt-in global module exposing the default :class:`Logger`."""

    @classmethod
    def for_root(
        cls,
        *,
        application: str = "tori_py",
        logger_name: str = "tori_py",
        level: int = std_logging.INFO,
        global_: bool = True,
    ) -> DeferredModule:
        def materialize() -> ModuleSpec:
            logger = std_logging.getLogger(logger_name)
            return ModuleSpec(
                providers=[
                    FactoryProvider(
                        Logger,
                        lambda: PythonLogger(
                            logger,
                            {"application": application},
                            level=level,
                        ),
                    )
                ],
                exports=[Logger],
                global_=global_,
            )

        return DeferredModule(cls, "default", materialize)


__all__ = [
    "LogContext",
    "LoggingModule",
    "PythonLogger",
    "clear_log_context",
    "current_log_context",
    "get_logger",
    "use_application_logger",
    "use_log_context",
]
