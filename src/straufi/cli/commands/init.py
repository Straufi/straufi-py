import os
import re
from importlib import resources
from pathlib import Path
from string import Template

import typer

from ... import __version__
from ...lib.errors import StraufiError
from .. import ui
from ..api import get_webapp_url
from ..api.client import StrategyMode, StraufiClient
from ..local import environment, git


def _get_project_name(directory: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", directory.lower()).strip("-") or "strategy"


def _get_class_name(directory: str) -> str:
    name = "".join(word.capitalize() for word in re.split(r"[^A-Za-z0-9]+", directory) if word)
    if not name or name[0].isdigit():
        name = "Strategy" + name
    return name


def _create_repository(path: Path) -> bool:
    """Initialize a git repository and make an initial commit. Returns True if committed."""
    if not git.is_available():
        ui.warning("git is not installed; skipping repository setup.")
        return False
    if git.is_inside_repository(path):
        ui.info(f"{path} is already inside a git repository; skipping git init.")
        return False

    try:
        git.init(path)
    except git.GitError as e:
        ui.warning(str(e))
        return False
    try:
        git.commit_all(path, "Initial commit")
    except git.GitError as e:
        ui.warning(f"Initialized git repository, but failed to commit: {e}")
        return False

    ui.success("Initialized git repository with initial commit")
    return True


def _get_cd_target(path: Path) -> str | None:
    """Return a relative path for `cd`, or None if already in `path`."""
    if path == Path.cwd().resolve():
        return None
    try:
        return os.path.relpath(path)
    except ValueError:  # Different drive on Windows.
        return str(path)


def run(
    path: Path,
    name: str | None = None,
    mode: StrategyMode = StrategyMode.PAPER,
    install: bool = True,
    create_repository: bool = True,
) -> None:
    path = path.resolve()
    if path.exists() and (not path.is_dir() or any(path.iterdir())):
        raise StraufiError(f"{path} already exists and is not empty")

    with ui.spinner("Creating strategy"):
        strategy = StraufiClient().create_strategy(name or path.name, mode)

    variables = {
        "project_name": _get_project_name(path.name),
        "class_name": _get_class_name(path.name),
        "strategy_id": strategy["id"],
        "straufi_version": __version__,
    }
    templates = resources.files(__package__) / ".." / "templates"
    path.mkdir(parents=True, exist_ok=True)
    for template, target in [
        ("pyproject.toml.tmpl", "pyproject.toml"),
        ("README.md.tmpl", "README.md"),
        ("AGENTS.md.tmpl", "AGENTS.md"),
        ("strategy.py.tmpl", "strategy.py"),
        ("gitignore.tmpl", ".gitignore"),
    ]:
        content = Template((templates / template).read_text()).substitute(variables)
        (path / target).write_text(content)

    url = f"{get_webapp_url()}/strategies/{strategy['id']}"
    ui.success(f"Created strategy {strategy['displayName']} ({mode}) in {path}")
    ui.info(f"View at {url}")

    run = "straufi"
    install_error: environment.SetupError | None = None
    if install:
        manager = environment.detect_manager()
        try:
            with ui.spinner(f"Installing dependencies with {manager}"):
                environment.create(path, manager)
        except environment.SetupError as e:
            install_error = e
            ui.error(str(e))
            ui.info("Created the project, but you'll need to install its dependencies manually.")
        else:
            ui.success("Created virtual environment in .venv")
            run = environment.run_hint(manager)

    # Commit after installing so the lockfile is included.
    committed = _create_repository(path) if create_repository else False

    output = {"strategy": strategy, "url": url, "path": str(path), "installed": install, "committed": committed}
    if install_error:
        ui.result({**output, "installed": False, "error": {"message": str(install_error)}})
        raise typer.Exit(1)

    ui.result(output)
    ui.info("\nNext steps:")
    if cd_target := _get_cd_target(path):
        ui.info(f"  cd {cd_target}")
    ui.info("  Edit strategy.py")
    ui.info(f"  {run} build")
    ui.info(f"  {run} backtest")
