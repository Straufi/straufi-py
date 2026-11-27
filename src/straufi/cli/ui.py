import json
import sys
from collections.abc import Callable, Generator, Iterable, Mapping
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any

from rich import box
from rich.console import Console
from rich.markup import escape
from rich.table import Table

_stdout = Console(highlight=False)
errors = Console(stderr=True, highlight=False)
# In normal mode (not json output), messages for humans go to stdout. When using json mode it's switched to stderr,
# because json messages go to stdout.
console = _stdout
_is_json_mode = False
_ID_WIDTH = 36


def set_json(enabled: bool) -> None:
    """The callback of --json. It never turns it off, so that it can be given to a group or to its command."""
    global console, _is_json_mode
    if enabled:
        _is_json_mode, console = True, errors


def reset() -> None:
    global console, _is_json_mode
    _is_json_mode, console = False, _stdout


def is_json() -> bool:
    return _is_json_mode


def result(data: Any) -> None:
    """The result of a command, printed as JSON on stdout with --json. Commands print it once, at their end."""
    if _is_json_mode:
        sys.stdout.write(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
        sys.stdout.flush()


def success(message: str) -> None:
    console.print(f"[green]✓[/green] {escape(message)}", soft_wrap=True)


def info(message: str) -> None:
    console.print(escape(message), soft_wrap=True)


def warning(message: str) -> None:
    errors.print(f"[yellow]![/yellow] {escape(message)}", soft_wrap=True)


def error(message: str) -> None:
    errors.print(f"[red]✗[/red] {escape(message)}", soft_wrap=True)


@contextmanager
def spinner(message: str) -> Generator[Callable[[str], None]]:
    """Shows a spinner until the block ends. It gets a function to change the message."""
    with console.status(escape(message)) as status:
        yield lambda text: status.update(escape(text))


def details(rows: Mapping[str, str]) -> None:
    """Shows labelled values, one per line."""
    grid = Table.grid(padding=(0, 2))
    grid.add_column(style="dim")
    grid.add_column()
    for label, value in rows.items():
        grid.add_row(label, escape(value))
    console.print(grid)


def table(columns: Iterable[str], rows: Iterable[Iterable[str]], ids: bool = True) -> None:
    """Shows a table. With `ids`, its first column holds IDs, which must stay whole to be copied."""
    shown = Table(box=box.SIMPLE_HEAD, pad_edge=False)
    first, *others = columns
    shown.add_column(first, no_wrap=True, min_width=_ID_WIDTH if ids else None)
    for column in others:
        shown.add_column(column, overflow="fold")
    for row in rows:
        shown.add_row(*(escape(cell) for cell in row))
    console.print(shown)


def log(time: str, source: str, message: str) -> None:
    """A line of logs, tagged with its source unless it's stdout."""
    tag = "" if source == "stdout" else f" [yellow]{escape(source)}[/yellow]"
    console.print(f"[dim]{escape(time)}[/dim]{tag} {escape(message.rstrip(chr(10)))}", soft_wrap=True)


def format_time(value: str | None) -> str:
    """An ISO 8601 date from the API, in the local timezone."""
    if not value:
        return "-"
    return datetime.fromisoformat(value).astimezone().strftime("%Y-%m-%d %H:%M")


def format_utc(value: str) -> str:
    """An ISO 8601 date from the API, in UTC: for the simulated times of backtests, which are aligned on UTC."""
    return datetime.fromisoformat(value).astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S")


def format_duration(seconds: float) -> str:
    minutes, seconds = divmod(int(seconds), 60)
    return f"{minutes}m {seconds}s" if minutes else f"{seconds}s"


def format_size(size: int) -> str:
    return f"{size / 1024 / 1024:.1f} MB" if size >= 1024 * 1024 else f"{max(1, size // 1024)} KB"


def format_budget(budget: Mapping[str, Mapping[str, float]]) -> str:
    brokers = [
        f"{broker}: " + ", ".join(f"{amount:g} {asset}" for asset, amount in assets.items())
        for broker, assets in budget.items()
    ]
    return "; ".join(brokers) or "none"
