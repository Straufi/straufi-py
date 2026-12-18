import base64
import json
import os
import sys
import tempfile
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from functools import cached_property
from pathlib import Path
from typing import Any

from ..api import api
from . import keyring
from .errors import CredentialsError

REFRESH_MARGIN = timedelta(seconds=60)
"""Refresh access tokens when they expire within this window."""


class Storage(StrEnum):
    """Where credentials are stored (system keyring or credentials.json)."""

    KEYRING = "keyring"
    FILE = "file"


def config_dir() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "straufi"


def credentials_path() -> Path:
    return config_dir() / "credentials.json"


@dataclass
class Credentials:
    access_token: str | None
    refresh_token: str
    refresh_token_expires_at: datetime
    logged_in_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    storage: Storage = Storage.KEYRING

    @classmethod
    def from_tokens(cls, tokens: api.Tokens) -> "Credentials":
        return cls(tokens.access_token, tokens.refresh_token, tokens.refresh_token_expires_at)

    @property
    def expires_soon(self) -> bool:
        exp = self._claims.get("exp")
        if not isinstance(exp, int | float):
            return True
        return datetime.fromtimestamp(exp, UTC) - datetime.now(UTC) < REFRESH_MARGIN

    @property
    def email(self) -> str | None:
        email = self._claims.get("email")
        return email if isinstance(email, str) else None

    @cached_property
    def _claims(self) -> dict[str, Any]:
        """Decode JWT payload claims without verifying the signature."""
        try:
            payload = (self.access_token or "").split(".")[1]
            padded = payload + "=" * (-len(payload) % 4)
            claims = json.loads(base64.urlsafe_b64decode(padded))
            return claims if isinstance(claims, dict) else {}
        except (IndexError, ValueError):
            return {}


def _write_private_file(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")  # Created with 0600
    with os.fdopen(fd, "w") as f:
        f.write(content)
    os.replace(temporary, path)


def save(credentials: Credentials) -> Credentials:
    """Save credentials to the configured storage, falling back to credentials.json if keyring fails."""
    payload = {
        "refresh_token": credentials.refresh_token,
        "refresh_token_expires_at": credentials.refresh_token_expires_at.isoformat(),
        "logged_in_at": credentials.logged_in_at.isoformat(),
    }
    path = credentials_path()

    # Store as two keyring entries to stay under Windows' ~1280-char limit per secret.
    # Write the refresh token first so a crash between writes can still recover via refresh.
    if credentials.storage == Storage.KEYRING and keyring.set(json.dumps(payload), credentials.access_token or ""):
        path.unlink(missing_ok=True)
        return credentials

    credentials.storage = Storage.FILE
    keyring.delete()  # Remove any partial keyring entries.
    _write_private_file(path, json.dumps({**payload, "access_token": credentials.access_token}))
    return credentials


def remove() -> None:
    keyring.delete()
    credentials_path().unlink(missing_ok=True)


def load() -> Credentials | None:
    """Load credentials from credentials.json if present, otherwise from the system keyring."""
    try:
        if credentials_path().exists():
            data = json.loads(credentials_path().read_text())
            storage = Storage.FILE
        elif entries := keyring.get():
            refresh_entry, access_token = entries
            data = {**json.loads(refresh_entry), "access_token": access_token}
            storage = Storage.KEYRING
        else:
            return None

        return Credentials(
            access_token=data["access_token"],
            refresh_token=data["refresh_token"],
            refresh_token_expires_at=datetime.fromisoformat(data["refresh_token_expires_at"]),
            logged_in_at=datetime.fromisoformat(data["logged_in_at"]),
            storage=storage,
        )
    except (OSError, ValueError, KeyError, TypeError):  # Ignore unreadable or legacy formats.
        return None


def load_or_none() -> Credentials | None:
    """Load credentials, returning None if they cannot be read."""
    try:
        return load()
    except CredentialsError:
        return None


@contextmanager
def lock() -> Generator[None]:
    """Acquire an exclusive file lock around credential reads, refreshes, and writes."""
    path = config_dir() / "credentials.lock"
    path.parent.mkdir(parents=True, exist_ok=True)

    with open(path, "a+b") as f:
        if sys.platform == "win32":
            import msvcrt

            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(f, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(f, fcntl.LOCK_UN)
