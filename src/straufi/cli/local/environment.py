import os
import shutil
import subprocess
import sys
import tomllib
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import tomlkit

from straufi.lib.errors import StraufiError

MANAGERS = ("uv", "poetry", "pip")


class SetupError(StraufiError):
    pass


@dataclass(frozen=True)
class Step:
    description: str
    command: Sequence[str]


def _clean_env() -> dict[str, str]:
    # Strip active venv variables so Poetry and uv create a fresh project environment.
    return {k: v for k, v in os.environ.items() if k not in ("VIRTUAL_ENV", "CONDA_PREFIX")}


def detect_manager() -> str:
    """Return the first available package manager in order of preference (uv, poetry, pip)."""
    for manager in ("uv", "poetry"):
        executable = shutil.which(manager)
        if not executable:
            continue

        try:
            result = subprocess.run([executable, "--version"], env=_clean_env(), capture_output=True, timeout=30)
            if result.returncode == 0:
                return manager
        except (OSError, subprocess.TimeoutExpired):
            pass

    return "pip"


def run_hint(manager: str) -> str:
    """Return the shell command prefix to run `straufi` inside the project venv."""
    if manager == "pip":
        activate = r".venv\Scripts\activate" if sys.platform == "win32" else "source .venv/bin/activate"
        return f"{activate} && straufi"
    return f"{manager} run straufi"


def _install_steps(project: Path, manager: str) -> list[Step]:
    if manager == "uv":
        return [Step("install the dependencies with uv", ["uv", "sync"])]

    if manager == "poetry":
        return [
            Step("configure Poetry", ["poetry", "config", "virtualenvs.in-project", "true", "--local"]),
            Step("install the dependencies with Poetry", ["poetry", "install", "--with", "dev"]),
        ]

    if manager == "pip":
        python = project / ".venv" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
        pyproject = tomllib.loads((project / "pyproject.toml").read_text())
        requirements = [
            *pyproject["project"]["dependencies"],
            *pyproject.get("dependency-groups", {}).get("dev", []),
        ]

        return [
            Step("create the virtual environment", [sys.executable, "-m", "venv", ".venv"]),
            Step("install the dependencies with pip", [str(python), "-m", "pip", "install", *requirements]),
        ]

    raise ValueError(f"Unknown package manager {manager!r}")


def _prepare_for_poetry(project: Path) -> None:
    """Disable Poetry package mode so it only installs dependencies."""
    path = project / "pyproject.toml"
    document = tomlkit.parse(path.read_text())

    poetry = tomlkit.table()
    poetry["package-mode"] = False
    document["tool"]["poetry"] = poetry  # pyright: ignore[reportIndexIssue]

    path.write_text(tomlkit.dumps(document))


def create(project: Path, manager: str) -> None:
    """Create the virtual environment and install project dependencies."""
    project = project.resolve()
    if manager == "poetry":
        _prepare_for_poetry(project)

    for step in _install_steps(project, manager):
        try:
            result = subprocess.run(step.command, cwd=project, env=_clean_env(), capture_output=True, text=True)
        except OSError as e:
            raise SetupError(f"Could not {step.description}: {e}") from None

        if result.returncode != 0:
            output = (result.stderr or result.stdout).strip()
            raise SetupError(f"Could not {step.description} ({' '.join(step.command)}):\n{output}")
