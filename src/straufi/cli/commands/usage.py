from ...lib.errors import StraufiError
from .. import ui
from ..api import StraufiClient
from ..models import Quota


def run() -> None:
    """Display plan quota usage and reset times."""
    usage = StraufiClient().get_usage()
    if usage is None:
        raise StraufiError("Usage reporting is not available yet. Check the billing page in the web app.")

    ui.details(
        {
            "Backtest hours": format_quota(usage["backtestHours"], "resets"),
            "Builds this hour": format_quota(usage["builds"], "next slot"),
        }
    )
    ui.result({"usage": usage})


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
