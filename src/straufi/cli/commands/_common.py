import math
import re
import webbrowser
from datetime import UTC, datetime

from straufi.cli import http, ui
from straufi.cli.client import StraufiClient
from straufi.cli.local import project
from straufi.cli.models import Budget, Build, BuildStatus, Strategy
from straufi.lib.errors import StraufiError

_BUDGET_PATTERN = re.compile(r"(?P<broker>[A-Za-z0-9_-]+):(?P<assets>.+)")
_ASSET_PATTERN = re.compile(r"(?P<asset>[A-Za-z0-9]+)=(?P<amount>.+)")


def open_webapp(found: project.Project, page: str) -> None:
    """Open a strategy page in the browser, or print its URL if no browser is available."""
    url = f"{http.get_webapp_url()}/strategies/{found.strategy_id}/{page}"
    opened = webbrowser.open(url)

    if opened:
        ui.success(f"Opened {url}")
    else:
        ui.info(f"Open this URL in your browser: {url}")

    ui.result({"url": url, "opened": opened})


def get_next_run(strategy: Strategy) -> str:
    now = datetime.now(UTC)
    upcoming = [date for date in strategy["recurrenceDates"] if datetime.fromisoformat(date) > now]
    return ui.format_time(min(upcoming, default=None))


def _parse_asset_amount(entry: str, raw_budget: str) -> tuple[str, float]:
    match = _ASSET_PATTERN.fullmatch(entry.strip())
    if match is None:
        raise StraufiError(
            f"Invalid budget entry {entry!r} in {raw_budget!r}. Expected <asset>=<amount>, e.g. USDT=1000."
        )

    try:
        amount = float(match["amount"])
    except ValueError:
        amount = math.nan

    if math.isnan(amount) or amount < 0:
        raise StraufiError(
            f"Invalid budget entry {entry!r} in {raw_budget!r}. Expected <asset>=<amount>, e.g. USDT=1000."
        )

    return match["asset"].upper(), amount


def parse_budget(values: list[str]) -> Budget:
    """Parse budget flags like `binance:USDT=1000,BTC=0.5` into a nested broker/asset dict."""
    budget: Budget = {}

    for value in values:
        match = _BUDGET_PATTERN.fullmatch(value.strip())
        if match is None:
            raise StraufiError(f"Invalid budget {value!r}. Expected <broker>:<asset>=<amount>, e.g. binance:USDT=1000.")

        assets = budget.setdefault(match["broker"].lower(), {})
        for entry in match["assets"].split(","):
            symbol, amount = _parse_asset_amount(entry, value)
            assets[symbol] = amount

    return budget


def parse_date(value: str, option: str) -> datetime:
    """Parse an ISO date or datetime string, defaulting to UTC when no timezone is given."""
    try:
        date = datetime.fromisoformat(value)
    except ValueError:
        raise StraufiError(f"Invalid {option} {value!r}. Expected YYYY-MM-DD or YYYY-MM-DDTHH:MM.") from None

    return date.replace(tzinfo=UTC) if date.tzinfo is None else date.astimezone(UTC)


def get_build(client: StraufiClient, found: project.Project, build_id: str | None) -> Build:
    """Return the specified build or the latest available build for the strategy."""
    if build_id is not None:
        build = client.get_build(build_id)

        if build["strategyId"] != found.strategy_id:
            raise StraufiError(f"Build {build_id} belongs to a different strategy than {found.entrypoint}.")

        if build["status"] != BuildStatus.AVAILABLE:
            raise StraufiError(f"Build {build_id} is not available (status: {build['status']}).")

        return build

    builds = client.list_builds(found.strategy_id, BuildStatus.AVAILABLE)
    if not builds:
        raise StraufiError("No available builds found. Run `straufi build` first.")

    return max(builds, key=lambda build: build["createdAt"])
