# straufi

Write trading strategies in Python and run them on [Straufi](https://straufi.com).

```sh
uv add straufi             # or `poetry add straufi` / `pip install straufi`
straufi login              # Log in via your browser
straufi init my-strategy   # Create a strategy project, venv, and git repo
cd my-strategy

straufi build              # Package and build your strategy on Straufi
straufi backtest           # Run and inspect backtests
straufi deploy             # Deploy a build to paper or live trading
```

## Writing a strategy

Subclass `Strategy` and implement two methods:
- `config()` (`@staticmethod`) returns a `Config` declaring your instruments, indicators, and history.
- `run()` executes on each trigger with your latest market data and account state.

```python
from straufi import Config, Every, Instrument, Order, OrderSide, OrderType, Strategy
from straufi.indicators import RSI, BollingerBands


class MeanReversion(Strategy):
    @staticmethod
    def config():
        return Config(
            instruments={
                "btc": Instrument("BTC", "USDT", "binance"),
                "eth": Instrument("ETH", "USDT", "binance"),
            },
            indicators={
                "rsi14": RSI(period=14),
                "bb": BollingerBands(period=20),
            },
            lookback=24,
            interval="1h",
            frequency=Every("1h"),
        )

    def run(self) -> None:
        budgets = self.get_budget()
        open_orders = self.get_open_orders()

        for alias, instrument in self.instruments():
            df = self.get_df(alias)
            last = df.iloc[-1]

            broker_budget = budgets.get(instrument.broker, {})
            quote_available = broker_budget.get(instrument.quote, 0.0)
            base_owned = broker_budget.get(instrument.base, 0.0)

            print(f"{instrument}: close={last.close} rsi={last.rsi14:.1f} {instrument.quote}={quote_available}")

            if any(order.instrument == instrument for order in open_orders):
                continue

            if last.rsi14 < 30 and last.close < last.bb_lower and quote_available > 0:
                self.place_order(
                    Order(
                        instrument=instrument,
                        type=OrderType.MARKET,
                        side=OrderSide.BUY,
                        quote_volume=quote_available * 0.1,
                    )
                )
            elif last.rsi14 > 70 and last.close > last.bb_upper and base_owned > 0:
                self.place_order(
                    Order(
                        instrument=instrument,
                        type=OrderType.MARKET,
                        side=OrderSide.SELL,
                        volume=base_owned,
                    )
                )
```

Inside `run()`, you can call:
- `self.get_df()` — OHLCV and indicator DataFrame for all instruments or a single alias.
- `self.get_wide("close")` — a single column across all instruments, one column per alias.
- `self.get_budget()` — free balances by broker and symbol, e.g. `{"binance": {"USDT": 100.0}}`.
- `self.get_balances()` — `free`, `locked`, and `total` balances by broker and symbol.
- `self.get_holdings()` — total balances (free + locked in open orders) by broker and symbol.
- `self.get_equity("USDT")` — total value of your holdings in the given quote asset.
- `self.get_open_orders()` — currently open `Order` objects.
- `self.place_order()` — submit one or more orders.
- `self.cancel_order()` — cancel specific open orders.
- `self.cancel_all()` — cancel all open orders, optionally filtered to one instrument.
- `self.instruments()` — iterate over `(alias, Instrument)` pairs from your config.

Full documentation: https://docs.straufi.com

## Commands

Run these inside a project directory, or pass `--project <dir>`.

| Command | Description |
|---|---|
| `straufi build` | Package and build the project on Straufi. Use `--dry-run` to validate and list files without uploading. |
| `straufi backtest` | Run a backtest, or open the backtest page in your browser if called without options. |
| `straufi backtest list` | List recent backtests. Filter with `--status`. |
| `straufi backtest show <id>` | Show status, metrics, and trades for a backtest. Use `--summary` to omit trades and metric series. |
| `straufi backtest wait <id...>` | Wait for backtests to finish and display results. Exits non-zero if any backtest fails. |
| `straufi backtest logs <id>` | Print strategy logs with simulated timestamps. |
| `straufi backtest cancel <id>` | Cancel a running backtest. |
| `straufi deploy` | Deploy a build, or open the deploy page in your browser if called without options. |
| `straufi status` | Show strategy state, next run time, and recent executions. |
| `straufi pause` / `straufi resume` | Pause or resume the strategy without touching open orders. |
| `straufi usage` | Show plan quota usage and reset times. |
| `straufi instruments` | List tradeable instruments. Filter with `--broker`. |

`straufi build` skips rebuilding when nothing changed since the last build, checks your hourly build quota before uploading, and cancels on Ctrl+C.

Pass `--json` to any command for structured JSON output on stdout.
