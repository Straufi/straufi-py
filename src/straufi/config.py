"""Strategy configuration for instruments, indicators, and historical data."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import timedelta
from typing import TYPE_CHECKING, Any

from straufi.frequency import Every, Frequency
from straufi.indicators import Indicator
from straufi.instrument import Instrument
from straufi.lib import checks, durations
from straufi.lib.errors import ValidationError

RESERVED_COLUMNS = ("timestamp", "instrument", "open", "high", "low", "close", "volume")

MANIFEST_VERSION = 1
"""Schema version for `Config.to_dict()`. Bump on breaking changes."""


@dataclass(kw_only=True)
class Config:
    """Declares the instruments, indicators, and historical data a strategy needs.

    >>> Config(
    ...     instruments={"pepe": Instrument("PEPE", "USDT", "binance")},
    ...     indicators={"rsi14": RSI(period=14)},
    ...     lookback=500,
    ...     interval="15min",
    ...     frequency=Every("1h"),
    ... )
    """

    instruments: Mapping[str, Instrument]
    """Instruments to trade or fetch data for, keyed by a short alias."""

    indicators: Mapping[str, Indicator] = field(default_factory=dict)
    """Indicators to compute on each instrument, keyed by column alias."""

    lookback: int
    """Number of historical candles provided per instrument."""

    interval: timedelta
    """Candle size (e.g. `"15min"`, `"1h"`, or `timedelta(hours=4)`)."""

    frequency: Frequency
    """Run schedule (e.g. `Every("15min")` or `"15min"`). Must be a multiple of `interval`."""

    if TYPE_CHECKING:

        def __init__(
            self,
            *,
            instruments: Mapping[str, Instrument],
            lookback: int,
            interval: str | timedelta,
            frequency: Frequency | str,
            indicators: Mapping[str, Indicator] | None = None,
        ) -> None: ...

    def __post_init__(self) -> None:
        self.lookback = checks.positive_int(self.lookback, "Config lookback")
        self.interval = timedelta(minutes=durations.to_minutes(self.interval, "interval"))
        self.frequency = Frequency.parse(self.frequency)

        if isinstance(self.frequency, Every) and timedelta(minutes=self.frequency.minutes) % self.interval:
            candle_size = durations.format_minutes(self.interval // timedelta(minutes=1))
            raise ValidationError(
                f"frequency must be a multiple of interval ({self.frequency!r} cannot run on {candle_size} candles)"
            )

        self.instruments = self._validate_instruments(self.instruments)
        self.indicators = self._validate_indicators({} if self.indicators is None else self.indicators)

    @staticmethod
    def _validate_instruments(value: object) -> dict[str, Instrument]:
        if not isinstance(value, Mapping):
            raise ValidationError('instruments must be a dict like {"pepe": Instrument("PEPE", "USDT", "binance")}')

        result: dict[str, Instrument] = {}
        seen: dict[Instrument, str] = {}

        for alias, instrument in value.items():
            alias = checks.text(alias, "Instrument name")

            if not isinstance(instrument, Instrument):
                raise ValidationError(f"instruments[{alias!r}] must be an Instrument(...), got {instrument!r}")

            if instrument in seen:
                raise ValidationError(f"{instrument} is listed twice under {seen[instrument]!r} and {alias!r}")

            seen[instrument] = alias
            result[alias] = instrument

        if not result:
            raise ValidationError("instruments cannot be empty")

        return result

    @staticmethod
    def _validate_indicators(value: object) -> dict[str, Indicator]:
        if not isinstance(value, Mapping):
            raise ValidationError('indicators must be a dict like {"rsi14": RSI(period=14)}')

        result: dict[str, Indicator] = {}
        column_owners: dict[str, str] = {}

        for key, indicator in value.items():
            key = checks.text(key, "Indicator name")

            if isinstance(indicator, type) and issubclass(indicator, Indicator):
                raise ValidationError(
                    f"indicators[{key!r}] must be an instance, not a class. Did you forget the parentheses?"
                    f" (e.g. {indicator.__name__}(period=14))"
                )

            if not isinstance(indicator, Indicator):
                raise ValidationError(
                    f"indicators[{key!r}] must be an indicator like RSI(period=14), got {indicator!r}"
                )

            for column in indicator.columns(key).values():
                if column in RESERVED_COLUMNS:
                    raise ValidationError(f"Indicator column name {column!r} is reserved; choose another name")

                if column in column_owners:
                    raise ValidationError(
                        f"Indicators {column_owners[column]!r} and {key!r} both produce column {column!r};"
                        " rename one of them"
                    )

                column_owners[column] = key

            result[key] = indicator

        return result

    def _unknown_instrument_error(self, alias: str) -> ValidationError:
        known = ", ".join(repr(name) for name in self.instruments)
        return ValidationError(f"Unknown instrument {alias!r}. Configured instruments: {known}")

    def resolve_instrument_alias(self, instrument: "str | Instrument") -> str:
        """Return the alias for an instrument or verify an existing alias."""
        if isinstance(instrument, Instrument):
            for alias, candidate in self.instruments.items():
                if candidate == instrument:
                    return alias

            raise ValidationError(f"{instrument} is not in your instruments")

        if instrument in self.instruments:
            return instrument

        raise self._unknown_instrument_error(instrument)

    def resolve_instrument(self, instrument_alias: "str | Instrument") -> Instrument:
        """Return the `Instrument` for an alias or verify an existing `Instrument`."""
        if isinstance(instrument_alias, Instrument):
            if instrument_alias in self.instruments.values():
                return instrument_alias

            raise ValidationError(f"{instrument_alias} is not in your instruments")

        if instrument_alias in self.instruments:
            return self.instruments[instrument_alias]

        raise self._unknown_instrument_error(instrument_alias)

    def indicator_columns(self) -> dict[str, dict[str, str]]:
        """Map each indicator alias to its output column names."""
        return {key: indicator.columns(key) for key, indicator in self.indicators.items()}

    def to_dict(self) -> dict[str, Any]:
        """Serialize this config into the manifest sent to Straufi."""
        return {
            "version": MANIFEST_VERSION,
            "lookback": self.lookback,
            "interval": {"minutes": self.interval // timedelta(minutes=1)},
            "frequency": self.frequency.to_dict(),
            "instruments": {name: i.to_dict() for name, i in self.instruments.items()},
            "indicators": {key: indicator.to_dict(key) for key, indicator in self.indicators.items()},
        }
