from ...lib.errors import StraufiError


class SessionExpiredError(StraufiError):
    def __init__(self) -> None:
        super().__init__("Your session expired. Run `straufi login` again.")


class CredentialsError(StraufiError):
    """Raised when stored credentials cannot be read."""
