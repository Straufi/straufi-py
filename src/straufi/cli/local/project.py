import importlib
import re
import subprocess
import sys
import tomllib
import traceback
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from straufi.config import Config
from straufi.lib import runtime
from straufi.lib.errors import StraufiError
from straufi.strategy import Strategy

_ENTRYPOINT_PATTERN = re.compile(r"^[A-Za-z_][\w.]*:[A-Za-z_]\w*$")
_STRAUFI_DEPENDENCY = re.compile(r"\s*straufi(?![\w.-])", re.IGNORECASE)

LOCKFILES = ("uv.lock", "poetry.lock", "pylock.toml", "requirements.txt")
"""Lockfile names in the order the builder checks them."""

SUPPORTED_PYTHON_VERSIONS = ("3.12", "3.13", "3.14", "3.15")


class ProjectError(StraufiError):
    pass


@dataclass
class Project:
    path: Path
    entrypoint: str
    strategy_id: str
    pyproject: dict[str, Any]

    @property
    def lockfile(self) -> str | None:
        return next((name for name in LOCKFILES if (self.path / name).is_file()), None)


@dataclass
class LoadedStrategy:
    strategy_class: type[Strategy]
    config: Config


def _format_user_traceback(error: BaseException) -> str:
    """Format an exception traceback without internal straufi and importlib frames."""
    noise = (
        "<frozen importlib",
        str(Path(__file__).resolve().parents[1]),
        str(Path(importlib.__file__).parent),
    )
    frames = [frame for frame in traceback.extract_tb(error.__traceback__) if not frame.filename.startswith(noise)]
    lines = traceback.format_list(frames) + traceback.format_exception_only(error)
    return "".join(lines).rstrip()


def _find_pyproject_dir(path: Path) -> Path:
    resolved = path.resolve()
    for directory in (resolved, *resolved.parents):
        if (directory / "pyproject.toml").is_file():
            return directory

    raise ProjectError(
        f"No pyproject.toml found in {resolved} or parent directories. Run `straufi init` to create one."
    )


def find_project(path: Path) -> Project:
    """Locate the nearest ancestor directory containing a valid Straufi pyproject.toml."""
    directory = _find_pyproject_dir(path)
    pyproject_path = directory / "pyproject.toml"

    try:
        pyproject = tomllib.loads(pyproject_path.read_text())
    except tomllib.TOMLDecodeError as e:
        raise ProjectError(f"{pyproject_path} contains invalid TOML: {e}") from None

    settings = pyproject.get("tool", {}).get("straufi")
    if not isinstance(settings, dict):
        raise ProjectError(f"{pyproject_path} is missing a [tool.straufi] section")

    entrypoint = settings.get("entrypoint")
    if not isinstance(entrypoint, str) or not _ENTRYPOINT_PATTERN.match(entrypoint):
        raise ProjectError(f'[tool.straufi] entrypoint must have the form "module:ClassName", got {entrypoint!r}')

    strategy_id = settings.get("id")
    if not isinstance(strategy_id, str) or not strategy_id:
        raise ProjectError(
            f"[tool.straufi] in {pyproject_path} is missing an id. Run `straufi init` to create a strategy."
        )

    return Project(path=directory, entrypoint=entrypoint, strategy_id=strategy_id, pyproject=pyproject)


def python_version() -> str:
    return f"{sys.version_info.major}.{sys.version_info.minor}"


def check_project(project: Project) -> list[str]:
    """Validate project settings and return any non-fatal warnings."""
    if python_version() not in SUPPORTED_PYTHON_VERSIONS:
        raise ProjectError(
            f"Unsupported Python version {python_version()}. Straufi supports {', '.join(SUPPORTED_PYTHON_VERSIONS)}."
        )

    if not _declares_straufi(project):
        raise ProjectError("straufi is missing from project dependencies. Add it to pyproject.toml.")

    if project.lockfile is None:
        return [f"No lockfile found ({', '.join(LOCKFILES)}). Builds may install inconsistent dependency versions."]

    return []


def _declares_straufi(project: Project) -> bool:
    dependencies = [
        *project.pyproject.get("project", {}).get("dependencies", []),
        *project.pyproject.get("tool", {}).get("poetry", {}).get("dependencies", {}),
    ]

    requirements = project.path / "requirements.txt"
    if requirements.is_file():
        dependencies += requirements.read_text().splitlines()

    return any(_STRAUFI_DEPENDENCY.match(dependency) for dependency in dependencies)


def load_strategy(project: Project) -> LoadedStrategy:
    """Import the strategy class and validate its Config."""
    module_name, class_name = project.entrypoint.split(":")
    directories = [str(project.path), str(project.path / "src")]

    try:
        sys.path[:0] = directories
        for name in [m for m in sys.modules if m == module_name or m.startswith(module_name + ".")]:
            del sys.modules[name]
        module = importlib.import_module(module_name)
    except ModuleNotFoundError as e:
        if e.name == module_name.split(".")[0]:
            raise ProjectError(f"Could not find {module_name.replace('.', '/')}.py in {project.path}") from None
        raise ProjectError(f"Failed to import {module_name}:\n{_format_user_traceback(e)}") from None
    except Exception as e:
        raise ProjectError(f"Failed to import {module_name}:\n{_format_user_traceback(e)}") from None
    finally:
        for directory in directories:
            sys.path.remove(directory)

    strategy_class = getattr(module, class_name, None)
    if strategy_class is None:
        raise ProjectError(f"Class {class_name} not found in {module_name}")

    if not (isinstance(strategy_class, type) and issubclass(strategy_class, Strategy)):
        raise ProjectError(f"{class_name} must subclass straufi.Strategy")

    try:
        config = runtime.load_config(strategy_class())
    except StraufiError:
        raise
    except Exception as e:
        raise ProjectError(f"Failed to load config for {class_name}:\n{_format_user_traceback(e)}") from None

    return LoadedStrategy(strategy_class=strategy_class, config=config)


def _run_git(project: Project, *args: str) -> str | None:
    try:
        result = subprocess.run(["git", *args], cwd=project.path, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout.strip() if result.returncode == 0 else None


def build_manifest(project: Project) -> dict[str, Any]:
    """Return build metadata submitted alongside the archive."""
    from straufi import __version__

    result: dict[str, Any] = {"entrypoint": project.entrypoint, "straufi_version": __version__}
    if project.lockfile:
        result["lockfile"] = project.lockfile

    if commit := _run_git(project, "rev-parse", "HEAD"):
        result["git_commit"] = commit
        result["git_dirty"] = bool(_run_git(project, "status", "--porcelain"))

    return result
