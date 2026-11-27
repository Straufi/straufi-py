import re
import webbrowser
from datetime import UTC, datetime

from ...lib.errors import StraufiError
from .. import ui
from ..api import StraufiClient, get_webapp_url
from ..local import project
from ..models import Budget, Build, BuildStatus, Strategy

_BUDGET = re.compile(r"(?P<broker>[A-Za-z0-9_-]+):(?P<assets>.+)")
_ASSET = re.compile(r"(?P<asset>[A-Za-z0-9]+)=(?P<amount>.+)")


def open_webapp(found: project.Project, page: str) -> None:
    """Opens a page of the strategy on the webapp, or shows its URL when no browser could open it."""
    url = f"{get_webapp_url()}/strategies/{found.strategy_id}/{page}"
    opened = webbrowser.open(url)
    if opened:
        ui.success(f"Opened {url}")
    else:
        ui.info(f"Open this page in your browser: {url}")
    ui.result({"url": url, "opened": opened})


def get_next_run(strategy: Strategy) -> str:
    now = datetime.now(UTC)
    dates = [date for date in strategy["recurrenceDates"] if datetime.fromisoformat(date) > now]
    return ui.format_time(min(dates, default=None))


def parse_budget(values: list[str]) -> Budget:
    """`binance:USDT=1000` or `binance:USDT=1000,BTC=0.5`, for each broker."""
    budget: Budget = {}
    for value in values:
        match = _BUDGET.fullmatch(value.strip())
        if match is None:
            raise StraufiError(
                f"Invalid budget {value!r}: write it as <broker>:<asset>=<amount>, e.g. binance:USDT=1000"
            )
        assets = budget.setdefault(match["broker"].lower(), {})
        for part in match["assets"].split(","):
            asset = _ASSET.fullmatch(part.strip())
            try:
                amount = float(asset["amount"]) if asset else -1
            except ValueError:
                amount = -1
            if asset is None or not amount >= 0:  # Also refuses NaN
                raise StraufiError(
                    f"Invalid budget {part!r} in {value!r}: write it as <asset>=<amount>, e.g. USDT=1000"
                )
            assets[asset["asset"].upper()] = amount
    return budget


def parse_date(value: str, option: str) -> datetime:
    """A date (`2025-01-01`) or a date and time (`2025-01-01T12:00`), in UTC unless it has a timezone."""
    try:
        date = datetime.fromisoformat(value)
    except ValueError:
        raise StraufiError(f"Invalid {option} {value!r}: write it as YYYY-MM-DD, or YYYY-MM-DDTHH:MM") from None
    return date.replace(tzinfo=UTC) if date.tzinfo is None else date.astimezone(UTC)


def get_build(client: StraufiClient, found: project.Project, build_id: str | None) -> Build:
    """The build with this ID, or the strategy's last available one."""
    if build_id is not None:
        build = client.get_build(build_id)
        if build["strategyId"] != found.strategy_id:
            raise StraufiError(f"Build {build_id} is of another strategy than {found.entrypoint}.")
        if build["status"] != BuildStatus.AVAILABLE:
            raise StraufiError(f"Build {build_id} can't run: it is {build['status']}.")
        return build

    builds = client.list_builds(found.strategy_id, BuildStatus.AVAILABLE)
    if not builds:
        raise StraufiError("The strategy has no build yet: run `straufi build` first.")
    return max(builds, key=lambda build: build["createdAt"])
