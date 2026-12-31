from typing import Annotated

import typer

from straufi.cli import ui
from straufi.cli.client import StraufiClient
from straufi.cli.models import BudgetQuota, Quota
from straufi.cli.options import JsonOption


def remaining_quota(quota: Quota) -> int | None:
    """Return remaining quota units, or None if unlimited."""
    limit = quota.get("limit")
    return None if limit is None else max(limit - quota["used"], 0)


def format_quota(quota: Quota, reset_label: str = "resets") -> str:
    limit = quota.get("limit")
    if limit is None:
        return f"{quota['used']:,} used, unlimited"

    remaining = max(limit - quota["used"], 0)
    text = f"{quota['used']:,} used, {remaining:,} left of {limit:,}"

    # Only show the next rolling build slot when the hourly quota is exhausted.
    if quota.get("resetsAt") and (reset_label == "resets" or not remaining):
        text += f", {reset_label} at {ui.format_time(quota.get('resetsAt'))}"

    return text


def _format_budget_quota(budget: BudgetQuota) -> str | None:
    used = budget.get("used")
    limit = budget.get("limit")
    if used is None and limit is None:
        return None
    if limit is None:
        assert used is not None
        return f"{used:,.2f} USD used, unlimited"
    if used is None:
        return f"up to {limit:,} USD"
    remaining = max(limit - used, 0)
    return f"{used:,.2f} USD used, {remaining:,.2f} USD left of {limit:,} USD"


def _format_frequency(minutes: int) -> str:
    if minutes >= 1440 and minutes % 1440 == 0:
        days = minutes // 1440
        return f"{days} day" if days == 1 else f"{days} days"
    if minutes >= 60 and minutes % 60 == 0:
        hours = minutes // 60
        return f"{hours} hour" if hours == 1 else f"{hours} hours"
    return f"{minutes} minute" if minutes == 1 else f"{minutes} minutes"


def _format_days(days: int) -> str:
    if days == 0:
        return "none"
    return f"{days} day" if days == 1 else f"{days} days"


def usage(json_output: JsonOption = False) -> None:
    """Show plan limits, quota usage, and reset times."""
    data = StraufiClient().get_usage()
    strategies = data["strategies"]
    live_trading = data["liveTrading"]
    backtests = data["backtests"]
    builds = data["builds"]

    rows: dict[str, str] = {
        "Plan": data["plan"].title(),
        "Strategies": format_quota(strategies["total"]),
        "Active strategies": format_quota(strategies["active"]),
        "Min frequency": _format_frequency(strategies["minFrequencyMinutes"]),
        "Live trading": "enabled" if live_trading["enabled"] else "disabled",
    }

    if live_trading["enabled"] and (budget := _format_budget_quota(live_trading["budgetUsd"])):
        rows["Live budget"] = budget

    rows.update(
        {
            "Backtest hours": format_quota(backtests["hours"], "resets"),
            "Backtest min age": _format_days(backtests["minAgeDays"]),
            "Builds this hour": format_quota(builds["hourly"], "next slot"),
            "Builds in progress": format_quota(builds["inProgress"]),
            "Max upload size": ui.format_size(builds["maxUploadBytes"]),
        }
    )

    ui.details(rows)
    ui.result({"usage": data})


def instruments(
    broker: Annotated[str | None, typer.Option(help="Filter by broker name, e.g. binance.")] = None,
    json_output: JsonOption = False,
) -> None:
    """List tradeable instruments."""
    items = StraufiClient().list_instruments()

    if broker is not None:
        brokers = sorted({item["broker"] for item in items})
        items = [item for item in items if item["broker"] == broker.lower()]
        if not items:
            ui.warning(f"No instruments found for {broker}. Available brokers: {', '.join(brokers)}.")

    items.sort(key=lambda i: (i["broker"], i["base"], i["quote"]))

    if items:
        ui.table(
            ["Instrument", "Broker"],
            [[f"{item['base']}/{item['quote']}", item["broker"]] for item in items],
            ids=False,
        )

    ui.result({"instruments": items})
