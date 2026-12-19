"""Strategy execution schedules."""

from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from straufi.lib import checks, durations
from straufi.lib.errors import ValidationError


@dataclass(frozen=True)
class Frequency:
    """Base class for execution frequencies. Use a subclass such as `Every("15min")`."""

    @staticmethod
    def parse(value: object) -> "Frequency":
        """Parse a `Frequency` or shorthand string like `"15min"`."""
        if isinstance(value, Frequency):
            return value
        if isinstance(value, str):
            return Every(value)
        if isinstance(value, type) and issubclass(value, Frequency):
            raise ValidationError(
                f"frequency must be an instance, not a class. Did you forget the parentheses?"
                f' (e.g. {value.__name__}("15min"))'
            )
        raise ValidationError(f'frequency must be a Frequency like Every("15min") or Every(hours=1), got {value!r}')

    def to_dict(self) -> dict[str, Any]:
        raise NotImplementedError


@dataclass(frozen=True, init=False, repr=False)
class Every(Frequency):
    """Recurring schedule such as `Every("15min")` or `Every(hours=1)`.

    Accepts a duration string (`"15min"`, `"1h"`), a `timedelta`, or `hours`/`minutes` keyword arguments.

    >>> Every("15min") == Every(minutes=15)
    True
    >>> Every("2h").minutes
    120
    """

    minutes: int
    """Interval in minutes."""

    def __init__(self, interval: str | timedelta | None = None, /, *, hours: int = 0, minutes: int = 0) -> None:
        if interval is not None:
            if hours or minutes:
                raise ValidationError("Every() accepts either an interval or hours/minutes, not both")
            total = durations.to_minutes(interval, "Every")
        else:
            total = durations.from_parts(
                checks.non_negative_int(hours, "Every hours"),
                checks.non_negative_int(minutes, "Every minutes"),
                "Every",
            )

        object.__setattr__(self, "minutes", total)

    def __repr__(self) -> str:
        return f"Every({durations.format_minutes(self.minutes)!r})"

    def to_dict(self) -> dict[str, Any]:
        return {"type": "every", "minutes": self.minutes}
