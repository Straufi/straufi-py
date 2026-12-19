"""Order representation and validation."""

from dataclasses import dataclass, fields
from datetime import datetime
from typing import TYPE_CHECKING, Any, NoReturn, SupportsFloat

from straufi.enums import OrderSide, OrderStatus, OrderTimeInForce, OrderType, _LooseEnum
from straufi.instrument import Instrument
from straufi.lib import checks
from straufi.lib.errors import ValidationError

_LIMIT_TYPES = {
    OrderType.LIMIT,
    OrderType.ICEBERG,
    OrderType.STOP_LOSS_LIMIT,
    OrderType.TAKE_PROFIT_LIMIT,
    OrderType.LIMIT_MAKER,
}
_TRIGGERED_TYPES = {
    OrderType.STOP_LOSS,
    OrderType.TAKE_PROFIT,
    OrderType.STOP_LOSS_LIMIT,
    OrderType.TAKE_PROFIT_LIMIT,
}
_TIME_IN_FORCE_TYPES = _LIMIT_TYPES
_NUMERIC_FIELDS = (
    "volume",
    "quote_volume",
    "display_volume",
    "limit_price",
    "trigger_price",
    "trailing_delta",
    "volume_traded",
    "quote_volume_traded",
)
_DATETIME_FIELDS = ("submitted_at", "new_at", "triggered_at", "last_partially_filled_at")


@dataclass(kw_only=True, repr=False)
class Order:
    """An order to buy or sell an instrument.

    Pass a new `Order` to `self.place_order(...)`:

    >>> Order(
    ...     instrument=Instrument("BTC", "USDT", "binance"),
    ...     type=OrderType.LIMIT,
    ...     side=OrderSide.BUY,
    ...     volume=100,
    ...     limit_price=0.25,
    ... )

    `volume` is in the base asset (e.g. 100 PEPE). Market orders can use `quote_volume` instead
    (e.g. spend 50 USDT).
    """

    instrument: Instrument

    type: OrderType
    side: OrderSide
    volume: float | None = None
    quote_volume: float | None = None
    display_volume: float | None = None
    time_in_force: OrderTimeInForce | None = None
    limit_price: float | None = None
    trigger_price: float | None = None
    trailing_delta: float | None = None

    # Populated by Straufi for existing broker orders. Leave empty on new orders.
    id: str | None = None
    order_id: str | None = None
    status: OrderStatus | None = None
    in_order_book: bool | None = None
    volume_traded: float | None = None
    quote_volume_traded: float | None = None
    submitted_at: datetime | None = None
    new_at: datetime | None = None
    triggered_at: datetime | None = None
    last_partially_filled_at: datetime | None = None

    if TYPE_CHECKING:
        # Also accepts string enums ("buy"), ISO 8601 date strings, and numeric types.
        def __init__(
            self,
            *,
            instrument: Instrument,
            type: OrderType | str,
            side: OrderSide | str,
            volume: SupportsFloat | None = None,
            quote_volume: SupportsFloat | None = None,
            display_volume: SupportsFloat | None = None,
            time_in_force: OrderTimeInForce | str | None = None,
            limit_price: SupportsFloat | None = None,
            trigger_price: SupportsFloat | None = None,
            trailing_delta: SupportsFloat | None = None,
            id: str | None = None,
            order_id: str | None = None,
            status: OrderStatus | str | None = None,
            in_order_book: bool | None = None,
            volume_traded: SupportsFloat | None = None,
            quote_volume_traded: SupportsFloat | None = None,
            submitted_at: datetime | str | None = None,
            new_at: datetime | str | None = None,
            triggered_at: datetime | str | None = None,
            last_partially_filled_at: datetime | str | None = None,
        ) -> None: ...

    def __post_init__(self) -> None:
        if not isinstance(self.instrument, Instrument):
            raise ValidationError(
                f"Order instrument must be an Instrument, got {self.instrument!r}. "
                "Use an instrument from your Config or self.instruments()."
            )

        self.type = OrderType.parse(self.type, "Order type")
        self.side = OrderSide.parse(self.side, "Order side")

        if self.time_in_force is not None:
            self.time_in_force = OrderTimeInForce.parse(self.time_in_force, "Order time_in_force")

        if self.status is not None:
            self.status = OrderStatus.parse(self.status, "Order status")

        for name in _NUMERIC_FIELDS:
            setattr(self, name, checks.optional_number(getattr(self, name), f"Order {name}"))

        for name in _DATETIME_FIELDS:
            setattr(self, name, checks.optional_datetime(getattr(self, name), f"Order {name}"))

        if self.is_new:
            if self.time_in_force is None and self.type in _TIME_IN_FORCE_TYPES:
                self.time_in_force = OrderTimeInForce.GTC
            self.validate()

    @property
    def is_new(self) -> bool:
        """True for a new order not yet sent to the broker."""
        return self.status is None

    @property
    def base(self) -> str:
        return self.instrument.base

    @property
    def quote(self) -> str:
        return self.instrument.quote

    @property
    def broker(self) -> str:
        return self.instrument.broker

    def _fail(self, message: str) -> NoReturn:
        raise ValidationError(f"Invalid {self.type.name} order ({message})")

    def _forbid(self, *field_names: str, reason: str) -> None:
        for name in field_names:
            if getattr(self, name) is not None:
                self._fail(f"{name} cannot be set; {reason}")

    def validate(self) -> None:
        """Validate this order before submission. Raises `ValidationError` if invalid."""
        self._validate_size()
        self._validate_limit_price()
        self._validate_trigger()
        self._validate_iceberg()
        self._validate_time_in_force()

    def _validate_size(self) -> None:
        if self.volume is not None and self.volume <= 0:
            self._fail(f"volume must be greater than 0, got {self.volume}")

        if self.quote_volume is not None and self.quote_volume <= 0:
            self._fail(f"quote_volume must be greater than 0, got {self.quote_volume}")

        if self.type is OrderType.MARKET:
            if (self.volume is None) == (self.quote_volume is None):
                self._fail("set either volume or quote_volume, not both")
            return

        if self.volume is None:
            self._fail("volume is required")

        self._forbid("quote_volume", reason="only MARKET orders support quote_volume")

    def _validate_limit_price(self) -> None:
        if self.type not in _LIMIT_TYPES:
            self._forbid("limit_price", reason="only limit order types accept limit_price")
            return

        if self.limit_price is None:
            self._fail("limit_price is required")

        if self.limit_price <= 0:
            self._fail(f"limit_price must be greater than 0, got {self.limit_price}")

    def _validate_trigger(self) -> None:
        if self.type not in _TRIGGERED_TYPES:
            self._forbid(
                "trigger_price",
                "trailing_delta",
                reason="only STOP_LOSS and TAKE_PROFIT orders use triggers",
            )
            return

        if self.trigger_price is None and self.trailing_delta is None:
            self._fail("set trigger_price, trailing_delta, or both")

        if self.trigger_price is not None and self.trigger_price <= 0:
            self._fail(f"trigger_price must be greater than 0, got {self.trigger_price}")

        if self.trailing_delta is not None and self.trailing_delta <= 0:
            self._fail(f"trailing_delta must be greater than 0, got {self.trailing_delta}")

    def _validate_iceberg(self) -> None:
        if self.type is not OrderType.ICEBERG:
            self._forbid("display_volume", reason="only ICEBERG orders support display_volume")
            return

        if self.display_volume is None:
            self._fail("display_volume is required")

        if self.volume is not None and not 0 < self.display_volume < self.volume:
            self._fail(f"display_volume must be between 0 and volume ({self.volume}), got {self.display_volume}")

    def _validate_time_in_force(self) -> None:
        if self.type not in _TIME_IN_FORCE_TYPES:
            self._forbid("time_in_force", reason=f"{self.type.name} orders do not rest in the order book")
            return

        if self.type is OrderType.LIMIT_MAKER and self.time_in_force is not OrderTimeInForce.GTC:
            self._fail("LIMIT_MAKER orders require time_in_force=GTC")

    def to_dict(self) -> dict[str, Any]:
        """Serialize non-null fields to a JSON-compatible dict with flattened instrument keys."""
        result: dict[str, Any] = {}

        for f in fields(self):
            value = getattr(self, f.name)
            if value is None:
                continue

            if isinstance(value, Instrument):
                result.update(value.to_dict())
                continue

            if isinstance(value, datetime):
                value = value.isoformat()
            elif isinstance(value, _LooseEnum):
                value = value.value

            result[f.name] = value

        return result

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Order":
        """Build an `Order` from a dict, ignoring unknown keys."""
        if not isinstance(data, dict):
            raise ValidationError(f"Order data must be a dict, got {data!r}")

        known = {f.name for f in fields(cls)}
        values = {k: v for k, v in data.items() if k in known}

        # Accept either flattened instrument keys or a nested instrument dict.
        instrument = values.get("instrument", data)
        if isinstance(instrument, dict):
            values["instrument"] = Instrument.from_dict(instrument)

        return cls(**values)

    def __repr__(self) -> str:
        # Omit unset fields for readability.
        parts = []

        for f in fields(self):
            value = getattr(self, f.name)
            if value is None:
                continue

            if isinstance(value, _LooseEnum):
                parts.append(f"{f.name}={value.name}")
            elif isinstance(value, datetime):
                parts.append(f"{f.name}={value.isoformat()}")
            elif isinstance(value, Instrument):
                parts.append(f"{f.name}={value}")
            else:
                parts.append(f"{f.name}={value!r}")

        return f"Order({', '.join(parts)})"
