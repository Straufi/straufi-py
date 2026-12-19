"""Order and indicator enums."""

from enum import StrEnum

from straufi.lib.errors import ValidationError


class _LooseEnum(StrEnum):
    """StrEnum that accepts case-insensitive names with spaces or hyphens (e.g. "buy", "Stop-Loss")."""

    @classmethod
    def _missing_(cls, value: object):
        if isinstance(value, str):
            key = value.strip().upper().replace("-", "_").replace(" ", "_")
            return cls.__members__.get(key)
        return None

    @classmethod
    def parse(cls, value: object, field: str):
        try:
            return cls(value)
        except ValueError:
            choices = ", ".join(f"{cls.__name__}.{name}" for name in cls.__members__)
            raise ValidationError(f"{field} must be one of {choices}, got {value!r}") from None


class OrderType(_LooseEnum):
    """Order execution type."""

    MARKET = "MARKET"
    LIMIT = "LIMIT"
    ICEBERG = "ICEBERG"
    STOP_LOSS = "STOP_LOSS"
    TAKE_PROFIT = "TAKE_PROFIT"
    STOP_LOSS_LIMIT = "STOP_LOSS_LIMIT"
    TAKE_PROFIT_LIMIT = "TAKE_PROFIT_LIMIT"
    LIMIT_MAKER = "LIMIT_MAKER"


class OrderSide(_LooseEnum):
    """Order side (buy or sell the base asset)."""

    BUY = "BUY"
    SELL = "SELL"


class OrderTimeInForce(_LooseEnum):
    """How long an order remains active."""

    GTC = "GTC"
    """Good 'til canceled. Stays in the order book until filled or canceled."""
    IOC = "IOC"
    """Immediate or cancel. Fills immediately or expires without entering the order book."""


class OrderStatus(_LooseEnum):
    """Order lifecycle status on the broker."""

    SUBMITTED = "SUBMITTED"
    NEW = "NEW"
    PARTIALLY_FILLED = "PARTIALLY_FILLED"
    FILLED = "FILLED"
    CANCELED = "CANCELED"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"


class PriceType(_LooseEnum):
    """Candle price field used to compute an indicator."""

    OPEN = "open"
    HIGH = "high"
    LOW = "low"
    CLOSE = "close"
