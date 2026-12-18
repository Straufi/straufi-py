import base64
import json
from datetime import UTC, datetime, timedelta

import keyring
import pytest
from keyring.backends import fail
from typer.testing import CliRunner

from straufi.cli import app
from straufi.cli.api import api
from straufi.cli.auth import auth, credentials

runner = CliRunner()


def make_jwt(email: str, expires_in: timedelta) -> str:
    exp = int((datetime.now(UTC) + expires_in).timestamp())
    payload = json.dumps({"email": email, "exp": exp}).encode()
    encoded = base64.urlsafe_b64encode(payload).rstrip(b"=").decode()
    return f"header.{encoded}.sig"


def make_tokens(refresh_token: str = "refresh-1", expires_in: timedelta = timedelta(minutes=15)) -> api.Tokens:
    return api.Tokens(
        access_token=make_jwt("jane@straufi.com", expires_in),
        refresh_token=refresh_token,
        refresh_token_expires_at=datetime.now(UTC) + timedelta(days=30),
    )


def test_straufi_token_env_takes_precedence(monkeypatch):
    monkeypatch.setenv("STRAUFI_TOKEN", " ci-token ")
    assert auth.access_token() == "ci-token"


def test_keyring_login_refresh_and_logout(monkeypatch, config_dir, memory_keyring):
    tokens = make_tokens("refresh-1")
    saved, previous = auth.login(tokens)

    assert previous is None
    assert saved.email == "jane@straufi.com"
    assert not (config_dir / "credentials.json").exists()
    assert auth.access_token() == tokens.access_token

    # Expiring token triggers a refresh.
    auth.login(make_tokens("refresh-2", expires_in=timedelta(seconds=30)))
    refreshed = make_tokens("refresh-3")
    monkeypatch.setattr(api, "refresh", lambda rt: refreshed)

    assert auth.access_token() == refreshed.access_token
    assert credentials.load().refresh_token == "refresh-3"  # pyright: ignore[reportOptionalMemberAccess]

    # Logout removes credentials.
    monkeypatch.setattr(api, "sign_out", lambda rt: None)
    result = runner.invoke(app, ["logout"])
    assert result.exit_code == 0 and "Logged out" in result.output
    assert memory_keyring.passwords == {}
    assert auth.access_token() is None


def test_file_fallback_when_keyring_unavailable(config_dir):
    keyring.set_keyring(fail.Keyring())
    tokens = make_tokens("refresh-1")
    saved, _ = auth.login(tokens)

    path = config_dir / "credentials.json"
    assert saved.storage == credentials.Storage.FILE
    assert path.stat().st_mode & 0o777 == 0o600
    assert auth.access_token() == tokens.access_token

    auth.logout()
    assert not path.exists()


def test_revoked_refresh_token_clears_session(monkeypatch):
    auth.login(make_tokens("refresh-1", expires_in=timedelta(seconds=30)))

    def fail_refresh(_):
        raise api.GatewayError("Revoked", status=401)

    monkeypatch.setattr(api, "refresh", fail_refresh)

    with pytest.raises(auth.SessionExpiredError):
        auth.access_token()

    assert credentials.load() is None


def test_legacy_credentials_ignored(config_dir):
    config_dir.mkdir(parents=True)
    (config_dir / "credentials.json").write_text('{"token": "old"}')
    assert credentials.load() is None
