from datetime import timedelta

import pytest

from straufi import Config, Every, Frequency, Instrument, ValidationError
from straufi.indicators import (
    ADX,
    ATR,
    EMA,
    MACD,
    RSI,
    SMA,
    AwesomeOscillator,
    BollingerBands,
    Ichimoku,
    ParabolicSAR,
    StochasticRSI,
    SuperTrend,
)

PEPE = Instrument("pepe", "usdt", "Binance")
DOGE = Instrument("DOGE", "USDT", "binance")


def test_instrument_normalization():
    assert Instrument("PEPE", "USDT", "binance") == PEPE
    assert str(PEPE) == "PEPE/USDT on binance"

    base, quote, broker = PEPE
    assert (base, quote, broker) == ("PEPE", "USDT", "binance")


def test_config_manifest():
    config = Config(
        indicators={
            "atr14": ATR(period=14),
            "bb": BollingerBands(period=20),
            "ema12": EMA(period=12, price_type="close"),
            "macd": MACD(short_period=12, long_period=26, signal_period=9),
            "rsi14": RSI(period=14),
            "sma20": SMA(period=20, price_type="close"),
        },
        lookback=24 * 120,
        interval="15min",
        frequency=Every("1h"),
        instruments={"pepe": PEPE, "doge": DOGE},
    )

    assert config.indicator_columns()["bb"] == {"upper": "bb_upper", "middle": "bb_middle", "lower": "bb_lower"}
    assert config.indicator_columns()["rsi14"] == {"rsi": "rsi14"}

    manifest = config.to_dict()
    assert manifest["version"] == 1
    assert manifest["interval"] == {"minutes": 15}
    assert manifest["frequency"] == {"type": "every", "minutes": 60}
    assert manifest["instruments"]["pepe"] == {"base": "PEPE", "quote": "USDT", "broker": "binance"}
    assert manifest["indicators"]["macd"] == {
        "indicatorName": "macd",
        "parameters": {"shortPeriod": 12, "longPeriod": 26, "signalPeriod": 9, "priceType": "close"},
        "columns": {"macd": "macd_macd", "signal": "macd_signal"},
    }
    assert manifest["indicators"]["bb"] == {
        "indicatorName": "bollinger-bands",
        "parameters": {"period": 20, "priceType": "close"},
        "columns": {"upper": "bb_upper", "middle": "bb_middle", "lower": "bb_lower"},
    }


def test_resolve_instruments():
    config = Config(instruments={"pepe": PEPE, "doge": DOGE}, lookback=10, interval="1h", frequency="1h")

    assert config.resolve_instrument("doge") == DOGE
    assert config.resolve_instrument(DOGE) == DOGE
    assert config.resolve_instrument_alias(DOGE) == "doge"
    assert config.resolve_instrument_alias("pepe") == "pepe"

    with pytest.raises(ValidationError, match=r"Unknown instrument 'eth'\. Configured instruments: 'pepe', 'doge'"):
        config.resolve_instrument("eth")

    with pytest.raises(ValidationError, match="not in your instruments"):
        config.resolve_instrument_alias(Instrument("BTC", "USDT", "binance"))


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"instruments": {}}, "cannot be empty"),
        ({"instruments": [PEPE]}, "must be a dict"),
        ({"instruments": {"a": PEPE, "b": PEPE}}, "listed twice"),
        ({"instruments": {"a": "PEPE"}}, "must be an Instrument"),
        ({"lookback": 0}, "greater than 0"),
        ({"lookback": 1.5}, "integer"),
        ({"frequency": Every}, "forget the parentheses"),
        ({"interval": "7min"}, "interval must be one of"),
        ({"frequency": "30min"}, "multiple of interval"),
        ({"indicators": {"r": RSI}}, "forget the parentheses"),
        ({"indicators": {"instrument": RSI()}}, "reserved"),
        ({"indicators": {"bb": BollingerBands(), "bb_upper": SMA(5)}}, "rename"),
    ],
)
def test_invalid_configs(overrides, message):
    base = {"instruments": {"pepe": PEPE}, "lookback": 10, "interval": "1h", "frequency": "1h"}
    with pytest.raises(ValidationError, match=message):
        Config(**{**base, **overrides})


@pytest.mark.parametrize(
    ("indicator", "expected"),
    [
        (
            ADX(),
            {
                "indicatorName": "adx",
                "parameters": {"period": 14, "smoothingPeriod": 14},
                "columns": {"adx": "key_adx", "plusDi": "key_plus_di", "minusDi": "key_minus_di"},
            },
        ),
        (
            Ichimoku(),
            {
                "indicatorName": "ichimoku",
                "parameters": {"conversionPeriod": 9, "basePeriod": 26, "leadingSpanBPeriod": 52, "displacement": 26},
                "columns": {
                    "conversion": "key_conversion",
                    "base": "key_base",
                    "leadingSpanA": "key_leading_span_a",
                    "leadingSpanB": "key_leading_span_b",
                },
            },
        ),
        (
            StochasticRSI(k_smoothing=1, price_type="open"),
            {
                "indicatorName": "stochastic-rsi",
                "parameters": {
                    "rsiPeriod": 14,
                    "stochasticPeriod": 14,
                    "kSmoothing": 1,
                    "dPeriod": 3,
                    "priceType": "open",
                },
                "columns": {"k": "key_k", "d": "key_d"},
            },
        ),
        (
            SuperTrend(multiplier=2),
            {
                "indicatorName": "supertrend",
                "parameters": {"period": 10, "multiplier": 2.0},
                "columns": {"supertrend": "key_supertrend", "direction": "key_direction"},
            },
        ),
        (
            ParabolicSAR(),
            {
                "indicatorName": "parabolic-sar",
                "parameters": {"acceleration": 0.02, "maxAcceleration": 0.2},
                "columns": {"psar": "key"},
            },
        ),
    ],
)
def test_indicator_manifest(indicator, expected):
    assert indicator.to_dict("key") == expected


def test_invalid_indicators():
    with pytest.raises(ValidationError, match="greater than 0"):
        RSI(period=0)
    with pytest.raises(ValidationError, match="must be smaller"):
        MACD(short_period=26, long_period=12)
    with pytest.raises(ValidationError, match="must be smaller"):
        AwesomeOscillator(short_period=34, long_period=5)
    with pytest.raises(ValidationError, match="SuperTrend multiplier must be greater than 0"):
        SuperTrend(multiplier=0)
    with pytest.raises(ValidationError, match="price_type"):
        SMA(period=5, price_type="median")
    with pytest.raises(ValidationError, match="at most 500 candles"):
        SMA(period=501)

    assert SMA(period=500).period == 500


@pytest.mark.parametrize(
    ("frequency", "minutes"),
    [
        (Every("5min"), 5),
        (Every(" 1H "), 60),
        (Every("2 hours"), 120),
        (Every(timedelta(hours=4)), 240),
        (Every(minutes=30), 30),
    ],
)
def test_every(frequency, minutes):
    assert frequency.minutes == minutes
    assert frequency == Every(timedelta(minutes=minutes))
    assert eval(repr(frequency)) == frequency


def test_interval_and_frequency_shorthand():
    config = Config(instruments={"pepe": PEPE}, lookback=1, interval=timedelta(minutes=15), frequency="15min")
    assert config.interval == timedelta(minutes=15)
    assert config.frequency == Every("15min")
    assert isinstance(config.frequency, Frequency)


@pytest.mark.parametrize(
    ("args", "kwargs", "message"),
    [
        (("7min",), {}, "must be one of"),
        ((timedelta(seconds=30),), {}, "must be one of"),
        (("1h30min",), {}, "must be a duration"),
        ((15,), {}, "or timedelta"),
        ((), {"hours": 1, "minutes": 30}, "not both"),
        (("1h",), {"minutes": 30}, "not both"),
        ((), {"minutes": 7.5}, "integer"),
    ],
)
def test_invalid_every(args, kwargs, message):
    with pytest.raises(ValidationError, match=message):
        Every(*args, **kwargs)
