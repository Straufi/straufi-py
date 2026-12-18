from ...lib.errors import StraufiError
from .. import ui
from ..api import StraufiClient
from ..models import Quota


def run() -> None:
    """Shows what the account used of its plan's quotas, and when they reset."""
    usage = StraufiClient().get_usage()
    if usage is None:
        raise StraufiError("Straufi doesn't report your usage yet: see it on the billing page of the webapp.")

    ui.details(
        {
            "Backtest hours": describe(usage["backtestHours"], "resets"),
            "Builds this hour": describe(usage["builds"], "next one frees up"),
        }
    )
    ui.result({"usage": usage})


def left(quota: Quota) -> int | None:
    """What's left of a quota, None when it's unlimited."""
    limit = quota.get("limit")
    return None if limit is None else max(limit - quota["used"], 0)


def describe(quota: Quota, reset: str) -> str:
    limit = quota.get("limit")
    if limit is None:
        return f"{quota['used']:,} used, unlimited"
    remaining = max(limit - quota["used"], 0)
    text = f"{quota['used']:,} used, {remaining:,} left of {limit:,}"
    # Builds free up one by one: when one does only matters once none is left.
    if quota.get("resetsAt") and (reset == "resets" or not remaining):
        text += f", {reset} at {ui.format_time(quota.get('resetsAt'))}"
    return text
