"""Typed errors for scheduled task declarations and execution."""

from tori_py import ToriPyError


class CronError(ToriPyError):
    """Base error for the cron integration."""


class CronConfigurationError(CronError):
    """Invalid scheduler configuration or stream composition."""

    code = "cron.configuration_error"


class CronCompilationError(CronError):
    """Invalid or conflicting decorated task declarations."""

    code = "cron.compilation_error"


class CronExecutionError(CronError):
    """A run request or lifecycle event cannot be safely completed."""

    code = "cron.execution_error"


__all__ = [
    "CronCompilationError",
    "CronConfigurationError",
    "CronError",
    "CronExecutionError",
]
