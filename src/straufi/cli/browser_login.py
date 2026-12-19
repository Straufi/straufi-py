"""Browser login flow using a localhost redirect and PKCE (RFC 7636, S256).

Opens `/cli/authorize` with a PKCE challenge, state token, and ephemeral callback port.
Once authorized, the browser redirects to `http://127.0.0.1:<port>/callback?code=...`,
and we exchange the one-time code and local verifier for API tokens.
"""

import base64
import hashlib
import html
import secrets
import time
import webbrowser
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qsl, urlencode, urlsplit

from straufi.cli import http
from straufi.lib.errors import StraufiError

_TIMEOUT = 5 * 60  # Seconds to wait for browser authorization.


class LoginError(StraufiError):
    pass


def _generate_pkce_pair() -> tuple[str, str]:
    """Generate a PKCE `(verifier, challenge)` pair."""
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode()).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
    return verifier, challenge


def login(show_url: Callable[[str, bool], None], open_browser: bool = True) -> http.Tokens:
    """Run the browser login flow and invoke `show_url(url, opened)` before waiting."""
    verifier, challenge = _generate_pkce_pair()
    state = secrets.token_urlsafe(32)

    with _CallbackServer(state, exchange=lambda code: http.exchange_cli_code(code, verifier)) as server:
        query = urlencode({"port": server.port, "state": state, "code_challenge": challenge})
        full_url = f"{http.get_webapp_url()}/cli/authorize?{query}"
        opened = open_browser and webbrowser.open(full_url)
        show_url(full_url, opened)
        return server.wait(_TIMEOUT)


class _CallbackServer(HTTPServer):
    """Temporary HTTP server listening on 127.0.0.1 for the OAuth callback."""

    def __init__(self, state: str, exchange: Callable[[str], http.Tokens]) -> None:
        # Bind to 127.0.0.1 explicitly to match the webapp redirect target.
        super().__init__(("127.0.0.1", 0), _CallbackHandler)
        self.state = state
        self.exchange = exchange
        self.outcome: http.Tokens | StraufiError | None = None

    @property
    def port(self) -> int:
        return self.server_address[1]

    def wait(self, timeout: float) -> http.Tokens:
        deadline = time.monotonic() + timeout

        while self.outcome is None:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise LoginError("Timed out waiting for browser login.")

            self.timeout = min(remaining, 0.5)  # Poll deadline between handle_request() calls.
            self.handle_request()

        if isinstance(self.outcome, StraufiError):
            raise self.outcome

        return self.outcome


class _CallbackHandler(BaseHTTPRequestHandler):
    server: _CallbackServer  # pyright: ignore[reportIncompatibleVariableOverride]
    timeout = 1  # Prevent speculative browser connections from blocking the server.

    def do_GET(self) -> None:
        parsed = urlsplit(self.path)
        if parsed.path != "/callback":
            return self._send_html(404, "Not found", "This page doesn't exist.")

        params = dict(parse_qsl(parsed.query))
        if not secrets.compare_digest(params.get("state", ""), self.server.state):
            # Ignore callbacks from stale or unrelated login attempts.
            return self._send_html(
                400, "Login failed", "This link belongs to another login attempt. Run `straufi login` again."
            )

        if error := params.get("error"):
            message = "Login denied." if error == "access_denied" else f"Login failed ({error})."
            return self._fail_login(
                message, "Straufi CLI was not authorized. You can close this tab.", "Login canceled"
            )

        if not (code := params.get("code")):
            return self._fail_login(
                "Login failed because no authorization code was received.",
                "No authorization code received. Run `straufi login` again.",
            )

        # Exchange before responding so the browser page reflects the final result.
        try:
            self.server.outcome = self.server.exchange(code)
        except StraufiError as e:
            return self._fail_login(f"Login failed: {e}", f"{e} Run `straufi login` again.")

        self._send_html(200, "Logged in", "You're logged in to the Straufi CLI. You can close this tab.")

    def _fail_login(self, error: str, page_message: str, title: str = "Login failed") -> None:
        self.server.outcome = LoginError(error)
        self._send_html(400, title, page_message)

    def log_message(self, format: str, *args: object) -> None:
        pass  # Suppress default request logging.

    def _send_html(self, status: int, title: str, message: str) -> None:
        body = _PAGE.format(title=html.escape(title), message=html.escape(message)).encode()

        self.send_response(status)
        self.send_header("content-type", "text/html; charset=utf-8")
        self.send_header("content-length", str(len(body)))
        self.send_header("cache-control", "no-store")
        self.send_header("referrer-policy", "no-referrer")
        self.end_headers()
        self.wfile.write(body)


_PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} · Straufi</title>
<style>
  :root {{ color-scheme: light dark; font-family: system-ui, sans-serif; }}
  body {{ display: grid; place-items: center; min-height: 100vh; margin: 0; padding: 0 16px; }}
  main {{ max-width: 28rem; text-align: center; }}
</style>
</head>
<body><main><h1>{title}</h1><p>{message}</p></main></body>
</html>
"""
