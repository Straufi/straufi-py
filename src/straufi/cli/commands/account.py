from typing import Annotated

import typer

from straufi.cli import ui
from straufi.cli.client import StraufiClient
from straufi.cli.models import Quota
from straufi.cli.options import JsonOption


def remaining_quota(quota: Quota) -> int | None:
    """Return remaining quota units, or None if unlimited."""
    limit = quota.get("limit")
    return None if limit is None else max(limit - quota["used"], 0)


def format_quota(quota: Quota, reset_label: str) -> str:
    limit = quota.get("limit")
    if limit is None:
        return f"{quota['used']:,} used, unlimited"

    remaining = max(limit - quota["used"], 0)
    text = f"{quota['used']:,} used, {remaining:,} left of {limit:,}"

    # Only show the next rolling build slot when the hourly quota is exhausted.
    if quota.get("resetsAt") and (reset_label == "resets" or not remaining):
        text += f", {reset_label} at {ui.format_time(quota.get('resetsAt'))}"

    return text


def usage(json_output: JsonOption = False) -> None:
    """Show plan quota usage and reset times."""
    data = StraufiClient().get_usage()

    ui.details(
        {
            "Backtest hours": format_quota(data["backtestHours"], "resets"),
            "Builds this hour": format_quota(data["builds"], "next slot"),
        }
    )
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
