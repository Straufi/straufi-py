from pathlib import Path
from typing import Annotated

import typer
from typer.core import TyperGroup

from ..lib.errors import StraufiError
from . import commands, ui
from .api.client import StrategyMode
from .models import SimulationStatus


class RootGroup(TyperGroup):
    def invoke(self, ctx):
        """Format StraufiError as a clean message (or JSON with --json) instead of a traceback."""
        try:
            return super().invoke(ctx)
        except StraufiError as e:
            ui.error(str(e))
            ui.result({"error": {"message": str(e)}})
            raise typer.Exit(1) from None


app = typer.Typer(
    cls=RootGroup,
    help="Create, backtest, and deploy Straufi trading strategies.",
    context_settings={"help_option_names": ["-h", "--help"]},
    no_args_is_help=True,
    add_completion=False,
    pretty_exceptions_enable=False,
)

ProjectOption = Annotated[Path, typer.Option("--project", "-p", help="Strategy project directory.")]
SummaryOption = Annotated[
    bool,
    typer.Option(
        "--summary",
        help="Omit individual trades (and metric time series in --json output).",
    ),
]
JsonOption = Annotated[
    bool,
    typer.Option(
        "--json",
        help="Output structured JSON to stdout and human messages to stderr.",
        callback=ui.set_json,
        is_eager=True,
    ),
]
BudgetOption = Annotated[
    list[str] | None,
    typer.Option(
        metavar="BROKER:ASSET=AMOUNT",
        help="Starting budget per broker, e.g. binance:USDT=1000,BTC=0.5. Repeat for multiple brokers.",
    ),
]


def main() -> None:
    app()


def _version_cb(value: bool) -> None:
    if value:
        from .. import __version__

        ui.info(f"straufi {__version__}")
        raise typer.Exit()


@app.callback()
def _root(
    version: Annotated[
        bool, typer.Option("--version", "-v", callback=_version_cb, is_eager=True, help="Show version and exit.")
    ] = False,
) -> None:
    ui.reset()


@app.command()
def login(
    browser: Annotated[
        bool, typer.Option(help="Open the login page in your browser (use --no-browser to print the URL only).")
    ] = True,
    json_output: JsonOption = False,
) -> None:
    """Log in to Straufi.

    In CI environments, set the STRAUFI_TOKEN environment variable instead.
    """
    commands.login.run(browser)


@app.command()
def logout(json_output: JsonOption = False) -> None:
    """Log out of Straufi."""
    commands.logout.run()


@app.command()
def init(
    path: Annotated[
        Path, typer.Argument(help="Target directory for the new project (defaults to current directory).")
    ] = Path("."),
    name: Annotated[str | None, typer.Option(help="Strategy name (defaults to directory name).")] = None,
    mode: Annotated[StrategyMode, typer.Option(help="Trading mode (paper or live).")] = (
        StrategyMode.PAPER
    ),
    install: Annotated[
        bool, typer.Option(help="Create a virtual environment and install dependencies.")
    ] = True,
    git: Annotated[bool, typer.Option(help="Initialize a git repository and make an initial commit.")] = True,
    json_output: JsonOption = False,
) -> None:
    """Create a new Straufi strategy project."""
    commands.init.run(path, name, mode, install, git)


@app.command()
def build(
    path: ProjectOption = Path("."),
    dry_run: Annotated[bool, typer.Option(help="Validate and list files without uploading or building.")] = False,
    json_output: JsonOption = False,
) -> None:
    """Package and build the strategy on Straufi."""
    commands.build.run(path, dry_run)


backtest_app = typer.Typer(no_args_is_help=False)
app.add_typer(backtest_app, name="backtest")


@backtest_app.callback(invoke_without_command=True)
def backtest(
    ctx: typer.Context,
    path: ProjectOption = Path("."),
    start: Annotated[
        str | None, typer.Option(metavar="DATE", help="Backtest start date in UTC, e.g. 2025-01-01.")
    ] = None,
    end: Annotated[str | None, typer.Option(metavar="DATE", help="Backtest end date in UTC, e.g. 2025-07-01.")] = (
        None
    ),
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
    if ctx.invoked_subcommand is None:
        commands.backtest.run(path, start, end, budget or [], build_id, wait)


@backtest_app.command("list")
def backtest_list(
    path: ProjectOption = Path("."),
    limit: Annotated[int, typer.Option(min=1, max=100, help="Maximum number of recent backtests to fetch.")] = 20,
    status: Annotated[
        SimulationStatus | None,
        typer.Option(help="Filter by simulation status."),
    ] = None,
    json_output: JsonOption = False,
) -> None:
    """List recent backtests."""
    commands.backtest.list_backtests(path, limit, status)


@backtest_app.command("show")
def backtest_show(
    backtest_id: Annotated[str, typer.Argument(help="The ID of the backtest.")],
    summary: SummaryOption = False,
    json_output: JsonOption = False,
) -> None:
    """Show status, metrics, and trades for a backtest."""
    commands.backtest.show(backtest_id, summary)


@backtest_app.command("wait")
def backtest_wait(
    backtest_ids: Annotated[
        list[str],
        typer.Argument(help="The IDs of the backtests.", show_default=False),
    ],
    summary: SummaryOption = False,
    json_output: JsonOption = False,
) -> None:
    """Wait for backtests to finish and display results. Exits non-zero if any fails.

    Ctrl+C stops waiting without canceling the running backtests.
    """
    commands.backtest.wait(backtest_ids, summary)


@backtest_app.command("logs")
def backtest_logs(
    backtest_id: Annotated[str, typer.Argument(help="Backtest ID.")],
    source: Annotated[
        list[str] | None,
        typer.Option(
            "--source",
            help="Filter logs by source (stdout, stderr, or runner). Repeatable.",
        ),
    ] = None,
    json_output: JsonOption = False,
) -> None:
    """Show strategy logs from a backtest with simulated timestamps."""
    commands.backtest.logs(backtest_id, set(source or ()))


@backtest_app.command("cancel")
def backtest_cancel(
    backtest_id: Annotated[str, typer.Argument(help="Backtest ID.")],
    json_output: JsonOption = False,
) -> None:
    """Cancel a running backtest."""
    commands.backtest.cancel(backtest_id)


@app.command()
def deploy(
    path: ProjectOption = Path("."),
    build_id: Annotated[
        str | None, typer.Option("--build", metavar="ID", help="Build ID to deploy (defaults to latest).")
    ] = None,
    budget: BudgetOption = None,
    yes: Annotated[
        bool, typer.Option("--yes", "-y", help="Skip confirmation when deploying a live strategy.")
    ] = False,
    json_output: JsonOption = False,
) -> None:
    """Deploy a build and start running it, or open the deploy page in your browser if no options are passed."""
    commands.deploy.run(path, build_id, budget or [], yes)


@app.command()
def pause(path: ProjectOption = Path("."), json_output: JsonOption = False) -> None:
    """Pause the strategy without touching open orders."""
    commands.pause.run(path)


@app.command()
def resume(path: ProjectOption = Path("."), json_output: JsonOption = False) -> None:
    """Resume a paused strategy."""
    commands.resume.run(path)


@app.command()
def status(path: ProjectOption = Path("."), json_output: JsonOption = False) -> None:
    """Show strategy status and recent executions."""
    commands.status.run(path)


@app.command()
def usage(json_output: JsonOption = False) -> None:
    """Show plan quota usage and reset times."""
    commands.usage.run()


@app.command()
def instruments(
    broker: Annotated[str | None, typer.Option(help="Filter by broker name, e.g. binance.")] = None,
    json_output: JsonOption = False,
) -> None:
    """List tradeable instruments."""
    commands.instruments.run(broker)
