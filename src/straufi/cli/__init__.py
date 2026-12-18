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
        """Shows our errors as a clean message instead of a Python traceback, and as JSON with --json."""
        try:
            return super().invoke(ctx)
        except StraufiError as e:
            ui.error(str(e))
            ui.result({"error": {"message": str(e)}})
            raise typer.Exit(1) from None


app = typer.Typer(
    cls=RootGroup,
    help="Create, backtest and deploy Straufi trading strategies.",
    context_settings={"help_option_names": ["-h", "--help"]},
    no_args_is_help=True,
    add_completion=False,
    pretty_exceptions_enable=False,
)

ProjectOption = Annotated[Path, typer.Option("--project", "-p", help="The strategy project directory.")]
SummaryOption = Annotated[
    bool,
    typer.Option(
        "--summary",
        help="Only the figures: leave out the list of trades, and with --json the time series of the metrics "
        "(portfolio value, buy and hold, PnL and fees), which weigh megabytes on long backtests.",
    ),
]
JsonOption = Annotated[
    bool,
    typer.Option(
        "--json",
        help="Print the result as JSON on stdout, and the messages for humans on stderr.",
        callback=ui.set_json,
        is_eager=True,
    ),
]
BudgetOption = Annotated[
    list[str] | None,
    typer.Option(
        metavar="BROKER:ASSET=AMOUNT",
        help="What the strategy starts with on a broker, e.g. binance:USDT=1000, or binance:USDT=1000,BTC=0.5. "
        "Repeat it for each broker.",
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
        bool, typer.Option("--version", "-v", callback=_version_cb, is_eager=True, help="Show the version and exit.")
    ] = False,
) -> None:
    ui.reset()


@app.command()
def login(
    browser: Annotated[
        bool, typer.Option(help="Open the login page in your browser. With --no-browser, only print its URL.")
    ] = True,
    json_output: JsonOption = False,
) -> None:
    """Log in to Straufi.

    In CI, set the STRAUFI_TOKEN environment variable instead.
    """
    commands.login.run(browser)


@app.command()
def logout(json_output: JsonOption = False) -> None:
    """Log out of Straufi."""
    commands.logout.run()


@app.command()
def init(
    path: Annotated[
        Path, typer.Argument(help="Directory of the new project, e.g. my-strategy. Defaults to the current one.")
    ] = Path("."),
    name: Annotated[str | None, typer.Option(help="Name of the strategy. Defaults to the directory's.")] = None,
    mode: Annotated[StrategyMode, typer.Option(help="Trade with fake money (paper) or real money (live).")] = (
        StrategyMode.PAPER
    ),
    install: Annotated[
        bool, typer.Option(help="Create a virtual environment and install the dependencies (uv, Poetry or pip).")
    ] = True,
    git: Annotated[bool, typer.Option(help="Create a git repository and commit the project in it.")] = True,
    json_output: JsonOption = False,
) -> None:
    """Create a new strategy on Straufi."""
    commands.init.run(path, name, mode, install, git)


@app.command()
def build(
    path: ProjectOption = Path("."),
    dry_run: Annotated[bool, typer.Option(help="Only perform the pre-checks without creating a build.")] = False,
    json_output: JsonOption = False,
) -> None:
    """Package and build your project to be used on Straufi by backtests or live run."""
    commands.build.run(path, dry_run)


backtest_app = typer.Typer(no_args_is_help=False)
app.add_typer(backtest_app, name="backtest")


@backtest_app.callback(invoke_without_command=True)
def backtest(
    ctx: typer.Context,
    path: ProjectOption = Path("."),
    start: Annotated[
        str | None, typer.Option(metavar="DATE", help="When the backtest starts, e.g. 2025-01-01 (UTC).")
    ] = None,
    end: Annotated[str | None, typer.Option(metavar="DATE", help="When the backtest ends, e.g. 2025-07-01 (UTC).")] = (
        None
    ),
    budget: BudgetOption = None,
    build_id: Annotated[
        str | None, typer.Option("--build", metavar="ID", help="The build to test. Defaults to the last one.")
    ] = None,
    wait: Annotated[
        bool, typer.Option(help="Wait until the backtest is finished, and show its results. Ctrl+C cancels it.")
    ] = False,
    json_output: JsonOption = False,
) -> None:
    """Test a build of the strategy on past data.

    With --start, --end and --budget, starts the backtest from here. Without any option, opens the page to start one
    in your browser.
    """
    if ctx.invoked_subcommand is None:
        commands.backtest.run(path, start, end, budget or [], build_id, wait)


@backtest_app.command("list")
def backtest_list(
    path: ProjectOption = Path("."),
    limit: Annotated[int, typer.Option(min=1, max=100, help="How many of the last backtests to show.")] = 20,
    status: Annotated[
        SimulationStatus | None,
        typer.Option(help="Only show the backtests with this status, among the last --limit ones."),
    ] = None,
    json_output: JsonOption = False,
) -> None:
    """List the last backtests of the strategy."""
    commands.backtest.list_backtests(path, limit, status)


@backtest_app.command("show")
def backtest_show(
    backtest_id: Annotated[str, typer.Argument(help="The ID of the backtest.")],
    summary: SummaryOption = False,
    json_output: JsonOption = False,
) -> None:
    """Show a backtest: its status, metrics and trades."""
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
    """Wait until backtests are finished, and show them. Fails if one of them didn't complete.

    Ctrl+C stops waiting, without canceling the backtests.
    """
    commands.backtest.wait(backtest_ids, summary)


@backtest_app.command("logs")
def backtest_logs(
    backtest_id: Annotated[str, typer.Argument(help="The ID of the backtest.")],
    source: Annotated[
        list[str] | None,
        typer.Option(
            "--source",
            help="Only show the logs of this source: stdout, stderr (what the strategy prints), or runner. "
            "Can be repeated.",
        ),
    ] = None,
    json_output: JsonOption = False,
) -> None:
    """Show what the strategy printed during a backtest, at the simulated time of each tick."""
    commands.backtest.logs(backtest_id, set(source or ()))


@backtest_app.command("cancel")
def backtest_cancel(
    backtest_id: Annotated[str, typer.Argument(help="The ID of the backtest.")],
    json_output: JsonOption = False,
) -> None:
    """Cancel a backtest that is not finished."""
    commands.backtest.cancel(backtest_id)


@app.command()
def deploy(
    path: ProjectOption = Path("."),
    build_id: Annotated[
        str | None, typer.Option("--build", metavar="ID", help="The build to deploy. Defaults to the last one.")
    ] = None,
    budget: BudgetOption = None,
    yes: Annotated[
        bool, typer.Option("--yes", "-y", help="Don't ask before deploying a strategy that trades real money.")
    ] = False,
    json_output: JsonOption = False,
) -> None:
    """Deploy a build of the strategy, and start running it.

    With any option, deploys it from here. Without, opens the page to deploy one in your browser.
    """
    commands.deploy.run(path, build_id, budget or [], yes)


@app.command()
def pause(path: ProjectOption = Path("."), json_output: JsonOption = False) -> None:
    """Stop running the strategy. Its open orders stay open."""
    commands.pause.run(path)


@app.command()
def resume(path: ProjectOption = Path("."), json_output: JsonOption = False) -> None:
    """Start running the strategy again."""
    commands.resume.run(path)


@app.command()
def status(path: ProjectOption = Path("."), json_output: JsonOption = False) -> None:
    """Show the current informations of the strategy."""
    commands.status.run(path)


@app.command()
def usage(json_output: JsonOption = False) -> None:
    """Show what you used of your plan: backtest hours and builds this hour, what's left, and when they reset."""
    commands.usage.run()


@app.command()
def instruments(
    broker: Annotated[str | None, typer.Option(help="Only show the instruments of this broker, e.g. binance.")] = None,
    json_output: JsonOption = False,
) -> None:
    """List the instruments strategies can trade."""
    commands.instruments.run(broker)
