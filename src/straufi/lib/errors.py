"""Exceptions raised by straufi."""


class StraufiError(Exception):
    """Base exception for straufi errors."""


class ValidationError(StraufiError, ValueError):
    """Raised when a Config, Order, Instrument, or Indicator is invalid."""


class NotRunningError(StraufiError, RuntimeError):
    """Raised when calling a runtime-only Strategy method outside `run()`."""
