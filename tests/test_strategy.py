from datetime import UTC, datetime, timedelta, timezone

import pandas as pd
import pytest

from straufi import (
    Balance,
    Budget,
    Config,
    Instrument,
    NotRunningError,
    Order,
    Strategy,
    ValidationError,
    crossed_above,
    crossed_below,
)
from straufi.lib import runtime

PEPE = Instrument("PEPE", "USDT", "binance")
DOGE = Instrument("DOGE", "USDT", "binance")
BTC = Instrument("BTC", "EUR", "kraken")


class Sample(Strategy):
    @staticmethod
    def config():
        return Config(instruments={"pepe": PEPE, "doge": DOGE, "btc": BTC}, lookback=10, interval="1h", frequency="1h")

    def run(self):
        for _, instrument in self.instruments():
            self.place_order(Order(instrument=instrument, type="MARKET", side="BUY", quote_volume=10))


def make_position(order_id, instrument, **kwargs):
    return Order(
        id=order_id,
        instrument=instrument,
        type="LIMIT",
        side="BUY",
        volume=1,
        limit_price=1,
        status="NEW",
        **kwargs,
    )


def make_context(strategy):
    timestamps = pd.to_datetime([1697040000, 1697043600] * 3, unit="s", utc=True)
    data = pd.DataFrame(
        {"instrument": [BTC, BTC, DOGE, DOGE, PEPE, PEPE], "close": [1.0, 2.0, 10.0, 20.0, 100.0, 200.0]},
        index=pd.Index(timestamps, name="timestamp"),
    )
    context = runtime.RunContext(
        config=runtime.load_config(strategy),
        data=data,
        budgets=[
            Budget("binance", "USDT", 100),
            Budget("binance", "PEPE", 1e6),
            Budget("kraken", "EUR", 5),
            Budget("coinbase", "USDC", 50),  # Unconfigured broker
        ],
        positions=[make_position("p1", PEPE), make_position("p2", BTC)],
        execution_time=datetime(2023, 10, 11, 18, tzinfo=UTC),
        mode=runtime.RunMode.LIVE,
    )
    runtime.bind(strategy, context)
    return context


def test_get_df():
    strategy = Sample()
    make_context(strategy)

    pepe = strategy.get_df("pepe")
    assert pepe["close"].tolist() == [100.0, 200.0]
    assert pepe.index.name == "timestamp"
    assert set(pepe["instrument"]) == {PEPE}
    assert strategy.get_df(DOGE)["close"].tolist() == [10.0, 20.0]

    everything = strategy.get_df()
    assert len(everything) == 6
    assert everything.groupby("instrument")["close"].last().to_dict() == {BTC: 2.0, DOGE: 20.0, PEPE: 200.0}

    # Returned DataFrames are copies.
    pepe["close"] = 0
    assert strategy.get_df("pepe")["close"].tolist() == [100.0, 200.0]

    with pytest.raises(ValidationError, match=r"Unknown instrument 'eth'\. Configured instruments: 'pepe'"):
        strategy.get_df("eth")


def test_get_wide():
    strategy = Sample()
    make_context(strategy)

    wide = strategy.get_wide("close")
    assert list(wide.columns) == ["pepe", "doge", "btc"]
    assert wide["pepe"].tolist() == [100.0, 200.0]
    assert wide["btc"].tolist() == [1.0, 2.0]
    assert wide.index.name == "timestamp"

    with pytest.raises(ValidationError, match=r"Unknown column 'rsi' in get_wide\(\)\. Available columns: 'close'"):
        strategy.get_wide("rsi")


def test_budget_balances_and_holdings():
    strategy = Sample()
    context = make_context(strategy)

    assert strategy.get_budget() == {"binance": {"USDT": 100, "PEPE": 1e6}, "kraken": {"EUR": 5}}
    assert [o.id for o in strategy.get_open_orders()] == ["p1", "p2"]
    assert strategy.get_balances() == {
        "binance": {"USDT": Balance(free=100, locked=1), "PEPE": Balance(free=1e6, locked=0)},
        "kraken": {"EUR": Balance(free=5, locked=1)},
    }

    context.positions = [
        make_position("p1", PEPE, volume_traded=0.5, quote_volume_traded=0.5),
        Order(id="p2", instrument=DOGE, type="LIMIT", side="BUY", volume=4, limit_price=2.5, status="NEW"),
        Order(id="p3", instrument=DOGE, type="MARKET", side="BUY", quote_volume=7, status="SUBMITTED"),
        Order(
            id="p4",
            instrument=BTC,
            type="LIMIT",
            side="SELL",
            volume=3,
            limit_price=1,
            status="PARTIALLY_FILLED",
            volume_traded=1,
        ),
    ]
    assert strategy.get_holdings() == {
        "binance": {"USDT": 100 + 0.5 + 10 + 7, "PEPE": 1e6},
        "kraken": {"EUR": 5, "BTC": 2},
    }

    context.budgets = [Budget("binance", "USDT", 0)]
    context.positions = []
    assert strategy.get_holdings() == {"binance": {}}


def test_get_equity():
    strategy = Sample()
    make_context(strategy)

    assert strategy.get_equity("USDT", broker="binance") == 101 + 1e6 * 200
    assert strategy.get_equity("usdt", broker="Binance") == 101 + 1e6 * 200
    assert strategy.get_equity("PEPE", broker="binance") == 1e6 + 101 / 200
    assert strategy.get_equity("EUR", broker="kraken") == 6
    assert strategy.get_equity("USDT", broker="coinbase") == 0

    with pytest.raises(ValidationError, match=r"Cannot price EUR in USDT.*Instrument\('EUR', 'USDT', 'kraken'\)"):
        strategy.get_equity("USDT")


def test_place_and_cancel_orders():
    strategy = Sample()
    context = make_context(strategy)

    a = Order(instrument=PEPE, type="MARKET", side="BUY", volume=1)
    b = Order(instrument=DOGE, type="MARKET", side="SELL", volume=2)
    c = Order(instrument=BTC, type="MARKET", side="SELL", volume=3)
    placed = strategy.place_order(a, [b, (c,)])

    assert [o.volume for o in placed] == [1, 2, 3]
    assert placed[0] is not a
    assert context.orders == placed

    p1, p2 = strategy.get_open_orders()
    assert strategy.cancel_order(p1) == [p1]
    assert strategy.cancel_order([p1, p2]) == [p2]  # Duplicate ignored
    assert context.cancellations == [p1, p2]


def test_cancel_all():
    strategy = Sample()
    context = make_context(strategy)

    assert [o.id for o in strategy.cancel_all("pepe")] == ["p1"]
    assert [o.id for o in strategy.cancel_all()] == ["p2"]
    assert [o.id for o in context.cancellations] == ["p1", "p2"]
    assert strategy.cancel_all(DOGE) == []


def test_order_validation_errors():
    strategy = Sample()
    context = make_context(strategy)

    with pytest.raises(ValidationError, match="at least one"):
        strategy.place_order()
    with pytest.raises(ValidationError, match="already exists"):
        strategy.place_order(strategy.get_open_orders()[0])
    with pytest.raises(ValidationError, match="not in your Config"):
        strategy.place_order(
            Order(instrument=Instrument("ETH", "USDT", "binance"), type="MARKET", side="BUY", volume=1)
        )

    mutated = Order(instrument=PEPE, type="LIMIT", side="BUY", volume=1, limit_price=1)
    mutated.limit_price = None
    with pytest.raises(ValidationError, match="limit_price is required"):
        strategy.place_order(mutated)

    with pytest.raises(ValidationError, match="Cannot cancel a new order"):
        strategy.cancel_order(Order(instrument=PEPE, type="MARKET", side="BUY", volume=1))
    with pytest.raises(ValidationError, match="not an open order"):
        strategy.cancel_order(make_position("unknown", PEPE))

    assert context.orders == []


def test_run_strategy_and_context():
    strategy = Sample()
    context = make_context(strategy)

    assert list(strategy.instruments()) == [("pepe", PEPE), ("doge", DOGE), ("btc", BTC)]
    assert strategy.now() == datetime(2023, 10, 11, 18, tzinfo=UTC)

    runtime.run_strategy(strategy, context)
    assert [o.instrument for o in context.orders] == [PEPE, DOGE, BTC]
    assert context.cancellations == []

    with pytest.raises(NotRunningError):
        Sample().get_df("pepe")


def test_load_config_variants():
    class AsAttribute(Strategy):
        config = Config(instruments={"pepe": PEPE}, lookback=1, interval="1h", frequency="1h")  # pyright: ignore[reportAssignmentType]

        def run(self): ...

    class NoRun(Strategy):
        @staticmethod
        def config():
            return Config(instruments={"pepe": PEPE}, lookback=1, interval="1h", frequency="1h")

    class BadConfig(Strategy):
        @staticmethod
        def config():  # pyright: ignore[reportIncompatibleMethodOverride]
            return {"lookback": 1}

        def run(self): ...

    assert runtime.load_config(AsAttribute()).lookback == 1
    with pytest.raises(ValidationError, match="run"):
        runtime.load_config(NoRun())
    with pytest.raises(ValidationError, match="must return a Config"):
        runtime.load_config(BadConfig())


def test_run_context_validation():
    context = make_context(Sample())
    paris = timezone(timedelta(hours=2))
    other = runtime.RunContext(
        config=context.config,
        data=context.data,
        budgets=[],
        positions=[],
        execution_time=datetime(2023, 10, 11, 20, tzinfo=paris),
        mode=runtime.RunMode.BACKTEST,
    )
    assert other.execution_time == datetime(2023, 10, 11, 18, tzinfo=UTC)

    with pytest.raises(ValidationError, match="timezone"):
        runtime.RunContext(
            config=context.config,
            data=context.data,
            budgets=[],
            positions=[],
            execution_time=datetime(2023, 10, 11, 18),
            mode=runtime.RunMode.LIVE,
        )


def test_crossovers():
    fast, slow = pd.Series([1, 2, 4]), pd.Series([3, 3, 3])
    assert crossed_above(fast, slow)
    assert not crossed_below(fast, slow)
    assert crossed_below(pd.Series([50, 20]), 30)
    assert not crossed_above(pd.Series([float("nan"), 50]), 30)
    assert not crossed_above(pd.Series([50]), 30)
