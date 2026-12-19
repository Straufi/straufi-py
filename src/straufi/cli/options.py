from pathlib import Path
from typing import Annotated

import typer

from straufi.cli import ui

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
