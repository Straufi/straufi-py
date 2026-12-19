import sys
from pathlib import Path
from typing import Annotated

import typer

from straufi.cli import ui
from straufi.cli.client import StraufiClient
from straufi.cli.commands._common import get_build, get_next_run, open_webapp, parse_budget
from straufi.cli.local import project
from straufi.cli.models import StrategyMode
from straufi.cli.options import BudgetOption, JsonOption, ProjectOption
from straufi.lib.errors import StraufiError


def _confirm_live_deploy(question: str) -> None:
    if ui.is_json() or not sys.stdin.isatty():
        raise StraufiError("This strategy trades real money. Pass --yes to deploy without confirmation.")
    if not typer.confirm(question):
        raise typer.Exit(1)


def deploy(
    path: ProjectOption = Path("."),
    build_id: Annotated[
        str | None, typer.Option("--build", metavar="ID", help="Build ID to deploy (defaults to latest).")
    ] = None,
    budget: BudgetOption = None,
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Skip confirmation when deploying a live strategy.")] = False,
    json_output: JsonOption = False,
) -> None:
    """Deploy a build and start running it, or open the deploy page in your browser if no options are passed."""
    found = project.find_project(path)
    budget_list = budget or []

    if build_id is None and not budget_list and not yes:
        open_webapp(found, "builds/deploy")
        return

    parsed_budget = parse_budget(budget_list) if budget_list else None
    client = StraufiClient()

    with ui.spinner("Fetching build"):
        strategy = client.get_strategy(found.strategy_id)
        build = get_build(client, found, build_id)

    if strategy.get("mode") == StrategyMode.LIVE and not yes:
        _confirm_live_deploy(f"{strategy['displayName']} trades real money. Deploy build {build['id']}?")

    with ui.spinner(f"Deploying build {build['id']}"):
        strategy = client.deploy(found.strategy_id, build["id"], parsed_budget)

    ui.success(f"Deployed build {build['id']}, next run at {get_next_run(strategy)}")
    ui.result({"strategy": strategy})


def pause(path: ProjectOption = Path("."), json_output: JsonOption = False) -> None:
    """Pause the strategy without touching open orders."""
    found = project.find_project(path)
    strategy = StraufiClient().set_active(found.strategy_id, False)
    ui.success("Strategy paused.")
    ui.result({"strategy": strategy})


def resume(path: ProjectOption = Path("."), json_output: JsonOption = False) -> None:
    """Resume a paused strategy."""
    found = project.find_project(path)
    strategy = StraufiClient().set_active(found.strategy_id, True)
    ui.success(f"Strategy resumed. Next run at {get_next_run(strategy)}.")
    ui.result({"strategy": strategy})


def status(path: ProjectOption = Path("."), json_output: JsonOption = False) -> None:
    """Show strategy status and recent executions."""
    client = StraufiClient()
    found = project.find_project(path)
    strategy = client.get_strategy(found.strategy_id)
    instruments = [f"{i['base']}/{i['quote']} on {i['broker']}" for i in strategy["instruments"]]

    ui.details(
        {
            "Strategy": f"{strategy['displayName']} ({strategy.get('mode', 'not deployed')})",
            "ID": strategy["id"],
            "State": "active" if strategy["isActive"] else "paused",
            "Build": strategy.get("activeBuildId", "none (run `straufi deploy`)"),
            "Instruments": ", ".join(instruments) or "-",
            "Budget": ui.format_budget(strategy["baseBudget"]),
            "Next run": get_next_run(strategy) if strategy["isActive"] else "-",
        }
    )

    executions = client.list_executions(found.strategy_id)
    ui.result({"strategy": strategy, "executions": executions})

    if executions:
        ui.info("")
        ui.table(
            ["Execution", "Time", "Status", "Reason"],
            [
                [item["id"], ui.format_time(item["executionTime"]), item["status"], item.get("failureReason", "")]
                for item in executions
            ],
        )
