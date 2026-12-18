import sys
from pathlib import Path

import typer

from ...lib.errors import StraufiError
from .. import ui
from ..api import StraufiClient
from ..local import project
from ..models import StrategyMode
from ._common import get_build, get_next_run, open_webapp, parse_budget


def run(path: Path, build_id: str | None, budget: list[str], yes: bool) -> None:
    """Deploy a build, or open the deploy page in the browser if no options were given."""
    found = project.find_project(path)
    if build_id is None and not budget and not yes:
        open_webapp(found, "builds/deploy")
        return

    parsed_budget = parse_budget(budget) if budget else None
    client = StraufiClient()
    with ui.spinner("Fetching build"):
        strategy = client.get_strategy(found.strategy_id)
        build = get_build(client, found, build_id)

    if strategy.get("mode") == StrategyMode.LIVE and not yes:
        _confirm(f"{strategy['displayName']} trades real money. Deploy build {build['id']}?")

    with ui.spinner(f"Deploying build {build['id']}"):
        strategy = client.deploy(found.strategy_id, build["id"], parsed_budget)

    ui.success(f"Deployed build {build['id']}, next run at {get_next_run(strategy)}")
    ui.result({"strategy": strategy})


def _confirm(question: str) -> None:
    if ui.is_json() or not sys.stdin.isatty():
        raise StraufiError("This strategy trades real money. Pass --yes to deploy without confirmation.")
    if not typer.confirm(question):
        raise typer.Exit(1)
