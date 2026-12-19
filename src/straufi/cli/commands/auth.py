from typing import Annotated

import typer

from straufi.cli import auth, browser_login, http, ui
from straufi.cli.options import JsonOption


def _show_url(url: str, opened: bool) -> None:
    ui.info(
        "Opened your browser to log in. If it didn't open, visit:"
        if opened
        else "Open this URL in your browser to log in:"
    )
    ui.info(f"  {url}\n\nWaiting for authorization... (Ctrl+C to cancel)")


def login(
    browser: Annotated[
        bool, typer.Option(help="Open the login page in your browser (use --no-browser to print the URL only).")
    ] = True,
    json_output: JsonOption = False,
) -> None:
    """Log in to Straufi.

    In CI environments, set the STRAUFI_TOKEN environment variable instead.
    """
    creds, previous = auth.login(browser_login.login(_show_url, open_browser=browser))

    if previous is not None:
        try:
            http.sign_out(previous.refresh_token)
        except http.GatewayError as e:
            ui.warning(f"Could not revoke previous session: {e}")

    if creds.storage == "file":
        ui.warning(f"No system keyring found; credentials saved to {auth.credentials_path()}.")

    ui.success(f"Logged in as {email}." if (email := creds.email) else "Logged in.")
    ui.result({"email": creds.email, "storage": creds.storage})


def logout(json_output: JsonOption = False) -> None:
    """Log out of Straufi."""
    creds = auth.logout()
    if creds is None:
        ui.info("You were not logged in.")
        ui.result({"wasLoggedIn": False, "revoked": False})
        return

    try:
        http.sign_out(creds.refresh_token)
        ui.success("Logged out.")
        revoked = True
    except http.GatewayError as e:
        ui.warning(f"Could not revoke session on Straufi: {e}")
        revoked = False

    ui.result({"wasLoggedIn": True, "revoked": revoked})
