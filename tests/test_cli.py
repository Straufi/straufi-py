import hashlib
import json
import tomllib
from typing import Any
from unittest.mock import Mock, create_autospec

import httpx
import pytest
from typer.testing import CliRunner

from straufi.cli import auth, http
from straufi.cli import client as api_client
from straufi.cli.client import StraufiClient
from straufi.cli.commands import (
    _common,
    account,
    init,
)
from straufi.cli.commands import (
    backtest as backtest_command,
)
from straufi.cli.commands import (
    build as build_command,
)
from straufi.cli.commands import (
    strategy as strategy_command,
)
from straufi.cli.main import app
from straufi.lib.errors import StraufiError

runner = CliRunner()
NOW = "2026-10-01T10:00:00Z"


def strategy(**overrides: Any) -> dict[str, Any]:
    defaults = {
        "id": "strategy-1",
        "displayName": "moon",
        "mode": "paper",
        "isActive": False,
        "baseBudget": {},
        "recurrenceDates": [],
        "instruments": [],
    }
    return {**defaults, **overrides}


def build(status: str = "available", **overrides: Any) -> dict[str, Any]:
    defaults = {"id": "build-1", "strategyId": "strategy-1", "status": status, "createdAt": NOW}
    return {**defaults, **overrides}


def backtest(**overrides: Any) -> dict[str, Any]:
    defaults = {
        "id": "backtest-1",
        "buildId": "build-1",
        "strategyId": "strategy-1",
        "startDate": "2025-01-01T00:00:00.000Z",
        "endDate": "2025-07-01T00:00:00.000Z",
        "recurrence": "RRULE:FREQ=HOURLY",
        "createdAt": NOW,
        "simulationsCount": 1,
        "instruments": [{"base": "BTC", "quote": "USDT", "broker": "binance"}],
    }
    return {**defaults, **overrides}


def simulation(status: str = "created", progress: float = 0, **overrides: Any) -> dict[str, Any]:
    defaults = {
        "id": "simulation-1",
        "backtestId": "backtest-1",
        "instruments": [{"base": "BTC", "quote": "USDT", "broker": "binance"}],
        "budget": {"binance": {"USDT": 10000}},
        "progress": progress,
        "status": status,
        "createdAt": NOW,
        "updatedAt": NOW,
    }
    return {**defaults, **overrides}


def usage(**overrides: Any) -> dict[str, Any]:
    defaults = {
        "plan": "FREE",
        "strategies": {
            "total": {"used": 0},
            "active": {"used": 0},
            "minFrequencyMinutes": 60,
        },
        "liveTrading": {
            "enabled": False,
            "budgetUsd": {},
        },
        "backtests": {
            "hours": {"used": 0},
            "minAgeDays": 0,
        },
        "builds": {
            "hourly": {"used": 0},
            "inProgress": {"used": 0},
            "maxUploadBytes": 10 * 1024 * 1024,
        },
    }
    return {**defaults, **overrides}


METRICS = {
    "portfolioValue": [
        {"date": "2025-01-01T00:00:00.000Z", "values": {"value": 10000}},
        {"date": "2025-07-01T00:00:00.000Z", "values": {"value": 11000}},
    ],
    "pnl": [
        {"date": "2025-02-01T10:00:00.000Z", "values": {"value": 1500}},
        {"date": "2025-03-01T10:00:00.000Z", "values": {"value": -500}},
    ],
    "fees": [{"date": "2025-01-01T10:00:00.000Z", "values": {"value": 25.75}}],
    "buyAndHold": [{"date": "2025-07-01T00:00:00.000Z", "values": {"value": 10500}}],
    "totalReturn": 0.1,
    "buyAndHoldReturn": 0.05,
    "cagr": 0.2122,
    "volatility": 0.3141,
    "sharpeRatio": 1.234,
    "maxDrawdown": 0.0812,
    "maxDrawdownDurationMs": 1.5 * 86_400_000,
    "timeInMarket": 0.62,
    "turnover": 3.5,
    "totalFees": 25.75,
    "averageTrade": 500,
    "profitFactor": 3,
    "instrumentPnl": [{"instrument": {"base": "BTC", "quote": "USDT", "broker": "binance"}, "pnl": 1000}],
}


def invoke(*args, **kwargs):
    return runner.invoke(app, [str(a) for a in args], **kwargs)


@pytest.fixture
def client(monkeypatch):
    """Stub StraufiClient returning canned responses."""
    stub = create_autospec(StraufiClient, instance=True)
    stub.create_strategy.return_value = strategy()
    stub.get_strategy.return_value = strategy()
    stub.list_builds.return_value = []
    stub.create_build.return_value = {"build": build("awaiting-upload"), "uploadUrl": "url", "uploadHeaders": {}}
    stub.commit_build.return_value = build("queued")
    stub.get_build.return_value = build()
    stub.create_backtest.return_value = backtest()
    stub.get_backtest.return_value = backtest()
    stub.cancel_backtest.return_value = backtest()
    stub.list_simulations.return_value = [simulation()]
    stub.get_usage.return_value = usage()

    for module in (api_client, account, backtest_command, build_command, init, strategy_command):
        if hasattr(module, "StraufiClient"):
            monkeypatch.setattr(module, "StraufiClient", lambda: stub)

    monkeypatch.setattr(build_command, "POLL_SECONDS", 0)
    monkeypatch.setattr(backtest_command, "POLL_SECONDS", 0)
    monkeypatch.setattr(http, "upload", Mock())
    return stub


@pytest.fixture(autouse=True)
def browser(monkeypatch):
    """Prevent opening a real browser."""
    fake = Mock(return_value=True)
    monkeypatch.setattr(_common.webbrowser, "open", fake)
    return fake


@pytest.fixture
def project(tmp_path, client):
    path = tmp_path / "moon"
    result = invoke("init", path, "--no-install")
    assert result.exit_code == 0, result.output
    return path


def test_init_scaffolds_project(tmp_path, client):
    target = tmp_path / "2 moon-shot"
    result = invoke("init", target, "--no-install", "--mode", "live")

    assert result.exit_code == 0, result.output
    client.create_strategy.assert_called_once_with("2 moon-shot", "live")
    assert "class Strategy2MoonShot(Strategy)" in (target / "strategy.py").read_text()
    assert tomllib.loads((target / "pyproject.toml").read_text())["tool"]["straufi"]["id"] == "strategy-1"
    assert (target / ".git").exists()


def test_build_upload_reuse_and_quota(project, client):
    result = invoke("build", "-p", project)
    assert result.exit_code == 0, result.output

    data = http.upload.call_args.args[2]  # pyright: ignore[reportFunctionMemberAccess]
    build_id, _, checksum, size, python = client.commit_build.call_args.args
    assert (build_id, checksum, size) == ("build-1", hashlib.sha256(data).hexdigest(), len(data))

    # Same sources reuse the existing build.
    client.reset_mock()
    client.list_builds.return_value = [build(id="old", uploadChecksum=checksum, pythonVersion=python)]
    result = invoke("build", "-p", project)
    assert "No changes since build old" in result.output
    client.create_build.assert_not_called()

    # Exhausted quota blocks upload.
    client.list_builds.return_value = []
    client.get_usage.return_value = usage(
        builds={
            "hourly": {"used": 20, "limit": 20, "resetsAt": NOW},
            "inProgress": {"used": 0, "limit": 2},
            "maxUploadBytes": 10 * 1024 * 1024,
        }
    )
    result = invoke("build", "-p", project)
    assert result.exit_code == 1 and "Hourly build limit reached" in result.output

    client.get_usage.return_value = usage(
        builds={
            "hourly": {"used": 1, "limit": 20},
            "inProgress": {"used": 2, "limit": 2},
            "maxUploadBytes": 10 * 1024 * 1024,
        }
    )
    result = invoke("build", "-p", project)
    assert result.exit_code == 1 and "Concurrent build limit reached" in result.output


def test_backtest_run_show_and_summary(project, client):
    client.list_builds.return_value = [build()]
    client.list_simulations.return_value = [simulation("completed", 1, metrics=METRICS)]

    result = invoke(
        "backtest",
        "-p",
        project,
        "--start",
        "2025-01-01",
        "--end",
        "2025-07-01",
        "--budget",
        "binance:USDT=10000",
        "--wait",
        "--json",
    )
    assert result.exit_code == 0, result.output
    output = json.loads(result.stdout)
    assert output["status"] == "completed" and output["simulations"][0]["metrics"] == METRICS

    summary = json.loads(invoke("backtest", "show", "backtest-1", "--summary", "--json").stdout)
    metrics = summary["simulations"][0]["metrics"]
    assert "portfolioValue" not in metrics
    assert metrics["finalValue"] == 11000 and metrics["trades"] == 2


def test_deploy_and_live_confirmation(project, client):
    client.get_strategy.return_value = strategy(mode="live")
    client.deploy.return_value = strategy(mode="live", activeBuildId="build-1")

    result = invoke("deploy", "-p", project, "--build", "build-1", "--json")
    assert result.exit_code == 1 and "--yes" in json.loads(result.stdout)["error"]["message"]

    result = invoke("deploy", "-p", project, "--build", "build-1", "--yes")
    assert result.exit_code == 0, result.output
    client.deploy.assert_called_once_with("strategy-1", "build-1", None)


def test_status_usage_and_instruments(project, client):
    client.list_executions.return_value = []
    status_out = json.loads(invoke("status", "-p", project, "--json").stdout)
    assert status_out["strategy"]["id"] == "strategy-1"

    client.get_usage.return_value = usage(
        plan="ESSENTIALS",
        strategies={
            "total": {"used": 3, "limit": 10},
            "active": {"used": 1, "limit": 5},
            "minFrequencyMinutes": 15,
        },
        liveTrading={
            "enabled": True,
            "budgetUsd": {"used": 1200.5, "limit": 5000},
        },
        backtests={
            "hours": {"used": 1200, "limit": 5000, "resetsAt": NOW},
            "minAgeDays": 7,
        },
        builds={
            "hourly": {"used": 3, "limit": 20},
            "inProgress": {"used": 1, "limit": 2},
            "maxUploadBytes": 10 * 1024 * 1024,
        },
    )
    usage_output = invoke("usage").output
    assert "Essentials" in usage_output
    assert "3 used, 7 left of 10" in usage_output
    assert "1 used, 4 left of 5" in usage_output
    assert "15 minutes" in usage_output
    assert "1,200.50 USD used, 3,799.50 USD left of 5,000 USD" in usage_output
    assert "1,200 used, 3,800 left of 5,000" in usage_output
    assert "7 days" in usage_output
    assert "3 used, 17 left of 20" in usage_output
    assert "1 used, 1 left of 2" in usage_output
    assert "10.0 MB" in usage_output

    client.get_usage.return_value = usage(plan="FREE")
    free_output = invoke("usage").output
    assert "Free" in free_output
    assert "disabled" in free_output
    assert "Live budget" not in free_output
    assert "1 hour" in free_output
    assert "none" in free_output

    client.list_instruments.return_value = [
        {"base": "ETH", "quote": "USDT", "broker": "binance"},
        {"base": "BTC", "quote": "USD", "broker": "kraken"},
    ]
    inst_out = json.loads(invoke("instruments", "--broker", "Binance", "--json").stdout)
    assert [i["base"] for i in inst_out["instruments"]] == ["ETH"]


def test_client_http_error_handling(monkeypatch):
    def mock_response(response: httpx.Response):
        transport = httpx.MockTransport(lambda _: response)
        monkeypatch.setattr(http, "_get_http_client", lambda: httpx.Client(transport=transport))
        monkeypatch.setenv("STRAUFI_TOKEN", "token")

    mock_response(httpx.Response(401, json={"message": "Expired"}))
    with pytest.raises(auth.SessionExpiredError):
        StraufiClient().list_builds("strategy-1")

    mock_response(httpx.Response(404, json={"message": "Not found"}))
    with pytest.raises(StraufiError, match="belongs to another account"):
        StraufiClient().get_strategy("strategy-1")

    mock_response(httpx.Response(502, text="<html>Bad gateway</html>"))
    with pytest.raises(http.GatewayError, match="HTTP 502"):
        StraufiClient().get_build("build-1")
