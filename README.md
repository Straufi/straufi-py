# straufi

Write trading strategies in Python, and run them on [Straufi](https://straufi.com).

```sh
uv add straufi             # or `poetry add straufi` or `pip install straufi`
straufi login              # Logs in in your browser
straufi init my-strategy   # Creates a strategy on Straufi, and its project, virtual environment and git repository
cd my-strategy

straufi build              # Uploads the code and builds it on Straufi
straufi backtest           # Run and manage your backtests (start one, see past backtests, see its results, its logs...)
straufi deploy             # Deploy a build to paper or live trading
```

## Writing a strategy

A Straufi strategy is a [Python class](https://docs.python.org/3/tutorial/classes.html) that extends the `Strategy` base class.
It must define two methods:
- `config()` (`@staticmethod`) that returns a `Config` object that tells Straufi the instruments, indicators, and historical data you need.
- `run()` that is called when your strategy is triggered, with the data of all your instruments.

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
            # `alias` is the key of the `instruments` dict in `Config`, `instrument` is the value.
            # You can use the alias to easily access dataframes or other data easily. Like here:
            df = self.get_df(alias)
            last = df.iloc[-1]

            broker_budget = budgets.get(instrument.broker, {})
            quote_available = broker_budget.get(instrument.quote, 0.0)  # e.g. how much USDT we can spend
            base_owned = broker_budget.get(instrument.base, 0.0)  # e.g. how much BTC we can sell

            print(f"{instrument}: close={last.close} rsi={last.rsi14:.1f} {instrument.quote}={quote_available}")

            if any(order.instrument == instrument for order in open_orders):
                # We already have an open order on this instrument
                continue

            if last.rsi14 < 30 and last.close < last.bb_lower and quote_available > 0:
                # Place a Market Buy order for 10% of the USDT we have available
                self.place_order(
                    Order(
                        instrument=instrument,
                        type=OrderType.MARKET,
                        side=OrderSide.BUY,
                        quote_volume=quote_available * 0.1,
                    )
                )
            elif last.rsi14 > 70 and last.close > last.bb_upper and base_owned > 0:
                # Place a Market Sell order for everything we have for this crypto
                self.place_order(
                    Order(
                        instrument=instrument,
                        type=OrderType.MARKET,
                        side=OrderSide.SELL,
                        volume=base_owned,
                    )
                )
```

Every time the strategy is triggered, `run` is called with the data of all your instruments. In `run`, you can use:
- `self.get_df()`: pandas DataFrame with the OHLCV and indicators of your instruments.
- `self.get_wide("close")`: one column of all your instruments side by side, a column per alias.
- `self.get_budget()`: how much of each asset you have, by broker then symbol: `{"binance": {"USDT": 100.0}}`.
- `self.get_balances()`: how much of each asset is `free`, `locked` in open orders, and their `total`.
- `self.get_holdings()`: everything you own, by broker then symbol, including what your open orders lock.
- `self.get_equity("USDT")`: what everything you own is worth in USDT, at the last close of your instruments.
- `self.get_open_orders()`: all your open orders, as `Order`s.
- `self.place_order()`: places orders on the market.
- `self.cancel_order()`: cancels open orders (those retrieved from `get_open_orders()`).
- `self.cancel_all()`: cancels all your open orders, or those of one instrument.
- `self.instruments()`: iterates over your instruments, as `(alias, Instrument)` pairs.

Learn more by reading the documentation at https://docs.straufi.com

## Commands

Run them from the project, or point to it with `--project`.

| Command | Does |
|---|---|
| `straufi build` | Packages the project and builds it on Straufi. With `--dry-run`, only runs the checks and shows the files that would be packaged, without sending anything |
| `straufi backtest` | Backtests a build of the strategy on past data. Without options, opens the page to do it in your browser |
| `straufi backtest list` | Lists the last backtests of the strategy, e.g. only the running ones with `--status running` |
| `straufi backtest show <id>` | Shows a backtest: its status, metrics and trades. `--summary` leaves out the trades, and with `--json` the time series of the metrics |
| `straufi backtest wait <id...>` | Waits until backtests are finished, then shows them. Fails if one of them didn't complete |
| `straufi backtest logs <id>` | Shows what the strategy printed during a backtest, at the simulated time of each tick |
| `straufi backtest cancel <id>` | Cancels a backtest that is not finished |
| `straufi deploy` | Deploys a build of the strategy. Without options, opens the page to do it in your browser |
| `straufi status` | Shows what the strategy runs, when it runs next, and its last executions |
| `straufi pause` / `straufi resume` | Stops or restarts the strategy. Its open orders stay open |
| `straufi usage` | Shows what you used of your plan: backtest hours and builds this hour, what's left, and when they reset |
| `straufi instruments` | Lists the instruments strategies can trade, e.g. `--broker binance` |

`build` only builds the code again if it changed since the last build, and stops before uploading when you have no build left this hour. Pressing Ctrl+C while it runs cancels it.

Pass `--json` to any commands to return a single JSON document in stdout.
