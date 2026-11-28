import shutil
import subprocess
from pathlib import Path

from ...lib.errors import StraufiError


class GitError(StraufiError):
    pass


def is_available() -> bool:
    return shutil.which("git") is not None


def is_inside_repository(path: Path) -> bool:
    """Whether the directory is already part of a git work tree, e.g. a monorepo."""
    try:
        result = subprocess.run(["git", "rev-parse", "--is-inside-work-tree"], cwd=path, capture_output=True, text=True)
    except OSError:
        return False
    return result.returncode == 0 and result.stdout.strip() == "true"


def _run(path: Path, *args: str) -> None:
    command = ["git", *args]
    try:
        result = subprocess.run(command, cwd=path, capture_output=True, text=True)
    except OSError as e:
        raise GitError(f"Could not run {' '.join(command)}: {e}") from None
    if result.returncode != 0:
        output = (result.stderr or result.stdout).strip()
        raise GitError(f"Could not run {' '.join(command)}:\n{output}")


def init(path: Path) -> None:
    _run(path, "init")


def commit_all(path: Path, message: str) -> None:
    _run(path, "add", "--all")
    _run(path, "commit", "--message", message)
