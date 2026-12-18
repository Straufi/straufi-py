"""Technical indicators you can declare in `Config(indicators=...)`.

Indicators are computed by Straufi and show up as columns in `self.get_df(...)`:
- for indicators with a single value, the column is its key:
  `"rsi14": RSI(period=14)` -> `df["rsi14"]`
- For indicators with several values, the columns are named `<key>_<value>`:
  `"bb": BollingerBands(period=20)` -> `df["bb_upper"]`, `df["bb_middle"]`, `df["bb_lower"]`,
  and `"adx": ADX()` -> `df["adx_adx"]`, `df["adx_plus_di"]`, `df["adx_minus_di"]`

For formulas, usage tips, and warmup details, see the Indicators section of the Guide:
[Moving Averages](/docs/indicators/moving-averages), [Momentum & Volume](/docs/indicators/momentum),
[Trend](/docs/indicators/trend), and [Volatility & Channels](/docs/indicators/volatility).
"""

from dataclasses import dataclass, fields
from enum import Enum
from typing import Any, ClassVar

from .enums import PriceType
from .lib import checks
from .lib.errors import ValidationError

MAX_PERIOD = 500
"""The longest period Straufi computes an indicator over, in candles. Checked here so that it fails before a build."""


@dataclass(frozen=True)
class Indicator:
    """Base class of every indicator. Use one of its subclasses, like `RSI(period=14)`."""

    name: ClassVar[str]
    """The indicator's name in Straufi."""

    outputs: ClassVar[tuple[str, ...]]
    """Names of the values this indicator produces."""

    def __post_init__(self) -> None:
        name = type(self).__name__
        for f in fields(self):
            value = getattr(self, f.name)
            if f.name == "price_type":
                object.__setattr__(self, f.name, PriceType.parse(value, f"{name} price_type"))
            elif f.type is int:
                value = checks.positive_int(value, f"{name} {f.name}")
                if value > MAX_PERIOD:
                    raise ValidationError(
                        f"{name} {f.name} must be at most {MAX_PERIOD} candles (Straufi's limit), got {value}"
                    )
                object.__setattr__(self, f.name, value)
            elif f.type is float:
                object.__setattr__(self, f.name, checks.number(value, f"{name} {f.name}", positive=True))

    def parameters(self) -> dict[str, Any]:
        return {
            _camel_case(f.name): (
                getattr(self, f.name).value if isinstance(getattr(self, f.name), Enum) else getattr(self, f.name)
            )
            for f in fields(self)
        }

    def columns(self, key: str) -> dict[str, str]:
        """Maps each output of this indicator to its column name in the data, for the given key."""
        if len(self.outputs) == 1:
            return {self.outputs[0]: key}
        return {output: f"{key}_{_snake_case(output)}" for output in self.outputs}

    def to_dict(self, key: str) -> dict[str, Any]:
        return {"indicatorName": self.name, "parameters": self.parameters(), "columns": self.columns(key)}


def _camel_case(name: str) -> str:
    first, *rest = name.split("_")
    return first + "".join(word.capitalize() for word in rest)


def _snake_case(name: str) -> str:
    return "".join(f"_{char.lower()}" if char.isupper() else char for char in name)


@dataclass(frozen=True)
class SMA(Indicator):
    """Simple moving average of the last `period` candles.

    See the [SMA guide](/docs/indicators/moving-averages#sma) for formula and usage.
    """

    name: ClassVar[str] = "sma"
    outputs: ClassVar[tuple[str, ...]] = ("sma",)

    period: int
    price_type: PriceType | str = PriceType.CLOSE


@dataclass(frozen=True)
class EMA(Indicator):
    """Exponential moving average giving exponentially more weight to recent candles.

    See the [EMA guide](/docs/indicators/moving-averages#ema) for formula, usage, and warmup.
    """

    name: ClassVar[str] = "ema"
    outputs: ClassVar[tuple[str, ...]] = ("ema",)

    period: int
    price_type: PriceType | str = PriceType.CLOSE


@dataclass(frozen=True)
class RSI(Indicator):
    """Relative strength index on a 0 to 100 scale comparing recent gains to losses.

    See the [RSI guide](/docs/indicators/momentum#rsi) for formula, usage, and warmup.
    """

    name: ClassVar[str] = "rsi"
    outputs: ClassVar[tuple[str, ...]] = ("rsi",)

    period: int = 14
    price_type: PriceType | str = PriceType.CLOSE


@dataclass(frozen=True)
class ATR(Indicator):
    """Average true range measuring average per-candle price movement (volatility).

    See the [ATR guide](/docs/indicators/volatility#atr) for formula, usage, and warmup.
    """

    name: ClassVar[str] = "atr"
    outputs: ClassVar[tuple[str, ...]] = ("atr",)

    period: int = 14


@dataclass(frozen=True)
class BollingerBands(Indicator):
    """Moving average (`middle`) with `upper` and `lower` bands two standard deviations away.

    See the [Bollinger Bands guide](/docs/indicators/volatility#bollinger-bands) for formula and usage.
    """

    name: ClassVar[str] = "bollinger-bands"
    outputs: ClassVar[tuple[str, ...]] = ("upper", "middle", "lower")

    period: int = 20
    price_type: PriceType | str = PriceType.CLOSE


@dataclass(frozen=True)
class MACD(Indicator):
    """Difference between a fast and a slow EMA (`macd`), paired with its smoothed `signal` line.

    See the [MACD guide](/docs/indicators/momentum#macd) for formula, usage, and warmup.
    """

    name: ClassVar[str] = "macd"
    outputs: ClassVar[tuple[str, ...]] = ("macd", "signal")

    short_period: int = 12
    long_period: int = 26
    signal_period: int = 9
    price_type: PriceType | str = PriceType.CLOSE

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.short_period >= self.long_period:
            raise ValidationError(
                f"MACD short_period ({self.short_period}) must be smaller than long_period ({self.long_period})"
            )


@dataclass(frozen=True)
class WMA(Indicator):
    """Weighted moving average over the last `period` candles with linearly increasing weights.

    See the [WMA guide](/docs/indicators/moving-averages#wma) for formula and usage.
    """

    name: ClassVar[str] = "wma"
    outputs: ClassVar[tuple[str, ...]] = ("wma",)

    period: int
    price_type: PriceType | str = PriceType.CLOSE


@dataclass(frozen=True)
class HMA(Indicator):
    """Hull moving average combining weighted moving averages for low lag and smooth turns.

    See the [HMA guide](/docs/indicators/moving-averages#hma) for formula, usage, and warmup.
    """

    name: ClassVar[str] = "hma"
    outputs: ClassVar[tuple[str, ...]] = ("hma",)

    period: int
    price_type: PriceType | str = PriceType.CLOSE


@dataclass(frozen=True)
class DEMA(Indicator):
    """Double exponential moving average reducing EMA lag.

    See the [DEMA guide](/docs/indicators/moving-averages#dema) for formula, usage, and warmup.
    """

    name: ClassVar[str] = "dema"
    outputs: ClassVar[tuple[str, ...]] = ("dema",)

    period: int
    price_type: PriceType | str = PriceType.CLOSE


@dataclass(frozen=True)
class TEMA(Indicator):
    """Triple exponential moving average reducing lag even further than DEMA.

    See the [TEMA guide](/docs/indicators/moving-averages#tema) for formula, usage, and warmup.
    """

    name: ClassVar[str] = "tema"
    outputs: ClassVar[tuple[str, ...]] = ("tema",)

    period: int
    price_type: PriceType | str = PriceType.CLOSE


@dataclass(frozen=True)
class Stochastic(Indicator):
    """Stochastic oscillator (0 to 100) placing the close inside the recent high-low range (`k`) and its signal (`d`).

    See the [Stochastic guide](/docs/indicators/momentum#stochastic) for formula, usage, and warmup.
    """

    name: ClassVar[str] = "stochastic"
    outputs: ClassVar[tuple[str, ...]] = ("k", "d")

    k_period: int = 14
    k_smoothing: int = 1
    d_period: int = 3


@dataclass(frozen=True)
class StochasticRSI(Indicator):
    """Stochastic oscillator applied to RSI values (0 to 100), reacting faster than plain RSI.

    See the [Stochastic RSI guide](/docs/indicators/momentum#stochastic-rsi) for formula, usage, and warmup.
    """

    name: ClassVar[str] = "stochastic-rsi"
    outputs: ClassVar[tuple[str, ...]] = ("k", "d")

    rsi_period: int = 14
    stochastic_period: int = 14
    k_smoothing: int = 3
    d_period: int = 3
    price_type: PriceType | str = PriceType.CLOSE


@dataclass(frozen=True)
class CCI(Indicator):
    """Commodity channel index measuring how far the typical price sits from its recent average.

    See the [CCI guide](/docs/indicators/momentum#cci) for formula and usage.
    """

    name: ClassVar[str] = "cci"
    outputs: ClassVar[tuple[str, ...]] = ("cci",)

    period: int = 20


@dataclass(frozen=True)
class WilliamsR(Indicator):
    """Williams %R (-100 to 0) placing the close within the high-low range of the last `period` candles.

    See the [Williams %R guide](/docs/indicators/momentum#williams-r) for formula and usage.
    """

    name: ClassVar[str] = "williams-r"
    outputs: ClassVar[tuple[str, ...]] = ("williamsR",)

    period: int = 14


@dataclass(frozen=True)
class ROC(Indicator):
    """Rate of change measuring the percentage price change over the last `period` candles.

    See the [ROC guide](/docs/indicators/momentum#roc) for formula and usage.
    """

    name: ClassVar[str] = "roc"
    outputs: ClassVar[tuple[str, ...]] = ("roc",)

    period: int = 9
    price_type: PriceType | str = PriceType.CLOSE


@dataclass(frozen=True)
class AwesomeOscillator(Indicator):
    """Difference between a fast and a slow SMA of each candle's median price.

    See the [Awesome Oscillator guide](/docs/indicators/momentum#awesome-oscillator) for formula and usage.
    """

    name: ClassVar[str] = "awesome-oscillator"
    outputs: ClassVar[tuple[str, ...]] = ("ao",)

    short_period: int = 5
    long_period: int = 34

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.short_period >= self.long_period:
            raise ValidationError(
                f"AwesomeOscillator short_period ({self.short_period}) must be smaller than long_period "
                f"({self.long_period})"
            )


@dataclass(frozen=True)
class MFI(Indicator):
    """Money flow index (0 to 100), a volume-weighted counterpart to RSI.

    See the [MFI guide](/docs/indicators/momentum#mfi) for formula, usage, and warmup.
    """

    name: ClassVar[str] = "mfi"
    outputs: ClassVar[tuple[str, ...]] = ("mfi",)

    period: int = 14


@dataclass(frozen=True)
class CMF(Indicator):
    """Chaikin money flow (-1 to 1) measuring volume-weighted buying vs. selling pressure.

    See the [CMF guide](/docs/indicators/momentum#cmf) for formula and usage.
    """

    name: ClassVar[str] = "cmf"
    outputs: ClassVar[tuple[str, ...]] = ("cmf",)

    period: int = 20


@dataclass(frozen=True)
class ADX(Indicator):
    """Average directional index (0 to 100) measuring trend strength alongside `plus_di` and `minus_di`.

    See the [ADX guide](/docs/indicators/trend#adx) for formula, usage, and warmup.
    """

    name: ClassVar[str] = "adx"
    outputs: ClassVar[tuple[str, ...]] = ("adx", "plusDi", "minusDi")

    period: int = 14
    smoothing_period: int = 14


@dataclass(frozen=True)
class Aroon(Indicator):
    """Aroon oscillator (0 to 100) tracking how recently the period's highest high (`up`) and lowest low (`down`) hit.

    See the [Aroon guide](/docs/indicators/trend#aroon) for formula and usage.
    """

    name: ClassVar[str] = "aroon"
    outputs: ClassVar[tuple[str, ...]] = ("up", "down")

    period: int = 14


@dataclass(frozen=True)
class ParabolicSAR(Indicator):
    """Accelerating trailing stop that sits below price in an uptrend and flips above it on reversals.

    See the [Parabolic SAR guide](/docs/indicators/trend#parabolic-sar) for formula, usage, and warmup.
    """

    name: ClassVar[str] = "parabolic-sar"
    outputs: ClassVar[tuple[str, ...]] = ("psar",)

    acceleration: float = 0.02
    max_acceleration: float = 0.2


@dataclass(frozen=True)
class SuperTrend(Indicator):
    """ATR-based trailing trend line (`supertrend`) and trend `direction` (`1` or `-1`) that flips on closes across it.

    See the [SuperTrend guide](/docs/indicators/trend#supertrend) for formula, usage, and warmup.
    """

    name: ClassVar[str] = "supertrend"
    outputs: ClassVar[tuple[str, ...]] = ("supertrend", "direction")

    period: int = 10
    multiplier: float = 3.0


@dataclass(frozen=True)
class Ichimoku(Indicator):
    """Ichimoku cloud outputting `conversion`, `base`, and the displaced `leading_span_a`/`leading_span_b` cloud.

    See the [Ichimoku guide](/docs/indicators/trend#ichimoku) for formula, usage, and warmup.
    """

    name: ClassVar[str] = "ichimoku"
    outputs: ClassVar[tuple[str, ...]] = ("conversion", "base", "leadingSpanA", "leadingSpanB")

    conversion_period: int = 9
    base_period: int = 26
    leading_span_b_period: int = 52
    displacement: int = 26


@dataclass(frozen=True)
class KeltnerChannels(Indicator):
    """EMA (`middle`) surrounded by `upper` and `lower` bands `multiplier` ATRs away.

    See the [Keltner Channels guide](/docs/indicators/volatility#keltner-channels) for formula, usage, and warmup.
    """

    name: ClassVar[str] = "keltner-channels"
    outputs: ClassVar[tuple[str, ...]] = ("upper", "middle", "lower")

    period: int = 20
    atr_period: int = 10
    multiplier: float = 2.0
    price_type: PriceType | str = PriceType.CLOSE


@dataclass(frozen=True)
class DonchianChannels(Indicator):
    """Highest high (`upper`), lowest low (`lower`), and midpoint (`middle`) over the last `period` candles.

    See the [Donchian Channels guide](/docs/indicators/volatility#donchian-channels) for formula and usage.
    """

    name: ClassVar[str] = "donchian-channels"
    outputs: ClassVar[tuple[str, ...]] = ("upper", "middle", "lower")

    period: int = 20
