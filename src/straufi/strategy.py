"""Base `Strategy` class for Straufi trading strategies."""

import dataclasses
from collections import defaultdict
from collections.abc import Iterable, Iterator
from datetime import datetime
from typing import TYPE_CHECKING

from straufi.config import Config
from straufi.enums import OrderSide, OrderType
from straufi.instrument import Balance, Instrument
from straufi.lib.errors import NotRunningError, ValidationError
from straufi.order import Order

if TYPE_CHECKING:
    import pandas as pd

    from straufi.lib.runtime import RunContext

type Orders = Order | Iterable[Orders]

_MARKET_TYPES = {OrderType.MARKET, OrderType.STOP_LOSS, OrderType.TAKE_PROFIT}


def _locked_amount(order: Order) -> tuple[str, float]:
    """Return the asset and remaining amount locked by an open order."""
    if order.side is OrderSide.SELL:
        remaining = (order.volume or 0) - (order.volume_traded or 0)
        return order.base, remaining

    # Market orders lock quote_volume; limit orders lock limit_price * volume.
    if order.type in _MARKET_TYPES:
        committed = order.quote_volume or 0
    else:
        committed = (order.limit_price or 0) * (order.volume or 0)

    return order.quote, committed - (order.quote_volume_traded or 0)


def _flatten_orders(items: Iterable[object], method: str) -> Iterator[Order]:
    for item in items:
        if isinstance(item, Order):
            yield item
        elif isinstance(item, Iterable) and not isinstance(item, str | bytes | dict):
            yield from _flatten_orders(item, method)
        else:
            raise ValidationError(f"{method}() expects Order instances, got {item!r}")


def _latest_price(context: "RunContext", asset: str, quote: str, broker: str) -> float | None:
    """Return the latest close of `asset` in `quote`, preferring an instrument on `broker`."""
    candidates = [
        instrument
        for instrument in context.config.instruments.values()
        if {instrument.base, instrument.quote} == {asset, quote}
    ]
    candidates.sort(key=lambda instrument: instrument.broker != broker)

    for instrument in candidates:
        closes = context.frame(instrument)["close"]
        if closes.empty:
            continue

        close = float(closes.iloc[-1])
        return close if instrument.base == asset else 1 / close

    return None


class Strategy:
    """Base class for Straufi trading strategies.

    Subclass `Strategy` and implement:
    - `config()` (`@staticmethod`) returning a `Config`
    - `run(self)` reading market/account data and placing or canceling orders
    """

    _context: "RunContext | None" = None

    @staticmethod
    def config() -> Config:
        """Return the `Config` for this strategy. Must be a `@staticmethod`."""
        raise NotImplementedError("Strategy must define a @staticmethod config() method")

    def run(self) -> None:
        """Execute one tick of the strategy."""
        raise NotImplementedError("Strategy must define a run() method")

    def get_df(self, instrument_or_alias: str | Instrument | None = None) -> "pd.DataFrame":
        """Return a DataFrame of OHLCV candles and indicators for one or all instruments.

        >>> self.get_df("pepe")
        >>> self.get_df(Instrument("DOGE", "USDT", "binance"))
        >>> self.get_df()

        Indexed by candle open time (`timestamp`, UTC) with columns `instrument`, `open`, `high`,
        `low`, `close`, `volume`, and one column per indicator output. Sorted by instrument, then
        timestamp ascending.
        """
        context = self._require_context("get_df")

        if instrument_or_alias is None:
            return context.data.copy()

        instrument = context.config.resolve_instrument(instrument_or_alias)
        return context.frame(instrument).copy()

    def get_wide(self, column: str = "close") -> "pd.DataFrame":
        """Return a single column across all instruments, indexed by timestamp with one column per alias.

        >>> self.get_wide("close")
        >>> self.get_wide("close").pct_change().iloc[-1]
        >>> self.get_wide("rsi14").iloc[-1].idxmin()
        """
        import pandas as pd

        context = self._require_context("get_wide")

        if column == "instrument" or column not in context.data.columns:
            known = ", ".join(repr(name) for name in context.data.columns if name != "instrument")
            raise ValidationError(f"Unknown column {column!r} in get_wide(). Available columns: {known}")

        series = {alias: context.frame(instrument)[column] for alias, instrument in context.config.instruments.items()}
        return pd.DataFrame(series)

    def now(self) -> datetime:
        """Return the current execution timestamp in UTC (simulated time during backtests).

        Use this instead of `datetime.now()` so backtests match live runs.
        """
        return self._require_context("now").execution_time

    def get_budget(self) -> dict[str, dict[str, float]]:
        """Return free balances by broker and symbol for brokers in your Config.

        >>> self.get_budget()  # {"binance": {"USDT": 100.0, "PEPE": 5000.0}}
        >>> self.get_budget()["binance"].get("USDT", 0)
        """
        context = self._require_context("get_budget")
        configured_brokers = {instrument.broker for instrument in context.config.instruments.values()}

        result: dict[str, dict[str, float]] = defaultdict(dict)
        for budget in context.budgets:
            if budget.broker in configured_brokers:
                result[budget.broker][budget.symbol] = budget.amount

        return dict(result)

    def get_balances(self) -> dict[str, dict[str, Balance]]:
        """Return `Balance(free, locked, total)` by broker and symbol for brokers in your Config.

        >>> self.get_balances()["binance"]["USDT"]  # Balance(free=100.0, locked=50.0, total=150.0)
        >>> self.get_balances()["binance"]["PEPE"].total
        """
        context = self._require_context("get_balances")
        free = self.get_budget()

        locked: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
        for order in context.positions:
            if order.broker in free:
                asset, amount = _locked_amount(order)
                locked[order.broker][asset] += max(amount, 0.0)

        balances: dict[str, dict[str, Balance]] = {}
        for broker, free_assets in free.items():
            all_assets = set(free_assets) | set(locked[broker])
            balances[broker] = {
                asset: Balance(free=free_assets.get(asset, 0.0), locked=locked[broker].get(asset, 0.0))
                for asset in all_assets
            }

        return balances

    def get_holdings(self) -> dict[str, dict[str, float]]:
        """Return total holdings (free + locked in open orders) by broker and symbol, omitting zero balances.

        >>> self.get_holdings()  # {"binance": {"USDT": 150.0, "PEPE": 5000.0}}
        """
        return {
            broker: {asset: balance.total for asset, balance in balances.items() if balance.total}
            for broker, balances in self.get_balances().items()
        }

    def get_equity(self, quote: str, broker: str | None = None) -> float:
        """Return total value of your holdings in `quote` using the latest close prices.

        >>> self.get_equity("USDT")
        >>> self.get_equity("USDT", broker="binance")

        Raises `ValidationError` if any held asset has no matching instrument against `quote` in your Config.
        """
        context = self._require_context("get_equity")
        quote = quote.upper()
        holdings = self.get_holdings()

        if broker is not None:
            broker_key = broker.lower()
            holdings = {broker_key: holdings.get(broker_key, {})}

        total = 0.0
        for holding_broker, assets in holdings.items():
            for asset, amount in assets.items():
                price = 1.0 if asset == quote else _latest_price(context, asset, quote, holding_broker)

                if price is None:
                    raise ValidationError(
                        f"Cannot price {asset} in {quote} because no configured instrument trades that pair. "
                        f"Add Instrument({asset!r}, {quote!r}, {holding_broker!r}) to your Config."
                    )

                total += amount * price

        return total

    def get_open_orders(self) -> list[Order]:
        """Return currently open orders (submitted, in the order book, or partially filled)."""
        context = self._require_context("get_open_orders")
        return list(context.positions)

    def place_order(self, *orders: Orders) -> list[Order]:
        """Submit one or more orders and return the placed copies."""
        context = self._require_context("place_order")
        flat = list(_flatten_orders(orders, "place_order"))

        if not flat:
            raise ValidationError("place_order() requires at least one Order")

        configured = context.config.instruments.values()
        placed = []

        for order in flat:
            if not order.is_new:
                raise ValidationError(
                    f"Order already exists (status {order.status}). Create a new Order or call cancel_order()."
                )

            if order.instrument not in configured:
                raise ValidationError(f"Cannot place order on {order.instrument} because it is not in your Config")

            # Copy so callers can safely reuse their Order object.
            placed.append(dataclasses.replace(order))

        context.orders.extend(placed)
        return placed

    def cancel_order(self, *orders: Orders) -> list[Order]:
        """Cancel one or more open orders returned by `get_open_orders()`.

        >>> for order in self.get_open_orders():
        ...     if order.side == OrderSide.BUY:
        ...         self.cancel_order(order)

        Duplicate cancellations are ignored.
        """
        context = self._require_context("cancel_order")
        flat = list(_flatten_orders(orders, "cancel_order"))

        if not flat:
            raise ValidationError("cancel_order() requires at least one Order")

        open_ids = {position.id for position in context.positions if position.id is not None}
        canceled_ids = {order.id for order in context.cancellations}
        canceled = []

        for order in flat:
            if order.is_new:
                raise ValidationError("Cannot cancel a new order. Pass orders from get_open_orders().")

            if order.id not in open_ids:
                raise ValidationError(f"{order} is not an open order")

            if order.id in canceled_ids:
                continue

            canceled_ids.add(order.id)
            canceled.append(order)

        context.cancellations.extend(canceled)
        return canceled

    def cancel_all(self, instrument_or_alias: str | Instrument | None = None) -> list[Order]:
        """Cancel all open orders, or only those for a specific instrument.

        >>> self.cancel_all()
        >>> self.cancel_all("btc")
        """
        context = self._require_context("cancel_all")
        orders = list(context.positions)

        if instrument_or_alias is not None:
            instrument = context.config.resolve_instrument(instrument_or_alias)
            orders = [order for order in orders if order.instrument == instrument]

        return self.cancel_order(orders) if orders else []

    def instruments(self) -> Iterator[tuple[str, Instrument]]:
        """Yield `(alias, Instrument)` pairs from your Config.

        >>> for alias, instrument in self.instruments():
        ...     print(alias, instrument)
        """
        context = self._require_context("instruments")
        yield from context.config.instruments.items()

    def _require_context(self, method: str) -> "RunContext":
        if self._context is None:
            raise NotRunningError(f"{method}() can only be called while the strategy is running")
        return self._context
