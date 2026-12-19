from typing import Annotated

import typer
from typer.core import TyperGroup

from straufi.cli import ui
from straufi.cli.commands import account, auth, backtest, build, init, strategy
from straufi.lib.errors import StraufiError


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


def _version_callback(value: bool) -> None:
    if value:
        from straufi import __version__

        ui.info(f"straufi {__version__}")
        raise typer.Exit()


@app.callback()
def _setup(
    version: Annotated[
        bool, typer.Option("--version", "-v", callback=_version_callback, is_eager=True, help="Show version and exit.")
    ] = False,
) -> None:
    ui.reset()


app.command()(auth.login)
app.command()(auth.logout)
app.command()(init.init)
app.command()(build.build)
app.add_typer(backtest.app, name="backtest")
app.command()(strategy.deploy)
app.command()(strategy.pause)
app.command()(strategy.resume)
app.command()(strategy.status)
app.command()(account.usage)
app.command()(account.instruments)


def main() -> None:
    app()
