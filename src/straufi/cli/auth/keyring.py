from contextlib import suppress

from .errors import CredentialsError

KEYRING_SERVICE = "straufi"


def get() -> tuple[str, str | None] | None:
    """Return `(refresh_entry, access_token)` from the keyring, or None if not stored."""
    import keyring
    from keyring.errors import KeyringError, NoKeyringError

    try:
        refresh_entry = keyring.get_password(KEYRING_SERVICE, "refresh_token")
        access_token = keyring.get_password(KEYRING_SERVICE, "access_token")
    except NoKeyringError:
        return None
    except KeyringError as e:
        raise CredentialsError(f"Could not read credentials from the system keyring: {e}") from None
    return (refresh_entry, access_token) if refresh_entry is not None else None


def set(refresh_entry: str, access_token: str) -> bool:
    """Store credentials in the keyring. Return False if no usable keyring is available."""
    import keyring
    from keyring.errors import KeyringError

    try:
        keyring.set_password(KEYRING_SERVICE, "refresh_token", refresh_entry)
        keyring.set_password(KEYRING_SERVICE, "access_token", access_token)
        return True
    except KeyringError:
        return False


def delete() -> None:
    import keyring
    from keyring.errors import KeyringError

    for entry in ("refresh_token", "access_token"):
        with suppress(KeyringError):  # Entry missing or no keyring available.
            keyring.delete_password(KEYRING_SERVICE, entry)
