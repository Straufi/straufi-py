import time
from collections.abc import Collection
from pathlib import Path
from typing import Annotated, Any

import typer

from straufi.cli import http, ui
from straufi.cli.client import StraufiClient
from straufi.cli.commands._common import get_build, open_webapp, parse_budget, parse_date
from straufi.cli.local import project
from straufi.cli.models import Backtest, InstrumentInfo, Metrics, Simulation, SimulationStatus
from straufi.cli.options import BudgetOption, JsonOption, ProjectOption, SummaryOption
from straufi.lib.errors import StraufiError

POLL_SECONDS = 3.0

_METRIC_SERIES = ("portfolioValue", "buyAndHold", "pnl", "fees")
"""Large per-tick metric series omitted in --summary output."""

app = typer.Typer(no_args_is_help=False)


@app.callback(invoke_without_command=True)
def run(
    ctx: typer.Context,
    path: ProjectOption = Path("."),
    start: Annotated[
        str | None, typer.Option(metavar="DATE", help="Backtest start date in UTC, e.g. 2025-01-01.")
    ] = None,
    end: Annotated[str | None, typer.Option(metavar="DATE", help="Backtest end date in UTC, e.g. 2025-07-01.")] = None,
    budget: BudgetOption = None,
    build_id: Annotated[
        str | None, typer.Option("--build", metavar="ID", help="Build ID to test (defaults to latest).")
    ] = None,
    wait: Annotated[
        bool, typer.Option(help="Wait for completion and show results. Ctrl+C cancels the backtest.")
    ] = False,
    json_output: JsonOption = False,
) -> None:
    """Run a backtest on historical data, or open the backtest page in your browser if no options are passed."""
    if ctx.invoked_subcommand is not None:
        return

    found = project.find_project(path)
    budget_list = budget or []

    if start is None and end is None and not budget_list and build_id is None and not wait:
        open_webapp(found, "backtests/new")
        return

    missing = [option for option, value in (("--start", start), ("--end", end), ("--budget", budget_list)) if not value]
    if missing or start is None or end is None:
        raise StraufiError(
            f"Missing required options: {', '.join(missing)}. "
            "Pass --start, --end, and --budget, or run `straufi backtest` with no options to open the web page."
        )

    start_date = parse_date(start, "--start")
    end_date = parse_date(end, "--end")
    if start_date >= end_date:
        raise StraufiError("--end must be after --start.")

    parsed_budget = parse_budget(budget_list)
    client = StraufiClient()

    with ui.spinner("Starting backtest"):
        build = get_build(client, found, build_id)
        backtest = client.create_backtest(build["id"], start_date, end_date, parsed_budget)

    ui.success(
        f"Started backtest {backtest['id']} on build {build['id']} "
        f"({ui.format_time(backtest['startDate'])} to {ui.format_time(backtest['endDate'])})"
    )

    if not wait:
        ui.info(f"View at {_webapp_url(backtest)} or run `straufi backtest show {backtest['id']}`")
        ui.result(_build_json_result(backtest, client.list_simulations(backtest["id"])))
        return

    backtest, simulations = _wait_and_cancel_on_interrupt(client, backtest)
    _render_backtest(backtest, simulations)
    ui.result(_build_json_result(backtest, simulations))

    if (status := get_status(simulations)) != SimulationStatus.COMPLETED:
        ui.error(f"Backtest {backtest['id']} {status}{_format_failure(simulations)}")
        raise typer.Exit(1)


@app.command("list")
def list_backtests(
    path: ProjectOption = Path("."),
    limit: Annotated[int, typer.Option(min=1, max=100, help="Maximum number of recent backtests to fetch.")] = 20,
    status: Annotated[SimulationStatus | None, typer.Option(help="Filter by simulation status.")] = None,
    json_output: JsonOption = False,
) -> None:
    """List recent backtests."""
    found = project.find_project(path)
    client = StraufiClient()
    backtests = client.list_backtests(found.strategy_id, limit)

    statuses: dict[str, SimulationStatus] = {}
    if status is not None:
        # Status lives on simulations, so only fetch simulations for backtests matching the finished state.
        for backtest in backtests:
            if ("finishedAt" in backtest) == status.is_finished:
                statuses[backtest["id"]] = get_status(client.list_simulations(backtest["id"]))

        backtests = [backtest for backtest in backtests if statuses.get(backtest["id"]) == status]

    if not backtests:
        if status is None:
            ui.info("No backtests found. Run `straufi backtest` to start one.")
        else:
            ui.info(f"No {status} backtests found in the last {limit} runs.")
    else:
        columns = ["Backtest", "Period", "Finished"]
        if status:
            columns.append("Status")

        rows = []
        for backtest in backtests:
            finished_at = backtest.get("finishedAt")
            row = [
                backtest["id"],
                f"{_format_date(backtest['startDate'])} → {_format_date(backtest['endDate'])}",
                ui.format_time(finished_at) if finished_at else "not yet",
            ]
            if status:
                row.append(str(statuses[backtest["id"]]))
            rows.append(row)

        ui.table(columns, rows)

    ui.result({"backtests": backtests})


@app.command("show")
def show(
    backtest_id: Annotated[str, typer.Argument(help="Backtest ID.")],
    summary: SummaryOption = False,
    json_output: JsonOption = False,
) -> None:
    """Show status, metrics, and trades for a backtest."""
    client = StraufiClient()
    backtest = client.get_backtest(backtest_id)
    simulations = client.list_simulations(backtest_id)

    _render_backtest(backtest, simulations, include_trades=not summary)
    ui.result(_build_json_result(backtest, simulations, summary))


@app.command("wait")
def wait(
    backtest_ids: Annotated[
        list[str],
        typer.Argument(help="Backtest IDs to wait for.", show_default=False),
    ],
    summary: SummaryOption = False,
    json_output: JsonOption = False,
) -> None:
    """Wait for backtests to finish and display results. Exits non-zero if any fails.

    Ctrl+C stops waiting without canceling the running backtests.
    """
    client = StraufiClient()

    try:
        results = _poll_until_finished(client, backtest_ids)
    except KeyboardInterrupt:
        ui.warning("Stopped waiting. Backtests are still running; use `straufi backtest cancel <id>` to stop one.")
        raise typer.Exit(130) from None

    shown = []
    failed = []

    for backtest_id in backtest_ids:
        backtest = client.get_backtest(backtest_id)
        simulations = results[backtest_id]

        if len(backtest_ids) > 1:
            ui.info("")

        _render_backtest(backtest, simulations, include_trades=not summary)
        shown.append(_build_json_result(backtest, simulations, summary))

        if (status := get_status(simulations)) != SimulationStatus.COMPLETED:
            failed.append(f"Backtest {backtest_id} {status}{_format_failure(simulations)}")

    ui.result({"backtests": shown})

    for message in failed:
        ui.error(message)

    if failed:
        raise typer.Exit(1)


@app.command("logs")
def logs(
    backtest_id: Annotated[str, typer.Argument(help="Backtest ID.")],
    source: Annotated[
        list[str] | None,
        typer.Option("--source", help="Filter logs by source (stdout, stderr, or runner). Repeatable."),
    ] = None,
    json_output: JsonOption = False,
) -> None:
    """Show strategy logs from a backtest with simulated timestamps."""
    sources: Collection[str] = set(source or ())
    client = StraufiClient()
    simulations = sorted(client.list_simulations(backtest_id), key=lambda sim: sim["createdAt"])
    shown: list[dict[str, Any]] = []

    for simulation in simulations:
        if len(simulations) > 1:
            ui.info(f"Simulation {simulation['id']} ({ui.format_budget(simulation['budget'])}):")

        for entry in client.list_simulation_logs(simulation["id"]):
            if sources and entry["source"] not in sources:
                continue

            ui.log(ui.format_utc(entry["ts"]), entry["source"], entry["message"])
            shown.append({"simulationId": simulation["id"], **entry})

    if not shown:
        suffix = f" for {', '.join(sources)}." if sources else "."
        ui.info(f"No logs found{suffix}")

    ui.result({"logs": shown})


@app.command("cancel")
def cancel(
    backtest_id: Annotated[str, typer.Argument(help="Backtest ID.")],
    json_output: JsonOption = False,
) -> None:
    """Cancel a running backtest."""
    client = StraufiClient()
    backtest = client.cancel_backtest(backtest_id)
    simulations = client.list_simulations(backtest_id)

    ui.success(f"Canceled backtest {backtest_id}")
    ui.result(_build_json_result(backtest, simulations))


def _wait_and_cancel_on_interrupt(client: StraufiClient, backtest: Backtest) -> tuple[Backtest, list[Simulation]]:
    try:
        simulations = _poll_until_finished(client, [backtest["id"]])[backtest["id"]]
    except KeyboardInterrupt:
        client.cancel_backtest(backtest["id"])
        ui.warning(f"Canceled backtest {backtest['id']}")
        raise typer.Exit(130) from None

    return client.get_backtest(backtest["id"]), simulations


def _poll_until_finished(client: StraufiClient, backtest_ids: list[str]) -> dict[str, list[Simulation]]:
    """Poll backtests until all finish and return their simulations."""
    started = time.monotonic()
    results: dict[str, list[Simulation]] = {}
    pending = list(backtest_ids)

    with ui.spinner("Waiting for a simulator") as update:
        while True:
            for backtest_id in pending:
                results[backtest_id] = client.list_simulations(backtest_id)

            pending = [backtest_id for backtest_id in pending if not _is_finished(results[backtest_id])]
            if not pending:
                break

            elapsed = ui.format_duration(time.monotonic() - started)
            all_simulations = [sim for sims in results.values() for sim in sims]

            if get_status(all_simulations) == SimulationStatus.CREATED:
                update(f"Waiting for a simulator ({elapsed})")
            else:
                done_count = len(backtest_ids) - len(pending)
                suffix = "" if len(backtest_ids) == 1 else f", {done_count} finished"
                update(f"Backtesting{suffix}, {_average_progress(all_simulations):.0%} done ({elapsed})")

            time.sleep(POLL_SECONDS)

    label = "Backtest" if len(backtest_ids) == 1 else f"{len(backtest_ids)} backtests"
    ui.success(f"{label} finished in {ui.format_duration(time.monotonic() - started)}")
    return results


def get_status(simulations: list[Simulation]) -> SimulationStatus:
    """Derive an aggregate status across simulations, preferring active or error states."""
    statuses = {simulation["status"] for simulation in simulations}

    for status in (SimulationStatus.RUNNING, SimulationStatus.CREATED):
        if status in statuses:
            return status

    for status in (SimulationStatus.FAILED, SimulationStatus.CANCELED):
        if status in statuses:
            return status

    return SimulationStatus.COMPLETED if statuses else SimulationStatus.CREATED


def _is_finished(simulations: list[Simulation]) -> bool:
    return bool(simulations) and all(SimulationStatus(s["status"]).is_finished for s in simulations)


def _average_progress(simulations: list[Simulation]) -> float:
    return sum(simulation["progress"] for simulation in simulations) / max(1, len(simulations))


def _format_failure(simulations: list[Simulation]) -> str:
    for simulation in simulations:
        if reason := simulation.get("failureMessage") or simulation.get("failureReason"):
            return f": {reason}"
    return ""


def _build_json_result(backtest: Backtest, simulations: list[Simulation], summary: bool = False) -> dict[str, Any]:
    output_simulations = [_summarize_simulation(sim) for sim in simulations] if summary else simulations
    return {"backtest": backtest, "status": get_status(simulations), "simulations": output_simulations}


def _summarize_simulation(simulation: Simulation) -> Any:
    """Replace raw metric time series with summary figures."""
    metrics = simulation.get("metrics")
    if not metrics:
        return simulation

    values = [point["values"]["value"] for point in metrics["portfolioValue"]]
    trades = [point["values"]["value"] for point in metrics["pnl"]]

    figures = {
        "startValue": values[0] if values else None,
        "finalValue": values[-1] if values else None,
        "trades": len(trades),
        "tradesWon": sum(1 for pnl in trades if pnl > 0),
    }
    kept = {key: value for key, value in metrics.items() if key not in _METRIC_SERIES}
    return {**simulation, "metrics": {**kept, **figures}}


def _webapp_url(backtest: Backtest) -> str:
    return f"{http.get_webapp_url()}/strategies/{backtest['strategyId']}/backtests/{backtest['id']}"


def _format_instrument(info: InstrumentInfo) -> str:
    return f"{info['base']}/{info['quote']} on {info['broker']}"


def _format_date(value: str) -> str:
    return ui.format_utc(value).split(" ")[0]


def _format_percent(fraction: float | None) -> str:
    """Format a fraction as a percentage, switching to scientific notation past 1,000,000%."""
    if fraction is None:
        return "-"
    return f"{fraction:+.2%}" if abs(fraction) < 1e4 else f"{fraction * 100:+.2e}%"


def _format_ratio(value: float | None) -> str:
    return "-" if value is None else f"{value:.2f}"


def _format_duration_ms(ms: float) -> str:
    for unit, unit_ms in (("day", 86_400_000), ("hour", 3_600_000)):
        if ms >= unit_ms:
            count = ms / unit_ms
            return f"{count:g} {unit}" if count == 1 else f"{count:.3g} {unit}s"
    return f"{ms / 60_000:.3g} minutes"


def _format_metrics(metrics: Metrics) -> dict[str, str]:
    """Format summary metrics for display."""
    trades = [trade["values"]["value"] for trade in metrics["pnl"]]
    wins = sum(1 for pnl in trades if pnl > 0)
    rows: dict[str, str] = {}

    if values := [point["values"]["value"] for point in metrics["portfolioValue"]]:
        rows["Final value"] = f"{values[-1]:,.2f} USD, from {values[0]:,.2f} USD"

    rows["Return"] = (
        f"{_format_percent(metrics['totalReturn'])}, {_format_percent(metrics['buyAndHoldReturn'])} with buy and hold"
    )
    rows["CAGR"] = _format_percent(metrics.get("cagr"))
    rows["Volatility"] = f"{metrics['volatility']:.2%}"
    rows["Sharpe ratio"] = _format_ratio(metrics["sharpeRatio"])
    rows["Sortino ratio"] = _format_ratio(metrics.get("sortinoRatio"))
    rows["Calmar ratio"] = _format_ratio(metrics.get("calmarRatio"))

    drawdown = f"{-metrics['maxDrawdown']:.2%}"
    if duration := metrics["maxDrawdownDurationMs"]:
        drawdown += f", longest one lasted {_format_duration_ms(duration)}"
    rows["Max drawdown"] = drawdown

    rows["Time in market"] = f"{metrics['timeInMarket']:.0%}"
    rows["Turnover"] = f"{metrics['turnover']:.2f}x"
    rows["PnL"] = f"{sum(trades):+,.2f} USD"
    rows["Fees"] = f"{metrics['totalFees']:,.2f} USD"
    rows["Trades"] = f"{len(trades)}, {wins / len(trades):.0%} won" if trades else "0"

    average = metrics.get("averageTrade")
    rows["Average trade"] = "-" if average is None else f"{average:+,.2f} USD"
    rows["Profit factor"] = _format_ratio(metrics.get("profitFactor"))

    return rows


def _render_backtest(backtest: Backtest, simulations: list[Simulation], include_trades: bool = True) -> None:
    status = get_status(simulations)
    instruments = [_format_instrument(info) for info in backtest["instruments"]]
    status_text = f"{status}, {_average_progress(simulations):.0%} done" if not status.is_finished else status

    ui.details(
        {
            "Backtest": backtest["id"],
            "Build": backtest["buildId"],
            "Period": f"{ui.format_utc(backtest['startDate'])} → {ui.format_utc(backtest['endDate'])} UTC",
            "Instruments": ", ".join(instruments) or "-",
            "Status": status_text,
            "Created": ui.format_time(backtest["createdAt"]),
            "Finished": ui.format_time(backtest.get("finishedAt")),
        }
    )

    for simulation in simulations:
        _render_simulation(simulation, multi=len(simulations) > 1, include_trades=include_trades)


def _render_simulation(simulation: Simulation, *, multi: bool, include_trades: bool) -> None:
    ui.info("")
    rows: dict[str, str] = {}

    if multi:
        rows["Simulation"] = simulation["id"]
        rows["Status"] = simulation["status"]

    rows["Budget"] = ui.format_budget(simulation["budget"])

    if reason := simulation.get("failureReason"):
        message = simulation.get("failureMessage")
        rows["Failure"] = f"{reason}: {message}" if message else reason

    metrics = simulation.get("metrics")
    if metrics:
        rows.update(_format_metrics(metrics))

    ui.details(rows)

    if metrics and metrics["instrumentPnl"]:
        ui.info("")
        ui.table(
            ["Instrument", "PnL (USD)"],
            [[_format_instrument(item["instrument"]), f"{item['pnl']:+,.2f}"] for item in metrics["instrumentPnl"]],
            ids=False,
        )

    if include_trades and metrics and metrics["pnl"]:
        ui.info("")
        ui.table(
            ["Trade closed", "PnL (USD)"],
            [[ui.format_utc(trade["date"]), f"{trade['values']['value']:+,.2f}"] for trade in metrics["pnl"]],
            ids=False,
        )
