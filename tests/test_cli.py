import hashlib
import json
import re
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any
from unittest.mock import Mock, create_autospec

import httpx
import pytest
from typer.testing import CliRunner

import straufi.cli as cli
from straufi.cli import app, commands
from straufi.cli.api import api
from straufi.cli.api import client as api_client
from straufi.cli.api.client import StrategyMode, StraufiClient
from straufi.cli.auth import auth
from straufi.cli.commands import _common
from straufi.cli.commands import backtest as backtest_command
from straufi.cli.commands import build as build_command
from straufi.cli.local import environment, git

runner = CliRunner()
NOW = "2026-10-01T10:00:00Z"


def strategy(**overrides: Any) -> dict[str, Any]:
    defaults = {
        "id": "strategy-1",
        "userId": "user-1",
        "displayName": "moon",
        "mode": "paper",
        "isActive": False,
        "baseBudget": {},
        "recurrenceDates": [],
        "stopIfError": True,
        "maxExecutionDelay": 60,
        "createdAt": NOW,
        "updatedAt": NOW,
        "instruments": [],
    }
    return {**defaults, **overrides}


def build(status: str = "available", **overrides: Any) -> dict[str, Any]:
    defaults = {"id": "build-1", "userId": "user-1", "strategyId": "strategy-1", "status": status, "createdAt": NOW}
    return {**defaults, **overrides}


def execution(**overrides: Any) -> dict[str, Any]:
    defaults = {
        "id": "execution-1",
        "buildId": "build-1",
        "executionTime": NOW,
        "mode": "paper",
        "status": "succeeded",
        "createdAt": NOW,
    }
    return {**defaults, **overrides}


def backtest(**overrides: Any) -> dict[str, Any]:
    defaults = {
        "id": "backtest-1",
        "userId": "user-1",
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
        "userId": "user-1",
        "backtestId": "backtest-1",
        "instruments": [{"base": "BTC", "quote": "USDT", "broker": "binance"}],
        "budget": {"binance": {"USDT": 10000}},
        "progress": progress,
        "status": status,
        "createdAt": NOW,
        "updatedAt": NOW,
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
    "fees": [
        {"date": "2025-01-01T10:00:00.000Z", "values": {"value": 12.5}},
        {"date": "2025-02-01T10:00:00.000Z", "values": {"value": 13.25}},
    ],
    "buyAndHold": [
        {"date": "2025-01-01T00:00:00.000Z", "values": {"value": 10000}},
        {"date": "2025-07-01T00:00:00.000Z", "values": {"value": 10500}},
    ],
    "totalReturn": 0.1,
    "buyAndHoldReturn": 0.05,
    "cagr": 0.2122,
    "volatility": 0.3141,
    "sharpeRatio": 1.234,
    "sortinoRatio": 2.5,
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
    """The API, as a stub: the tests give it their answers, and check what the CLI asked for."""
    stub = create_autospec(StraufiClient, instance=True)
    stub.create_strategy.return_value = strategy()
    stub.get_strategy.return_value = strategy()
    stub.list_builds.return_value = []
    stub.create_build.return_value = {
        "build": build("awaiting-upload"),
        "uploadUrl": "url",
        "uploadHeaders": {},
        "uploadExpiresAt": NOW,
    }
    stub.commit_build.return_value = build("queued")
    stub.get_build.return_value = build()
    stub.create_backtest.return_value = backtest()
    stub.get_backtest.return_value = backtest()
    stub.cancel_backtest.return_value = backtest()
    stub.list_simulations.return_value = [simulation()]
    stub.get_usage.return_value = None
    # Each command imports the client on its own, so replace it wherever it's imported.
    for module in (api_client, *(getattr(commands, name) for name in commands.__all__)):
        if hasattr(module, "StraufiClient"):
            monkeypatch.setattr(module, "StraufiClient", lambda: stub)
    monkeypatch.setattr(build_command, "POLL_SECONDS", 0)
    monkeypatch.setattr(backtest_command, "POLL_SECONDS", 0)
    monkeypatch.setattr(api, "upload", Mock())
    return stub


@pytest.fixture(autouse=True)
def browser(monkeypatch):
    """Never open a real browser."""
    fake = Mock(return_value=True)
    monkeypatch.setattr(_common.webbrowser, "open", fake)
    return fake


@pytest.fixture
def project(tmp_path, client):
    path = tmp_path / "moon"
    result = invoke("init", path, "--no-install")
    assert result.exit_code == 0, result.output
    return path


@pytest.mark.parametrize("flag", ["-v", "--version"])
def test_version(flag):
    assert invoke(flag).output.startswith("straufi ")


@pytest.mark.parametrize("flag", ["-h", "--help"])
def test_help(flag):
    assert "Usage" in invoke(flag).output and "Usage" in invoke("build", flag).output


def test_init_creates_the_strategy_and_its_project(tmp_path, client):
    project = tmp_path / "2 moon-shot"
    result = invoke("init", project, "--no-install", "--mode", "live")
    assert result.exit_code == 0, result.output

    client.create_strategy.assert_called_once_with("2 moon-shot", "live")
    assert {p.name for p in project.iterdir()} == {
        "pyproject.toml",
        "README.md",
        "AGENTS.md",
        "strategy.py",
        ".gitignore",
        ".git",
    }
    assert "class Strategy2MoonShot(Strategy)" in (project / "strategy.py").read_text()
    assert tomllib.loads((project / "pyproject.toml").read_text())["tool"]["straufi"]["id"] == "strategy-1"
    assert invoke("init", project).exit_code == 1  # Not empty anymore


def test_init_commits_the_project_in_a_new_repository(tmp_path, client, monkeypatch):
    monkeypatch.setenv("STRAUFI_WEBAPP_URL", "https://app.test/")
    project = tmp_path / "moon"
    result = invoke("init", project, "--no-install")
    assert result.exit_code == 0, result.output
    assert "https://app.test/strategies/strategy-1" in result.output

    def git_output(*args):
        return subprocess.run(["git", *args], cwd=project, capture_output=True, text=True, check=True).stdout

    assert git_output("status", "--porcelain") == ""
    assert set(git_output("ls-files").split()) == {
        "pyproject.toml",
        "README.md",
        "AGENTS.md",
        "strategy.py",
        ".gitignore",
    }
    assert git_output("log", "--format=%s") == "Initial commit\n"


def test_init_without_git(tmp_path, client):
    project = tmp_path / "moon"
    result = invoke("init", project, "--no-install", "--no-git")
    assert result.exit_code == 0, result.output
    assert not (project / ".git").exists()


def test_init_does_not_nest_repositories(tmp_path, client):
    subprocess.run(["git", "init"], cwd=tmp_path, capture_output=True, check=True)
    project = tmp_path / "moon"
    result = invoke("init", project, "--no-install")
    assert result.exit_code == 0, result.output
    assert "already in a git repository" in result.output and not (project / ".git").exists()


def test_init_warns_when_it_cannot_commit(tmp_path, client, monkeypatch):
    def fail(*_):
        raise git.GitError("Author identity unknown")

    monkeypatch.setattr(git, "commit_all", fail)
    result = invoke("init", tmp_path / "moon", "--no-install")
    assert result.exit_code == 0, result.output
    assert "Author identity unknown" in result.output and (tmp_path / "moon" / ".git").exists()


def test_init_defaults_to_the_current_directory(tmp_path, client, monkeypatch):
    project = tmp_path / "moon"
    project.mkdir()
    monkeypatch.chdir(project)
    result = invoke("init", "--no-install")
    assert result.exit_code == 0, result.output

    client.create_strategy.assert_called_once_with("moon", "paper")
    assert (project / "strategy.py").exists()
    assert "Next steps" in result.output and "cd " not in result.output


def test_init_shows_how_to_go_in_the_project(tmp_path, client, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = invoke("init", "nested/moon", "--no-install")
    assert result.exit_code == 0, result.output
    assert f"cd {Path('nested/moon')}" in result.output


def test_init_needs_a_login_and_creates_nothing_without_it(tmp_path):
    project = tmp_path / "moon"
    result = invoke("init", project, "--no-install")
    assert result.exit_code == 1 and "straufi login" in result.output
    assert not project.exists()


def test_the_sample_strategy_trades_supported_instruments(project):
    """The platform refuses the others: see `allSupportedPairs` in the codebase."""
    assert 'Instrument("BTC", "USDT", "binance")' in (project / "strategy.py").read_text()


def test_project_without_strategy_points_to_init(project):
    pyproject = project / "pyproject.toml"
    pyproject.write_text(re.sub(r'id = ".*"', "", pyproject.read_text()))
    result = invoke("build", "-p", project, "--dry-run")
    assert result.exit_code == 1 and "straufi init" in result.output


def test_dry_run_shows_user_errors_without_our_frames(project):
    strategy = project / "strategy.py"
    source = strategy.read_text()
    assert "lookback=24," in source
    strategy.write_text(source.replace("lookback=24,", "lookback=1 / 0,"))
    result = invoke("build", "-p", project, "--dry-run")
    assert result.exit_code == 1
    assert "ZeroDivisionError" in result.output and "strategy.py" in result.output
    assert "straufi/cli" not in result.output


def test_dry_run_warns_about_secrets(project, client):
    (project / ".env").write_text("SECRET=1")
    (project / "private.pem").write_text("key")
    result = invoke("build", "-p", project, "--dry-run")
    assert result.exit_code == 0, result.output
    assert "strategy.py" in result.output and "  .env\n" not in result.output
    assert "private.pem" in result.output and "look like secrets" in result.output
    client.create_build.assert_not_called()


def test_dry_run_refuses_a_project_without_straufi(project):
    pyproject = project / "pyproject.toml"
    pyproject.write_text(pyproject.read_text().replace('"straufi>=', '"straufi-runner>='))
    result = invoke("build", "-p", project, "--dry-run")
    assert result.exit_code == 1 and "straufi is not in the dependencies" in result.output


def test_build_uploads_the_archive_it_declares(project, client):
    result = invoke("build", "-p", project)
    assert result.exit_code == 0, result.output
    assert "Built build-1" in result.output

    data = api.upload.call_args.args[2]  # pyright: ignore[reportFunctionMemberAccess]
    build_id, manifest, checksum, size, python = client.commit_build.call_args.args
    assert (build_id, checksum, size) == ("build-1", hashlib.sha256(data).hexdigest(), len(data))
    assert python == f"{sys.version_info[0]}.{sys.version_info[1]}"
    assert manifest["entrypoint"] == "strategy:Moon"


def test_build_reuses_the_build_of_the_same_sources(project, client):
    invoke("build", "-p", project)
    _, _, checksum, _, python = client.commit_build.call_args.args
    client.reset_mock()
    client.list_builds.return_value = [build(id="old", uploadChecksum=checksum, pythonVersion=python)]

    result = invoke("build", "-p", project)
    assert "Nothing changed since build old" in result.output
    client.create_build.assert_not_called()

    (project / "strategy.py").write_text((project / "strategy.py").read_text() + "\n# Changed\n")
    invoke("build", "-p", project)
    client.create_build.assert_called_once()


def test_build_shows_why_it_failed(project, client):
    client.get_build.return_value = build("failed", failureMessage="No such package")
    result = invoke("build", "-p", project)
    assert result.exit_code == 1 and "No such package" in result.output


def test_ctrl_c_cancels_the_build(project, client, monkeypatch):
    monkeypatch.setattr(build_command.time, "sleep", Mock(side_effect=KeyboardInterrupt))
    result = invoke("build", "-p", project)
    assert result.exit_code == 130
    client.cancel_build.assert_called_once_with("build-1")


@pytest.mark.parametrize(("command", "page"), [("backtest", "backtests/new"), ("deploy", "builds/deploy")])
def test_backtest_and_deploy_open_their_page(project, client, browser, monkeypatch, command, page):
    monkeypatch.setenv("STRAUFI_WEBAPP_URL", "https://app.test/")
    (project / "strategy.py").write_text("broken(")  # The code doesn't matter: nothing is built.
    client.reset_mock()

    result = invoke(command, "-p", project)
    assert result.exit_code == 0, result.output
    url = f"https://app.test/strategies/strategy-1/{page}"
    browser.assert_called_once_with(url)
    assert url in result.output
    assert client.mock_calls == []


def test_without_a_browser_the_page_is_shown(project, browser):
    browser.return_value = False
    result = invoke("deploy", "-p", project)
    assert result.exit_code == 0, result.output
    assert (
        "Open this page in your browser: https://app.straufi.com/strategies/strategy-1/builds/deploy" in result.output
    )


def test_status_shows_the_strategy_and_its_failures(project, client):
    instruments = [{"base": "BTC", "quote": "USDT", "broker": "binance"}]
    client.get_strategy.return_value = strategy(
        isActive=True, baseBudget={"binance": {"USDT": 1}}, instruments=instruments
    )
    client.list_executions.return_value = [execution(status="failed", failureReason="strategy-error")]
    result = invoke("status", "-p", project)
    assert result.exit_code == 0, result.output
    assert "BTC/USDT on binance" in result.output and "binance: 1 USDT" in result.output
    assert "strategy-error" in result.output


def test_status_shows_a_strategy_never_deployed(project, client):
    never_deployed = strategy()
    del never_deployed["mode"]
    client.get_strategy.return_value = never_deployed
    client.list_executions.return_value = []
    result = invoke("status", "-p", project)
    assert result.exit_code == 0, result.output
    assert "moon (not deployed)" in result.output


def respond(monkeypatch, *responses: httpx.Response | Exception) -> list[httpx.Request]:
    """Answers the requests at the transport level, so what's tested is what goes over the wire."""
    requests = []
    answers = iter(responses)

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(api, "_get_http_client", lambda: httpx.Client(transport=httpx.MockTransport(handler)))
    monkeypatch.setenv("STRAUFI_TOKEN", "token")
    return requests


def test_an_expired_login_says_so(monkeypatch):
    respond(monkeypatch, httpx.Response(401, json={"message": "Nope"}))
    with pytest.raises(auth.SessionExpiredError):
        StraufiClient().list_builds("strategy-1")


def test_an_unknown_strategy_says_so(monkeypatch):
    respond(monkeypatch, httpx.Response(404, json={"message": "Not found."}))
    with pytest.raises(cli.StraufiError, match="belongs to another account"):
        StraufiClient().get_strategy("strategy-1")


def test_api_errors_show_their_message(monkeypatch):
    respond(monkeypatch, httpx.Response(400, json={"message": "Cannot activate a strategy without instruments"}))
    with pytest.raises(api.GatewayError, match="without instruments"):
        StraufiClient().set_active("strategy-1", True)


def test_an_unreachable_gateway_says_so(monkeypatch):
    respond(monkeypatch, httpx.ConnectError("refused"))
    with pytest.raises(api.GatewayError, match="Could not reach Straufi"):
        StraufiClient().get_build("build-1")


def test_an_error_without_a_message_shows_its_status(monkeypatch):
    respond(monkeypatch, httpx.Response(502, text="<html>Bad gateway</html>"))
    with pytest.raises(api.GatewayError, match="HTTP 502"):
        StraufiClient().get_build("build-1")


def test_an_unexpected_response_says_so(monkeypatch):
    respond(monkeypatch, httpx.Response(200, text="<html>Hello</html>"))
    with pytest.raises(api.GatewayError, match="unexpected response"):
        StraufiClient().get_build("build-1")


def test_requests_carry_the_token_and_the_camel_case_body(monkeypatch):
    requests = respond(monkeypatch, httpx.Response(201, json=strategy()))
    StraufiClient().create_strategy("moon", StrategyMode.PAPER)

    request = requests[0]
    assert request.headers["authorization"] == "Bearer token"
    assert request.url.path == "/v1/strategies"
    assert json.loads(request.content) == {"displayName": "moon", "mode": "paper"}


def test_empty_query_values_are_left_out(monkeypatch):
    requests = respond(monkeypatch, httpx.Response(200, json={"builds": []}))
    StraufiClient().list_builds("strategy-1")
    assert dict(requests[0].url.params) == {"pageSize": "20"}


def test_uploads_send_the_file_and_its_headers(monkeypatch):
    requests = respond(monkeypatch, httpx.Response(200))
    api.upload("http://bucket/key?signature=1", {"x-amz-checksum-sha256": "abc"}, b"archive")

    request = requests[0]
    assert (request.method, request.content) == ("PUT", b"archive")
    assert request.headers["x-amz-checksum-sha256"] == "abc" and "authorization" not in request.headers


def test_a_refused_upload_says_so(monkeypatch):
    respond(monkeypatch, httpx.Response(403, text="<Error/>"))
    with pytest.raises(api.GatewayError, match="upload failed with HTTP 403"):
        api.upload("http://bucket/key", {}, b"archive")


@pytest.mark.parametrize(
    ("available", "expected"),
    [({"uv", "poetry"}, "uv"), ({"poetry"}, "poetry"), (set(), "pip")],
)
def test_package_manager_precedence(monkeypatch, available, expected):
    monkeypatch.setattr(environment.shutil, "which", lambda name: f"/bin/{name}" if name in available else None)
    monkeypatch.setattr(
        environment.subprocess, "run", lambda command, **_: subprocess.CompletedProcess(command, 0, "", "")
    )
    assert environment.detect_manager() == expected


def test_broken_package_managers_are_skipped(tmp_path, monkeypatch):
    broken = tmp_path / "uv"
    broken.write_text("#!/nonexistent/python\n")
    broken.chmod(0o755)
    failing = tmp_path / "poetry"
    failing.write_text("#!/bin/sh\nexit 1\n")
    failing.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    assert environment.detect_manager() == "pip"

    failing.write_text("#!/bin/sh\nexit 0\n")
    assert environment.detect_manager() == "poetry"


@pytest.mark.parametrize("manager", ["uv", "poetry", "pip"])
def test_init_creates_the_environment(tmp_path, monkeypatch, manager, client):
    commands = []

    def fake_run(command, **kwargs):
        commands.append(command)
        assert kwargs["cwd"] == tmp_path / "proj" and "VIRTUAL_ENV" not in kwargs["env"]
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setenv("VIRTUAL_ENV", "/some/other/venv")
    monkeypatch.setattr(environment, "detect_manager", lambda: manager)
    monkeypatch.setattr(environment.subprocess, "run", fake_run)
    result = invoke("init", tmp_path / "proj", "--no-git")
    assert result.exit_code == 0, result.output
    assert f"{environment.run_hint(manager)} backtest" in result.output

    pyproject = tomllib.loads((tmp_path / "proj" / "pyproject.toml").read_text())
    if manager == "uv":
        assert commands == [["uv", "sync"]]
    elif manager == "poetry":
        assert pyproject["tool"]["poetry"] == {"package-mode": False}
        assert commands[-1] == ["poetry", "install", "--with", "dev"]
    else:
        assert commands[0][1:] == ["-m", "venv", ".venv"]
        assert [c.split(">")[0] for c in commands[1][3:]] == ["install", "straufi", "pandas", "numpy", "ruff"]


def test_init_reports_install_failures(tmp_path, monkeypatch, client):
    monkeypatch.setattr(environment, "detect_manager", lambda: "uv")
    monkeypatch.setattr(
        environment.subprocess, "run", lambda command, **_: subprocess.CompletedProcess(command, 1, "", "no network")
    )
    result = invoke("init", tmp_path / "proj", "--no-git")
    assert result.exit_code == 1
    assert "no network" in result.output and (tmp_path / "proj" / "strategy.py").exists()


def run_backtest(project, *args):
    return invoke("backtest", "-p", project, "--start", "2025-01-01", "--end", "2025-07-01", *args)


def test_backtest_starts_on_the_last_build(project, client):
    client.list_builds.return_value = [build(id="old", createdAt="2026-01-01T00:00:00Z"), build(id="new")]
    result = run_backtest(project, "--budget", "Binance:usdt=10000,BTC=0.5", "--budget", "kraken:EUR=1e3")
    assert result.exit_code == 0, result.output

    build_id, start, end, budget = client.create_backtest.call_args.args
    assert build_id == "new"
    assert (start.isoformat(), end.isoformat()) == ("2025-01-01T00:00:00+00:00", "2025-07-01T00:00:00+00:00")
    assert budget == {"binance": {"USDT": 10000, "BTC": 0.5}, "kraken": {"EUR": 1000}}
    assert "Started backtest backtest-1 of build new" in result.output
    assert "straufi backtest show backtest-1" in result.output


def test_backtest_runs_the_build_it_is_given(project, client):
    result = run_backtest(project, "--budget", "binance:USDT=1", "--build", "build-1")
    assert result.exit_code == 0, result.output
    client.get_build.assert_called_once_with("build-1")
    client.list_builds.assert_not_called()

    client.get_build.return_value = build(strategyId="strategy-2")
    result = run_backtest(project, "--budget", "binance:USDT=1", "--build", "build-1")
    assert result.exit_code == 1 and "another strategy" in result.output


def test_backtest_needs_a_build(project, client):
    result = run_backtest(project, "--budget", "binance:USDT=1")
    assert result.exit_code == 1 and "straufi build" in result.output
    client.create_backtest.assert_not_called()


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["--start", "2025-01-01", "--budget", "binance:USDT=1"], "missing: --end"),
        (["--wait"], "missing: --start, --end, --budget"),
        (["--start", "2025-07-01", "--end", "2025-01-01", "--budget", "binance:USDT=1"], "must end after it starts"),
        (["--start", "yesterday", "--end", "2025-01-01", "--budget", "binance:USDT=1"], "Invalid --start"),
        (["--start", "2025-01-01", "--end", "2025-07-01", "--budget", "USDT=1"], "<broker>:<asset>=<amount>"),
        (["--start", "2025-01-01", "--end", "2025-07-01", "--budget", "binance:USDT=-1"], "<asset>=<amount>"),
        (["--start", "2025-01-01", "--end", "2025-07-01", "--budget", "binance:USDT=lots"], "<asset>=<amount>"),
    ],
)
def test_backtest_refuses_invalid_options(project, client, args, message):
    result = invoke("backtest", "-p", project, *args)
    assert result.exit_code == 1 and message in result.output
    client.create_backtest.assert_not_called()


def test_backtest_waits_and_shows_the_results(project, client):
    client.list_builds.return_value = [build()]
    completed = simulation("completed", 1, metrics=METRICS)
    client.list_simulations.side_effect = [[simulation()], [simulation("running", 0.5)], [completed]]
    client.get_backtest.return_value = backtest(finishedAt=NOW)

    result = run_backtest(project, "--budget", "binance:USDT=10000", "--wait")
    assert result.exit_code == 0, result.output
    assert client.list_simulations.call_count == 3
    assert "11,000.00 USD, from 10,000.00 USD" in result.output and "+1,000.00 USD" in result.output
    assert "+10.00%, +5.00% with buy and hold" in result.output and "+21.22%" in result.output
    assert "-8.12%" in result.output and "1.5 days" in result.output
    assert "2, 50% won" in result.output and "1.23" in result.output and "25.75 USD" in result.output
    assert "62%" in result.output and "3.50x" in result.output and "+500.00 USD" in result.output
    assert "BTC/USDT on binance" in result.output and "+1,000.00" in result.output
    assert "2025-02-01 10:00:00" in result.output and "-500.00" in result.output


def test_a_failed_backtest_fails_the_command_with_its_result(project, client):
    client.list_builds.return_value = [build()]
    failed = simulation("failed", 0.3, failureReason="strategy-error", failureMessage="ZeroDivisionError")
    client.list_simulations.return_value = [failed]

    result = run_backtest(project, "--budget", "binance:USDT=10000", "--wait", "--json")
    assert result.exit_code == 1
    output = json.loads(result.stdout)  # Only one JSON document
    assert output["status"] == "failed" and output["simulations"] == [failed]
    assert "Backtest backtest-1 failed: ZeroDivisionError" in result.stderr


def test_ctrl_c_cancels_the_backtest(project, client, monkeypatch):
    client.list_builds.return_value = [build()]
    monkeypatch.setattr(backtest_command.time, "sleep", Mock(side_effect=KeyboardInterrupt))
    result = run_backtest(project, "--budget", "binance:USDT=1", "--wait")
    assert result.exit_code == 130
    client.cancel_backtest.assert_called_once_with("backtest-1")


def test_backtest_json_has_only_json_on_stdout(project, client):
    client.list_builds.return_value = [build()]
    client.list_simulations.return_value = [simulation("completed", 1, metrics=METRICS)]
    result = run_backtest(project, "--budget", "binance:USDT=10000", "--wait", "--json")
    assert result.exit_code == 0, result.output

    output = json.loads(result.stdout)
    assert output["backtest"]["id"] == "backtest-1" and output["status"] == "completed"
    assert output["simulations"][0]["metrics"] == METRICS
    assert "Started backtest" in result.stderr


def test_backtest_list(project, client):
    client.list_backtests.return_value = [backtest(finishedAt=NOW), backtest(id="backtest-2")]
    result = invoke("backtest", "list", "-p", project, "--limit", "5")
    assert result.exit_code == 0, result.output
    client.list_backtests.assert_called_once_with("strategy-1", 5)
    assert "backtest-2" in result.output and "2025-01-01 →" in result.output
    assert "not yet" in result.output

    result = invoke("backtest", "list", "-p", project, "--json")
    assert [b["id"] for b in json.loads(result.stdout)["backtests"]] == ["backtest-1", "backtest-2"]


def test_backtest_list_of_a_status(project, client):
    client.list_backtests.return_value = [
        backtest(id="backtest-1"),
        backtest(id="backtest-2"),
        backtest(id="backtest-3", finishedAt=NOW),
    ]
    client.list_simulations.side_effect = lambda backtest_id: {
        "backtest-1": [simulation("running", 0.5)],
        "backtest-2": [simulation("created")],
        "backtest-3": [simulation("completed", 1)],
    }[backtest_id]
    result = invoke("backtest", "list", "-p", project, "--status", "running", "--json")
    assert result.exit_code == 0, result.output
    assert [b["id"] for b in json.loads(result.stdout)["backtests"]] == ["backtest-1"]
    # The finished one can't be running: its simulations aren't asked for
    assert [c.args[0] for c in client.list_simulations.call_args_list] == ["backtest-1", "backtest-2"]

    result = invoke("backtest", "list", "-p", project, "--status", "failed")
    assert "None of the last 20 backtests of the strategy is failed." in result.output


def test_backtest_wait_for_several(client):
    polls = {"backtest-1": 0, "backtest-2": 0}

    def simulations(backtest_id):
        polls[backtest_id] += 1
        if backtest_id == "backtest-1" and polls[backtest_id] < 3:
            return [simulation("running", 0.5)]
        return [simulation("completed", 1, metrics=METRICS)]

    client.list_simulations.side_effect = simulations
    client.get_backtest.side_effect = lambda backtest_id: backtest(id=backtest_id)
    result = invoke("backtest", "wait", "backtest-1", "backtest-2", "--summary", "--json")
    assert result.exit_code == 0, result.output
    assert polls == {"backtest-1": 3, "backtest-2": 1}  # A finished backtest isn't asked for again

    output = json.loads(result.stdout)["backtests"]
    assert [b["backtest"]["id"] for b in output] == ["backtest-1", "backtest-2"]
    assert all(b["status"] == "completed" and "portfolioValue" not in b["simulations"][0]["metrics"] for b in output)


def test_backtest_wait_fails_if_one_failed(client):
    client.list_simulations.side_effect = lambda backtest_id: {
        "backtest-1": [simulation("failed", 0.3, failureMessage="ZeroDivisionError")],
        "backtest-2": [simulation("completed", 1, metrics=METRICS)],
    }[backtest_id]
    client.get_backtest.side_effect = lambda backtest_id: backtest(id=backtest_id)
    result = invoke("backtest", "wait", "backtest-1", "backtest-2")
    assert result.exit_code == 1
    assert "Backtest backtest-1 failed: ZeroDivisionError" in result.output
    assert "backtest-2 completed" not in result.output  # Only the failed one is reported as an error
    assert "Trade closed" in result.output  # Both are still shown, with their trades


def test_ctrl_c_stops_waiting_without_canceling(client, monkeypatch):
    client.list_simulations.return_value = [simulation("running", 0.5)]
    monkeypatch.setattr(backtest_command.time, "sleep", Mock(side_effect=KeyboardInterrupt))
    result = invoke("backtest", "wait", "backtest-1")
    assert result.exit_code == 130
    assert "the backtests keep running" in result.output
    client.cancel_backtest.assert_not_called()


def test_backtest_show(client):
    client.list_simulations.return_value = [simulation("running", 0.42)]
    result = invoke("backtest", "show", "backtest-1")
    assert result.exit_code == 0, result.output
    client.get_backtest.assert_called_once_with("backtest-1")
    assert "running, 42% done" in result.output and "BTC/USDT on binance" in result.output
    assert "binance: 10000 USDT" in result.output

    output = json.loads(invoke("backtest", "show", "backtest-1", "--json").stdout)
    assert output["status"] == "running"


def test_backtest_show_summary_leaves_out_the_time_series(client):
    client.list_simulations.return_value = [simulation("completed", 1, metrics=METRICS)]
    result = invoke("backtest", "show", "backtest-1", "--summary", "--json")
    assert result.exit_code == 0, result.output

    metrics = json.loads(result.stdout)["simulations"][0]["metrics"]
    assert not {"portfolioValue", "buyAndHold", "pnl", "fees"} & metrics.keys()
    assert metrics["totalReturn"] == 0.1 and metrics["instrumentPnl"] == METRICS["instrumentPnl"]
    figures = {key: metrics[key] for key in ("startValue", "finalValue", "trades", "tradesWon")}
    assert figures == {"startValue": 10000, "finalValue": 11000, "trades": 2, "tradesWon": 1}

    result = invoke("backtest", "show", "backtest-1", "--summary")
    assert "Sharpe ratio" in result.output and "Trade closed" not in result.output


def test_backtest_logs_show_the_simulated_times(client):
    client.list_simulation_logs.return_value = iter(
        [
            {"ts": "2025-01-01T10:00:00.000Z", "source": "stdout", "message": "BTC: close=1\n", "truncated": False},
            {"ts": "2025-01-01T11:00:00.000Z", "source": "stderr", "message": "Traceback", "truncated": False},
        ]
    )
    result = invoke("backtest", "logs", "backtest-1")
    assert result.exit_code == 0, result.output
    assert "2025-01-01 10:00:00 BTC: close=1\n" in result.output
    assert "2025-01-01 11:00:00 stderr Traceback" in result.output


def test_backtest_logs_of_a_source(client):
    client.list_simulation_logs.return_value = iter(
        [
            {"ts": "2025-01-01T10:00:00.000Z", "source": "stdout", "message": "printed", "truncated": False},
            {"ts": "2025-01-01T11:00:00.000Z", "source": "runner", "message": "tick skipped", "truncated": False},
        ]
    )
    result = invoke("backtest", "logs", "backtest-1", "--source", "stdout", "--json")
    assert result.exit_code == 0, result.output
    logs = json.loads(result.stdout)["logs"]
    assert [log["message"] for log in logs] == ["printed"] and logs[0]["simulationId"] == "simulation-1"


def test_backtest_cancel(client):
    result = invoke("backtest", "cancel", "backtest-1")
    assert result.exit_code == 0, result.output
    client.cancel_backtest.assert_called_once_with("backtest-1")


USAGE = {
    "backtestHours": {"used": 1200, "limit": 5000, "resetsAt": "2026-11-01T00:00:00Z"},
    "builds": {"used": 3, "limit": 20, "resetsAt": "2026-10-01T10:20:00Z"},
}


def test_usage(client):
    client.get_usage.return_value = USAGE
    result = invoke("usage")
    assert result.exit_code == 0, result.output
    assert re.search(r"Backtest hours\s+1,200 used, 3,800 left of 5,000, resets at 2026-11-01", result.output)
    assert re.search(r"Builds this hour\s+3 used, 17 left of 20 *\n", result.output)  # Not when the next one frees up
    assert json.loads(invoke("usage", "--json").stdout) == {"usage": USAGE}

    client.get_usage.return_value = {"backtestHours": {"used": 7}, "builds": {"used": 20, "limit": 20}}
    result = invoke("usage")
    assert "7 used, unlimited" in result.output and "20 used, 0 left of 20" in result.output


def test_usage_not_reported_yet(client):
    client.get_usage.return_value = None
    result = invoke("usage")
    assert result.exit_code == 1 and "doesn't report your usage yet" in result.output


def test_usage_of_an_api_without_it(monkeypatch):
    respond(monkeypatch, httpx.Response(404, json={"message": "Cannot GET /v1/usage"}))
    assert StraufiClient().get_usage() is None


def test_build_refuses_to_upload_without_builds_left(project, client):
    client.get_usage.return_value = {**USAGE, "builds": {"used": 20, "limit": 20, "resetsAt": NOW}}
    result = invoke("build", "-p", project)
    assert result.exit_code == 1
    assert "You used all your 20 builds of the hour: the next one frees up at" in result.output
    client.create_build.assert_not_called()


def test_build_goes_on_when_usage_is_unavailable(project, client):
    client.get_usage.side_effect = api.GatewayError("Straufi answered with HTTP 500", status=500)
    result = invoke("build", "-p", project)
    assert result.exit_code == 0, result.output
    client.create_build.assert_called_once()


def test_deploy_the_last_build(project, client, browser):
    client.list_builds.return_value = [build(id="old", createdAt="2026-01-01T00:00:00Z"), build(id="new")]
    client.deploy.return_value = strategy(isActive=True, activeBuildId="new")
    result = invoke("deploy", "-p", project, "--budget", "binance:USDT=100", "--json")
    assert result.exit_code == 0, result.output
    client.deploy.assert_called_once_with("strategy-1", "new", {"binance": {"USDT": 100}})
    assert json.loads(result.stdout)["strategy"]["activeBuildId"] == "new"
    browser.assert_not_called()


def test_deploy_the_build_it_is_given(project, client):
    result = invoke("deploy", "-p", project, "--build", "build-1")
    assert result.exit_code == 0, result.output
    client.get_build.assert_called_once_with("build-1")
    client.list_builds.assert_not_called()
    client.deploy.assert_called_once_with("strategy-1", "build-1", None)


def test_deploying_real_money_needs_a_yes(project, client):
    client.get_strategy.return_value = strategy(mode="live")
    client.deploy.return_value = strategy(mode="live")
    result = invoke("deploy", "-p", project, "--build", "build-1", "--json")
    assert result.exit_code == 1 and "--yes" in json.loads(result.stdout)["error"]["message"]
    client.deploy.assert_not_called()

    result = invoke("deploy", "-p", project, "--build", "build-1", "--yes")
    assert result.exit_code == 0, result.output
    client.deploy.assert_called_once_with("strategy-1", "build-1", None)


def test_instruments_of_a_broker(client):
    client.list_instruments.return_value = [
        {"base": "ETH", "quote": "USDT", "broker": "binance"},
        {"base": "BTC", "quote": "USD", "broker": "kraken"},
        {"base": "BTC", "quote": "USDT", "broker": "binance"},
    ]
    result = invoke("instruments", "--broker", "Binance", "--json")
    assert result.exit_code == 0, result.output
    assert [i["base"] for i in json.loads(result.stdout)["instruments"]] == ["BTC", "ETH"]

    result = invoke("instruments", "--broker", "nasdaq")
    assert "brokers are: binance, kraken" in result.output


def test_instruments_dont_need_a_login(monkeypatch):
    requests = respond(monkeypatch, httpx.Response(200, json={"instruments": []}))
    monkeypatch.delenv("STRAUFI_TOKEN")
    assert StraufiClient().list_instruments() == []
    assert "authorization" not in requests[0].headers


def test_simulation_logs_read_every_page(monkeypatch):
    log = {"ts": NOW, "source": "stdout", "message": "hi", "truncated": False}
    requests = respond(
        monkeypatch,
        httpx.Response(200, json={"executionLogs": [log], "nextPageToken": "next"}),
        httpx.Response(200, json={"executionLogs": [log]}),
    )
    assert len(list(StraufiClient().list_simulation_logs("simulation-1"))) == 2
    assert [r.url.params.get("pageToken") for r in requests] == [None, "next"]


def test_backtests_send_utc_dates(monkeypatch):
    requests = respond(monkeypatch, httpx.Response(201, json=backtest()))
    start = _common.parse_date("2025-01-01", "--start")
    end = _common.parse_date("2025-07-01T02:00+02:00", "--end")
    StraufiClient().create_backtest("build-1", start, end, {"binance": {"USDT": 1}})
    body = json.loads(requests[0].content)
    assert (body["startDate"], body["endDate"]) == ("2025-01-01T00:00:00Z", "2025-07-01T00:00:00Z")


def test_errors_are_json_with_json(tmp_path):
    result = invoke("status", "-p", tmp_path, "--json")
    assert result.exit_code == 1
    assert "message" in json.loads(result.stdout)["error"]


def test_json_of_status_and_dry_run(project, client):
    client.list_executions.return_value = [execution()]
    output = json.loads(invoke("status", "-p", project, "--json").stdout)
    assert output["strategy"]["id"] == "strategy-1" and output["executions"][0]["id"] == "execution-1"

    output = json.loads(invoke("build", "-p", project, "--dry-run", "--json").stdout)
    assert "strategy.py" in output["files"] and output["build"] is None


def test_json_mode_does_not_leak_into_the_next_command(project, client):
    invoke("status", "-p", project, "--json")
    result = invoke("status", "-p", project)
    assert result.exit_code == 0 and not result.stdout.startswith("{")


def test_browser_pages_with_json(project, browser):
    output = json.loads(invoke("backtest", "-p", project, "--json").stdout)
    assert output == {"url": "https://app.straufi.com/strategies/strategy-1/backtests/new", "opened": True}
