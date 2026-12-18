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

# Route human-readable output to stderr in JSON mode so stdout stays valid JSON.
console = _stdout
_is_json_mode = False
_ID_WIDTH = 36


def set_json(enabled: bool) -> None:
    """Typer callback for --json. Sticky so group-level and subcommand-level flags both work."""
    global console, _is_json_mode
    if enabled:
        _is_json_mode = True
        console = errors


def reset() -> None:
    global console, _is_json_mode
    _is_json_mode = False
    console = _stdout


def is_json() -> bool:
    return _is_json_mode


def result(data: Any) -> None:
    """Write the command's JSON result to stdout when --json is active."""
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
    """Display a spinner and yield a function to update its text."""
    with console.status(escape(message)) as status:
        yield lambda text: status.update(escape(text))


def details(rows: Mapping[str, str]) -> None:
    """Print key-value pairs aligned in two columns."""
    grid = Table.grid(padding=(0, 2))
    grid.add_column(style="dim")
    grid.add_column()

    for label, value in rows.items():
        grid.add_row(label, escape(value))

    console.print(grid)


def table(columns: Iterable[str], rows: Iterable[Iterable[str]], ids: bool = True) -> None:
    """Print a table. When `ids` is True, keep the first column unwrapped so UUIDs stay copyable."""
    shown = Table(box=box.SIMPLE_HEAD, pad_edge=False)
    first, *others = columns
    shown.add_column(first, no_wrap=True, min_width=_ID_WIDTH if ids else None)

    for column in others:
        shown.add_column(column, overflow="fold")

    for row in rows:
        shown.add_row(*(escape(cell) for cell in row))

    console.print(shown)


def log(time: str, source: str, message: str) -> None:
    """Print a log line, tagging non-stdout sources."""
    tag = "" if source == "stdout" else f" [yellow]{escape(source)}[/yellow]"
    cleaned = message.rstrip("\n")
    console.print(f"[dim]{escape(time)}[/dim]{tag} {escape(cleaned)}", soft_wrap=True)


def format_time(value: str | None) -> str:
    """Format an ISO 8601 timestamp in the local timezone."""
    if not value:
        return "-"
    return datetime.fromisoformat(value).astimezone().strftime("%Y-%m-%d %H:%M")


def format_utc(value: str) -> str:
    """Format an ISO 8601 timestamp in UTC."""
    return datetime.fromisoformat(value).astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S")


def format_duration(seconds: float) -> str:
    minutes, seconds = divmod(int(seconds), 60)
    return f"{minutes}m {seconds}s" if minutes else f"{seconds}s"


def format_size(size: int) -> str:
    if size >= 1024 * 1024:
        return f"{size / 1024 / 1024:.1f} MB"
    return f"{max(1, size // 1024)} KB"


def format_budget(budget: Mapping[str, Mapping[str, float]]) -> str:
    brokers = [
        f"{broker}: " + ", ".join(f"{amount:g} {asset}" for asset, amount in assets.items())
        for broker, assets in budget.items()
    ]
    return "; ".join(brokers) or "none"
