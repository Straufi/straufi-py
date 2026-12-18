from .. import auth, ui
from ..api import api, browser_login


def _show_url(url: str, opened: bool) -> None:
    ui.info(
        "Opened your browser to log in. If it didn't open, visit:"
        if opened
        else "Open this URL in your browser to log in:"
    )
    ui.info(f"  {url}\n\nWaiting for authorization... (Ctrl+C to cancel)")


def run(browser: bool):
    credentials, previous = auth.login(browser_login.login(_show_url, open_browser=browser))

    if previous is not None:
        try:
            api.sign_out(previous.refresh_token)
        except api.GatewayError as e:
            ui.warning(f"Could not revoke previous session: {e}")

    if credentials.storage == "file":
        ui.warning(f"No system keyring found; credentials saved to {auth.credentials_path()}.")
    ui.success(f"Logged in as {email}." if (email := credentials.email) else "Logged in.")
    ui.result({"email": credentials.email, "storage": credentials.storage})
