"""Tradeable instruments and account balances."""

from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

from straufi.lib import checks


@dataclass(frozen=True, order=True)
class Instrument:
    """A tradeable pair (`base`/`quote`) on a `broker`.

    >>> Instrument("PEPE", "USDT", "binance")
    """

    base: str
    quote: str
    broker: str

    def __post_init__(self) -> None:
        # Normalize symbols to uppercase and broker names to lowercase.
        object.__setattr__(self, "base", checks.text(self.base, "Instrument base").upper())
        object.__setattr__(self, "quote", checks.text(self.quote, "Instrument quote").upper())
        object.__setattr__(self, "broker", checks.text(self.broker, "Instrument broker").lower())

    def __str__(self) -> str:
        return f"{self.base}/{self.quote} on {self.broker}"

    def __iter__(self) -> Iterator[str]:
        yield self.base
        yield self.quote
        yield self.broker

    def matches(self, broker: str | None, base: str | None, quote: str | None) -> bool:
        return (
            (broker or "").lower() == self.broker
            and (base or "").upper() == self.base
            and (quote or "").upper() == self.quote
        )

    def to_dict(self) -> dict[str, str]:
        return {"base": self.base, "quote": self.quote, "broker": self.broker}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Instrument":
        values: dict[str, Any] = {key: data.get(key) for key in ("base", "quote", "broker")}
        return cls(**values)


@dataclass(frozen=True)
class Budget:
    """Available balance of an asset on a broker."""

    broker: str
    symbol: str
    amount: float

    def __post_init__(self) -> None:
        object.__setattr__(self, "broker", checks.text(self.broker, "Budget broker").lower())
        object.__setattr__(self, "symbol", checks.text(self.symbol, "Budget symbol").upper())
        object.__setattr__(self, "amount", checks.number(self.amount, "Budget amount"))

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Budget":
        values: dict[str, Any] = {key: data.get(key) for key in ("broker", "symbol", "amount")}
        return cls(**values)


@dataclass(frozen=True)
class Balance:
    """Asset balance on a broker split into `free`, `locked` (in open orders), and `total`."""

    free: float
    locked: float
    total: float = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "total", self.free + self.locked)
