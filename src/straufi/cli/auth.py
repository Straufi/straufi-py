import os
from dataclasses import replace
from datetime import UTC, datetime

from straufi.cli import credentials, http
from straufi.cli.credentials import Credentials, CredentialsError, SessionExpiredError, credentials_path

__all__ = [
    "Credentials",
    "CredentialsError",
    "SessionExpiredError",
    "access_token",
    "credentials_path",
    "login",
    "logout",
]


def access_token() -> str | None:
    """Return a valid access token (refreshing if needed), or None if logged out.

    If `STRAUFI_TOKEN` is set, return it directly without refreshing or saving.
    """
    if token := os.environ.get("STRAUFI_TOKEN", "").strip():
        return token

    creds = credentials.load()
    if creds is None or not creds.expires_soon:
        return creds and creds.access_token

    # Serialize token refreshes across processes because refresh tokens are single-use.
    with credentials.lock():
        # Re-read in case another process already refreshed or logged out.
        creds = credentials.load()
        if creds is None or not creds.expires_soon:
            return creds and creds.access_token

        if creds.refresh_token_expires_at <= datetime.now(UTC):
            credentials.remove()
            raise SessionExpiredError()

        try:
            tokens = http.refresh(creds.refresh_token)
        except http.GatewayError as e:
            if e.status == 401:  # Token was revoked, expired, or reused.
                credentials.remove()
                raise SessionExpiredError() from None
            raise

        refreshed = replace(
            creds,
            access_token=tokens.access_token,
            refresh_token=tokens.refresh_token,
            refresh_token_expires_at=tokens.refresh_token_expires_at,
        )
        return credentials.save(refreshed).access_token


def login(tokens: http.Tokens) -> tuple[Credentials, Credentials | None]:
    """Save new credentials and return `(new, previous)` so the caller can revoke the old session."""
    with credentials.lock():
        previous = credentials.load_or_none()
        saved = credentials.save(Credentials.from_tokens(tokens))
        return saved, previous


def logout() -> Credentials | None:
    """Delete stored credentials and return them so the caller can revoke the session."""
    with credentials.lock():
        previous = credentials.load_or_none()
        credentials.remove()
        return previous
