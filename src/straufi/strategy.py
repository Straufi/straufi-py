"""The `Strategy` base class that every strategy extends."""

import dataclasses
from collections import defaultdict
from collections.abc import Iterable, Iterator
from datetime import datetime
from typing import TYPE_CHECKING

from .config import Config
from .enums import OrderSide, OrderType
from .instrument import Balance, Instrument
from .lib.errors import NotRunningError, ValidationError
from .order import Order

if TYPE_CHECKING:
    import pandas as pd

    from .lib.runtime import RunContext

type Orders = Order | Iterable[Orders]

_MARKET_TYPES = {OrderType.MARKET, OrderType.STOP_LOSS, OrderType.TAKE_PROFIT}


def _locked(order: Order) -> tuple[str, float]:
    """The asset an open order locks, and how much of it is still locked: what's left to buy or sell.

    The same rule as Straufi's when it computes what you can spend.
    """
    if order.side is OrderSide.SELL:
        return order.base, (order.volume or 0) - (order.volume_traded or 0)

    # Market orders lock the quote volume, limit orders their limit price x volume.
    is_market = order.type in _MARKET_TYPES
    spent = (order.quote_volume or 0) if is_market else (order.limit_price or 0) * (order.volume or 0)
    return order.quote, spent - (order.quote_volume_traded or 0)


def _flatten(items: Iterable[object], method: str) -> Iterable[Order]:
    for item in items:
        if isinstance(item, Order):
            yield item
        elif isinstance(item, Iterable) and not isinstance(item, str | bytes | dict):
            yield from _flatten(item, method)
        else:
            raise ValidationError(f"{method}() expects Order(...)s, got {item!r}")


def _price(context: "RunContext", asset: str, quote: str, broker: str) -> float | None:
    """The last close of `asset` in `quote`, from an instrument that trades them, on `broker` if one does."""
    candidates = sorted(
        (
            instrument
            for instrument in context.config.instruments.values()
            if {instrument.base, instrument.quote} == {asset, quote}
        ),
        key=lambda instrument: instrument.broker != broker,
    )
    for instrument in candidates:
        closes = context.frame(instrument)["close"]
        if closes.empty:
            continue
        close = float(closes.iloc[-1])
        return close if instrument.base == asset else 1 / close
    return None


class Strategy:
    """Base class of every Straufi strategy.

    Subclass it and define two methods:
    - `config()` returns a `straufi.Config`: the instruments and indicators you need
    - `run(self)` is called when your strategy is triggered. Use `get_df`, `get_wide`, `get_balances`,
      `get_holdings`, `get_equity` and `get_open_orders` to look at the market and your account, and
      `place_order`, `cancel_order` and `cancel_all` to trade.
    """

    _context: "RunContext | None" = None

    @staticmethod
    def config() -> Config:
        """Returns the instruments, indicators and data your strategy needs. Must be a `@staticmethod`."""
        raise NotImplementedError("Your strategy must define a @staticmethod config() method")

    def run(self) -> None:
        """Called each time your strategy is triggered, at the `frequency` of its `Config`."""
        raise NotImplementedError("Your strategy must define a run() method")

    def get_df(self, instrument_or_alias: str | Instrument | None = None) -> "pd.DataFrame":
        """Returns a DataFrame of candles and indicators with all your instruments or the one you specify.

        >>> self.get_df("pepe")  # One of your instruments, by its alias
        >>> self.get_df(Instrument("DOGE", "USDT", "binance"))  # The same, by its Instrument
        >>> self.get_df()  # All your instruments, sorted by instrument then timestamp
        >>> self.get_df().groupby("instrument")  # ... for example to work on each instrument

        Index: timestamp, the open time of each candle (UTC).
        Columns: instrument, open, high, low, close, volume, plus one column per indicator value.

        By default the dataframe is already sorted:
        1. By instrument (alphanumerically with base + quote + broker)
        2. By timestamp (oldest to newest)
        """
        context = self._require_context("get_df")
        if instrument_or_alias is None:
            return context.data.copy()

        instrument = context.config.resolve_instrument(instrument_or_alias)
        return context.frame(instrument).copy()

    def get_wide(self, column: str = "close") -> "pd.DataFrame":
        """One column of all your instruments side by side: indexed by timestamp, with one column per instrument
        alias. Handy to compare instruments, or to compute on all of them at once.

        >>> self.get_wide("close")  # Columns "btc", "eth"... with the close prices
        >>> self.get_wide("close").pct_change().iloc[-1]  # The last return of every instrument
        >>> self.get_wide("rsi14").iloc[-1].idxmin()  # The alias of the most oversold instrument
        """
        import pandas as pd

        context = self._require_context("get_wide")
        if column == "instrument" or column not in context.data.columns:
            known = ", ".join(repr(name) for name in context.data.columns if name != "instrument")
            raise ValidationError(f"get_wide() got an unknown column {column!r}. The columns are: {known}")
        series = {alias: context.frame(instrument)[column] for alias, instrument in context.config.instruments.items()}
        return pd.DataFrame(series)

    def now(self) -> datetime:
        """The time this run was triggered, in UTC. In a backtest, the simulated time.

        Your data ends with the last candle closed at that time. Prefer it over `datetime.now()`, so that your
        strategy behaves the same in backtests and live.
        """
        return self._require_context("now").execution_time

    def get_budget(self) -> dict[str, dict[str, float]]:
        """How much of each asset you have, by broker then by symbol.

        It only includes the brokers of the instruments in your Config.

        >>> self.get_budget()  # {"binance": {"USDT": 100.0, "PEPE": 5000.0}, "coinbase": {"BTC": 0.5}}
        >>> self.get_budget()["binance"].get("USDT", 0)  # How much USDT you can spend on Binance
        """
        context = self._require_context("get_budget")
        brokers = {instrument.broker for instrument in context.config.instruments.values()}

        result: dict[str, dict[str, float]] = defaultdict(dict)
        for budget in context.budgets:
            if budget.broker in brokers:
                result[budget.broker][budget.symbol] = budget.amount

        return dict(result)

    def get_balances(self) -> dict[str, dict[str, Balance]]:
        """How much of each asset you have, by broker then by symbol: `free` to spend (what `get_budget()` gives),
        `locked` in your open orders until they fill or are canceled, and their `total`.

        It only includes the brokers of the instruments in your Config.

        >>> self.get_balances()["binance"]["USDT"]  # Balance(free=100.0, locked=50.0, total=150.0)
        >>> self.get_balances()["binance"]["PEPE"].total  # How much PEPE you own, even the part in a sell order
        """
        context = self._require_context("get_balances")
        free = self.get_budget()
        locked: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
        for order in context.positions:
            if order.broker in free:
                asset, amount = _locked(order)
                locked[order.broker][asset] += max(amount, 0.0)

        return {
            broker: {
                asset: Balance(free=assets.get(asset, 0.0), locked=locked[broker].get(asset, 0.0))
                for asset in {**assets, **locked[broker]}
            }
            for broker, assets in free.items()
        }

    def get_holdings(self) -> dict[str, dict[str, float]]:
        """Everything you own, by broker then by symbol: the `total` of `get_balances()`, what you can spend plus what
        your open orders lock. Assets you have none of are left out.

        >>> self.get_holdings()  # {"binance": {"USDT": 150.0, "PEPE": 5000.0}}
        """
        return {
            broker: {asset: balance.total for asset, balance in balances.items() if balance.total}
            for broker, balances in self.get_balances().items()
        }

    def get_equity(self, quote: str, broker: str | None = None) -> float:
        """What everything you own (`get_holdings()`) is worth in `quote`, at the last close of your instruments.

        >>> self.get_equity("USDT")  # On all your brokers
        >>> self.get_equity("USDT", broker="binance")  # Only on Binance

        Each asset is priced with an instrument of your Config that trades it against `quote` (either way round),
        on the same broker when there is one. Raises `ValidationError` for an asset that none of them prices: add an
        instrument for it to your Config.
        """
        context = self._require_context("get_equity")
        quote = quote.upper()
        holdings = self.get_holdings()
        if broker is not None:
            holdings = {broker.lower(): holdings.get(broker.lower(), {})}

        total = 0.0
        for holding_broker, assets in holdings.items():
            for asset, amount in assets.items():
                price = 1.0 if asset == quote else _price(context, asset, quote, holding_broker)
                if price is None:
                    raise ValidationError(
                        f"get_equity() can't price {asset} in {quote}: no instrument of your Config trades {asset} "
                        f"against {quote}. Add one, e.g. Instrument({asset!r}, {quote!r}, {holding_broker!r})"
                    )
                total += amount * price
        return total

    def get_open_orders(self) -> list[Order]:
        """Your open orders: submitted, waiting in the order book, or partially filled.

        >>> self.get_open_orders()  # All of them
        >>> [order for order in self.get_open_orders() if order.instrument == instrument]  # Those of an instrument

        To know what you own, use `get_holdings()` (or `get_budget()` for what you can spend).
        """
        context = self._require_context("get_open_orders")
        return list(context.positions)

    def place_order(self, *orders: Orders) -> list[Order]:
        """Place one or more orders. Returns the orders placed."""
        context = self._require_context("place_order")

        flat = list(_flatten(orders, "place_order"))
        if not flat:
            raise ValidationError("place_order() needs at least one Order")

        placed = []
        for order in flat:
            if not order.is_new:
                raise ValidationError(
                    f"This order already exists (status {order.status}). Create a new one, or use cancel_order()"
                )

            if order.instrument not in context.config.instruments.values():
                raise ValidationError(f"Cannot place an order on {order.instrument}: it is not in your Config")

            # Copy instead of modifying the user's object so they can reuse it.
            placed.append(dataclasses.replace(order))

        context.orders.extend(placed)
        return placed

    def cancel_order(self, *orders: Orders) -> list[Order]:
        """Cancel one or more of your open orders, as returned by `get_open_orders()`. Returns the orders to cancel.

        >>> for order in self.get_open_orders():
        ...     if order.side == OrderSide.BUY:
        ...         self.cancel_order(order)

        Canceling the same order twice is harmless. Like `place_order`, it accepts several orders or lists.
        """
        context = self._require_context("cancel_order")

        flat = list(_flatten(orders, "cancel_order"))
        if not flat:
            raise ValidationError("cancel_order() needs at least one Order")

        open_ids = {position.id for position in context.positions if position.id is not None}
        canceled_ids = {order.id for order in context.cancellations}
        canceled = []
        for order in flat:
            if order.is_new:
                raise ValidationError(
                    "This order was never placed, so it can't be canceled. Only orders from get_open_orders() can be"
                )
            if order.id not in open_ids:
                raise ValidationError(f"{order} is not one of your open orders (see get_open_orders())")
            if order.id in canceled_ids:
                continue

            canceled_ids.add(order.id)
            canceled.append(order)

        context.cancellations.extend(canceled)
        return canceled

    def cancel_all(self, instrument_or_alias: str | Instrument | None = None) -> list[Order]:
        """Cancel all your open orders, or those of one instrument. Returns the orders to cancel.

        >>> self.cancel_all()  # Every open order
        >>> self.cancel_all("btc")  # Those of one instrument, by its alias or its Instrument
        """
        context = self._require_context("cancel_all")
        orders = list(context.positions)
        if instrument_or_alias is not None:
            instrument = context.config.resolve_instrument(instrument_or_alias)
            orders = [order for order in orders if order.instrument == instrument]
        return self.cancel_order(orders) if orders else []

    def instruments(self) -> Iterator[tuple[str, Instrument]]:
        """Iterate over the instruments in your Config.

        >>> for alias, instrument in self.instruments():
        ...     print(alias, instrument)
        """
        context = self._require_context("instruments")
        yield from context.config.instruments.items()

    def _require_context(self, method: str) -> "RunContext":
        if self._context is None:
            raise NotRunningError(f"{method}() only works while your strategy is running on Straufi")
        return self._context
