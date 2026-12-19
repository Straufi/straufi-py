import time
from collections.abc import Collection
from pathlib import Path
from typing import Any

import typer

from ...lib.errors import StraufiError
from .. import ui
from ..api import StraufiClient, get_webapp_url
from ..local import project
from ..models import Backtest, Metrics, Simulation, SimulationStatus
from ._common import get_build, open_webapp, parse_budget, parse_date

POLL_SECONDS = 3.0


def run(
    path: Path,
    start: str | None,
    end: str | None,
    budget: list[str],
    build_id: str | None,
    wait: bool,
) -> None:
    """Starts a backtest with these options, or opens the page to start one when there are none."""
    found = project.find_project(path)
    if start is None and end is None and not budget and build_id is None and not wait:
        open_webapp(found, "backtests/new")
        return

    missing = [option for option, value in (("--start", start), ("--end", end), ("--budget", budget)) if not value]
    if missing or start is None or end is None:
        raise StraufiError(
            f"Give --start, --end and --budget to run a backtest from here (missing: {', '.join(missing)}). "
            "Without any option, `straufi backtest` opens the page to start one in your browser."
        )
    start_date, end_date = parse_date(start, "--start"), parse_date(end, "--end")
    if start_date >= end_date:
        raise StraufiError("The backtest must end after it starts: --end must be after --start.")
    parsed_budget = parse_budget(budget)

    client = StraufiClient()
    with ui.spinner("Starting the backtest"):
        build = get_build(client, found, build_id)
        backtest = client.create_backtest(build["id"], start_date, end_date, parsed_budget)
    ui.success(
        f"Started backtest {backtest['id']} of build {build['id']}, "
        f"from {ui.format_time(backtest['startDate'])} to {ui.format_time(backtest['endDate'])}"
    )

    if not wait:
        ui.info(f"See it on {_webapp_url(backtest)}, or with `straufi backtest show {backtest['id']}`")
        ui.result(_result(backtest, client.list_simulations(backtest["id"])))
        return

    backtest, simulations = _wait(client, backtest)
    _show(backtest, simulations)
    ui.result(_result(backtest, simulations))
    if (status := get_status(simulations)) != SimulationStatus.COMPLETED:
        ui.error(f"Backtest {backtest['id']} {status}{_failure(simulations)}")
        raise typer.Exit(1)


def _wait(client: StraufiClient, backtest: Backtest) -> tuple[Backtest, list[Simulation]]:
    try:
        simulations = _wait_for(client, [backtest["id"]])[backtest["id"]]
    except KeyboardInterrupt:
        client.cancel_backtest(backtest["id"])
        ui.warning(f"Canceled backtest {backtest['id']}")
        raise typer.Exit(130) from None
    return client.get_backtest(backtest["id"]), simulations


def _wait_for(client: StraufiClient, backtest_ids: list[str]) -> dict[str, list[Simulation]]:
    """Polls the backtests until they are all finished, and returns their simulations. Ctrl+C raises."""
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
            everything = [simulation for simulations in results.values() for simulation in simulations]
            if get_status(everything) == SimulationStatus.CREATED:
                update(f"Waiting for a simulator ({elapsed})")
            else:
                finished = "" if len(backtest_ids) == 1 else f", {len(backtest_ids) - len(pending)} finished"
                update(f"Backtesting{finished}, {_progress(everything):.0%} done ({elapsed})")
            time.sleep(POLL_SECONDS)

    what = "Backtest" if len(backtest_ids) == 1 else f"{len(backtest_ids)} backtests"
    ui.success(f"{what} finished in {ui.format_duration(time.monotonic() - started)}")
    return results


def wait(backtest_ids: list[str], summary: bool) -> None:
    """Waits until the backtests are finished, then shows them. Fails if one of them didn't complete."""
    client = StraufiClient()

    try:
        results = _wait_for(client, backtest_ids)
    except KeyboardInterrupt:
        ui.warning("Stopped waiting: the backtests keep running. Cancel one with `straufi backtest cancel <id>`.")
        raise typer.Exit(130) from None

    shown, failed = [], []
    for backtest_id in backtest_ids:
        backtest, simulations = client.get_backtest(backtest_id), results[backtest_id]
        if len(backtest_ids) > 1:
            ui.info("")
        _show(backtest, simulations, trades=not summary)
        shown.append(_result(backtest, simulations, summary))
        if (status := get_status(simulations)) != SimulationStatus.COMPLETED:
            failed.append(f"Backtest {backtest_id} {status}{_failure(simulations)}")

    ui.result({"backtests": shown})
    for message in failed:
        ui.error(message)
    if failed:
        raise typer.Exit(1)


def list_backtests(path: Path, limit: int, status: SimulationStatus | None = None) -> None:
    """The last backtests of the strategy, only those with `status` when it's given."""
    found = project.find_project(path)
    client = StraufiClient()
    backtests = client.list_backtests(found.strategy_id, limit)

    statuses: dict[str, SimulationStatus] = {}
    if status is not None:
        # Only the simulations say the status: ask for those of the backtests that can have it.
        for backtest in backtests:
            if ("finishedAt" in backtest) == status.is_finished:
                statuses[backtest["id"]] = get_status(client.list_simulations(backtest["id"]))
        backtests = [backtest for backtest in backtests if statuses.get(backtest["id"]) == status]

    if not backtests:
        if status is None:
            ui.info("The strategy has no backtest yet: start one with `straufi backtest`.")
        else:
            ui.info(f"None of the last {limit} backtests of the strategy is {status}.")
    else:
        ui.table(
            ["Backtest", "Period", "Finished", *(["Status"] if status else [])],
            [
                [
                    backtest["id"],
                    f"{_day(backtest['startDate'])} → {_day(backtest['endDate'])}",
                    ui.format_time(backtest.get("finishedAt")) if backtest.get("finishedAt") else "not yet",
                    *([str(statuses[backtest["id"]])] if status else []),
                ]
                for backtest in backtests
            ],
        )
    ui.result({"backtests": backtests})


def show(backtest_id: str, summary: bool = False) -> None:
    client = StraufiClient()
    backtest = client.get_backtest(backtest_id)
    simulations = client.list_simulations(backtest_id)
    _show(backtest, simulations, trades=not summary)
    ui.result(_result(backtest, simulations, summary))


def logs(backtest_id: str, sources: Collection[str]) -> None:
    """Prints the logs of each simulation of the backtest, at the simulated time they were written."""
    client = StraufiClient()
    simulations = sorted(client.list_simulations(backtest_id), key=lambda simulation: simulation["createdAt"])
    shown: list[dict[str, Any]] = []
    for simulation in simulations:
        if len(simulations) > 1:
            ui.info(f"Simulation {simulation['id']}, with {ui.format_budget(simulation['budget'])}:")
        for log in client.list_simulation_logs(simulation["id"]):
            if sources and log["source"] not in sources:
                continue
            ui.log(ui.format_utc(log["ts"]), log["source"], log["message"])
            shown.append({"simulationId": simulation["id"], **log})

    if not shown:
        ui.info("The backtest has no logs" + (f" on {', '.join(sources)}." if sources else "."))
    ui.result({"logs": shown})


def cancel(backtest_id: str) -> None:
    client = StraufiClient()
    backtest = client.cancel_backtest(backtest_id)
    simulations = client.list_simulations(backtest_id)
    ui.success(f"Canceled backtest {backtest_id}")
    ui.result(_result(backtest, simulations))


def get_status(simulations: list[Simulation]) -> SimulationStatus:
    """The status of a backtest, from its simulations: the worst one once they're all finished."""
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


def _progress(simulations: list[Simulation]) -> float:
    return sum(simulation["progress"] for simulation in simulations) / max(1, len(simulations))


def _failure(simulations: list[Simulation]) -> str:
    for simulation in simulations:
        if reason := simulation.get("failureMessage") or simulation.get("failureReason"):
            return f": {reason}"
    return ""


_SERIES = ("portfolioValue", "buyAndHold", "pnl", "fees")
"""The time series of the metrics: the portfolio value alone is a point per tick, megabytes on long backtests."""


def _result(backtest: Backtest, simulations: list[Simulation], summary: bool = False) -> dict[str, Any]:
    if summary:
        simulations = [_summarize(simulation) for simulation in simulations]
    return {"backtest": backtest, "status": get_status(simulations), "simulations": simulations}


def _summarize(simulation: Simulation) -> Any:
    """The simulation without the time series of its metrics, replaced by their figures."""
    if not (metrics := simulation.get("metrics")):
        return simulation
    values = [point["values"]["value"] for point in metrics["portfolioValue"]]
    trades = [point["values"]["value"] for point in metrics["pnl"]]
    figures = {
        "startValue": values[0] if values else None,
        "finalValue": values[-1] if values else None,
        "trades": len(trades),
        "tradesWon": sum(1 for pnl in trades if pnl > 0),
    }
    kept = {key: value for key, value in metrics.items() if key not in _SERIES}
    return {**simulation, "metrics": {**kept, **figures}}


def _webapp_url(backtest: Backtest) -> str:
    return f"{get_webapp_url()}/strategies/{backtest['strategyId']}/backtests/{backtest['id']}"


def _day(value: str) -> str:
    return ui.format_utc(value).split(" ")[0]


def _percent(fraction: float | None) -> str:
    """In scientific notation past 1,000,000%, as the CAGR of a short backtest can be."""
    if fraction is None:
        return "-"
    return f"{fraction:+.2%}" if abs(fraction) < 1e4 else f"{fraction * 100:+.2e}%"


def _ratio(value: float | None) -> str:
    return "-" if value is None else f"{value:.2f}"


def _duration(ms: float) -> str:
    for unit, unit_ms in (("day", 86_400_000), ("hour", 3_600_000)):
        if ms >= unit_ms:
            count = ms / unit_ms
            return f"{count:g} {unit}" if count == 1 else f"{count:.3g} {unit}s"
    return f"{ms / 60_000:.3g} minutes"


def _metrics(metrics: Metrics) -> dict[str, str]:
    """The figures of the webapp's backtest page."""
    trades = [trade["values"]["value"] for trade in metrics["pnl"]]
    wins = sum(1 for pnl in trades if pnl > 0)
    rows = {}
    if values := [point["values"]["value"] for point in metrics["portfolioValue"]]:
        rows["Final value"] = f"{values[-1]:,.2f} USD, from {values[0]:,.2f} USD"
    rows["Return"] = f"{_percent(metrics['totalReturn'])}, {_percent(metrics['buyAndHoldReturn'])} with buy and hold"
    rows["CAGR"] = _percent(metrics.get("cagr"))
    rows["Volatility"] = f"{metrics['volatility']:.2%}"
    rows["Sharpe ratio"] = _ratio(metrics["sharpeRatio"])
    rows["Sortino ratio"] = _ratio(metrics.get("sortinoRatio"))
    rows["Calmar ratio"] = _ratio(metrics.get("calmarRatio"))
    rows["Max drawdown"] = f"{-metrics['maxDrawdown']:.2%}"
    if duration := metrics["maxDrawdownDurationMs"]:
        rows["Max drawdown"] += f", longest one lasted {_duration(duration)}"
    rows["Time in market"] = f"{metrics['timeInMarket']:.0%}"
    rows["Turnover"] = f"{metrics['turnover']:.2f}x"
    rows["PnL"] = f"{sum(trades):+,.2f} USD"
    rows["Fees"] = f"{metrics['totalFees']:,.2f} USD"
    rows["Trades"] = f"{len(trades)}, {wins / len(trades):.0%} won" if trades else "0"
    average = metrics.get("averageTrade")
    rows["Average trade"] = "-" if average is None else f"{average:+,.2f} USD"
    rows["Profit factor"] = _ratio(metrics.get("profitFactor"))
    return rows


def _show(backtest: Backtest, simulations: list[Simulation], trades: bool = True) -> None:
    status = get_status(simulations)
    instruments = [f"{i['base']}/{i['quote']} on {i['broker']}" for i in backtest["instruments"]]
    ui.details(
        {
            "Backtest": backtest["id"],
            "Build": backtest["buildId"],
            "Period": f"{ui.format_utc(backtest['startDate'])} → {ui.format_utc(backtest['endDate'])} UTC",
            "Instruments": ", ".join(instruments) or "-",
            "Status": f"{status}, {_progress(simulations):.0%} done" if not status.is_finished else status,
            "Created": ui.format_time(backtest["createdAt"]),
            "Finished": ui.format_time(backtest.get("finishedAt")),
        }
    )
    for simulation in simulations:
        ui.info("")
        rows = {"Budget": ui.format_budget(simulation["budget"])}
        if len(simulations) > 1:
            rows = {"Simulation": simulation["id"], "Status": simulation["status"], **rows}
        if reason := simulation.get("failureReason"):
            message = simulation.get("failureMessage")
            rows["Failure"] = f"{reason}: {message}" if message else reason
        if metrics := simulation.get("metrics"):
            rows.update(_metrics(metrics))
        ui.details(rows)
        if metrics and metrics["instrumentPnl"]:
            ui.info("")
            ui.table(
                ["Instrument", "PnL (USD)"],
                [
                    [
                        f"{i['instrument']['base']}/{i['instrument']['quote']} on {i['instrument']['broker']}",
                        f"{i['pnl']:+,.2f}",
                    ]
                    for i in metrics["instrumentPnl"]
                ],
                ids=False,
            )
        if trades and metrics and metrics["pnl"]:
            ui.info("")
            ui.table(
                ["Trade closed", "PnL (USD)"],
                [[ui.format_utc(trade["date"]), f"{trade['values']['value']:+,.2f}"] for trade in metrics["pnl"]],
                ids=False,
            )
