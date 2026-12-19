import os
import re
from importlib import resources
from pathlib import Path
from string import Template
from typing import Annotated

import typer

from straufi import __version__
from straufi.cli import http, ui
from straufi.cli.client import StraufiClient
from straufi.cli.local import environment, git
from straufi.cli.models import StrategyMode
from straufi.cli.options import JsonOption
from straufi.lib.errors import StraufiError

_TEMPLATE_FILES = (
    ("pyproject.toml.tmpl", "pyproject.toml"),
    ("README.md.tmpl", "README.md"),
    ("AGENTS.md.tmpl", "AGENTS.md"),
    ("strategy.py.tmpl", "strategy.py"),
    ("gitignore.tmpl", ".gitignore"),
)


def _slugify_project_name(directory: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", directory.lower()).strip("-") or "strategy"


def _to_class_name(directory: str) -> str:
    name = "".join(word.capitalize() for word in re.split(r"[^A-Za-z0-9]+", directory) if word)
    if not name or name[0].isdigit():
        name = "Strategy" + name
    return name


def _write_templates(path: Path, variables: dict[str, str]) -> None:
    templates = resources.files("straufi.cli") / "templates"
    path.mkdir(parents=True, exist_ok=True)

    for template_name, target_name in _TEMPLATE_FILES:
        content = Template((templates / template_name).read_text()).substitute(variables)
        (path / target_name).write_text(content)


def _init_git_repo(path: Path) -> bool:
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


def _relative_cd_path(path: Path) -> str | None:
    """Return a relative path for `cd`, or None if already in `path`."""
    if path == Path.cwd().resolve():
        return None
    try:
        return os.path.relpath(path)
    except ValueError:  # Different drive on Windows.
        return str(path)


def init(
    path: Annotated[
        Path, typer.Argument(help="Target directory for the new project (defaults to current directory).")
    ] = Path("."),
    name: Annotated[str | None, typer.Option(help="Strategy name (defaults to directory name).")] = None,
    mode: Annotated[StrategyMode, typer.Option(help="Trading mode (paper or live).")] = StrategyMode.PAPER,
    install: Annotated[bool, typer.Option(help="Create a virtual environment and install dependencies.")] = True,
    create_repository: Annotated[
        bool, typer.Option("--git/--no-git", help="Initialize a git repository and make an initial commit.")
    ] = True,
    json_output: JsonOption = False,
) -> None:
    """Create a new Straufi strategy project."""
    path = path.resolve()
    if path.exists() and (not path.is_dir() or any(path.iterdir())):
        raise StraufiError(f"{path} already exists and is not empty")

    with ui.spinner("Creating strategy"):
        strategy = StraufiClient().create_strategy(name or path.name, mode)

    _write_templates(
        path,
        {
            "project_name": _slugify_project_name(path.name),
            "class_name": _to_class_name(path.name),
            "strategy_id": strategy["id"],
            "straufi_version": __version__,
        },
    )

    url = f"{http.get_webapp_url()}/strategies/{strategy['id']}"
    ui.success(f"Created strategy {strategy['displayName']} ({mode}) in {path}")
    ui.info(f"View at {url}")

    run_prefix = "straufi"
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
            run_prefix = environment.run_hint(manager)

    # Commit after installing so the lockfile is included.
    committed = _init_git_repo(path) if create_repository else False

    output = {
        "strategy": strategy,
        "url": url,
        "path": str(path),
        "installed": install and install_error is None,
        "committed": committed,
    }

    if install_error:
        ui.result({**output, "error": {"message": str(install_error)}})
        raise typer.Exit(1)

    ui.result(output)
    ui.info("\nNext steps:")
    if cd_target := _relative_cd_path(path):
        ui.info(f"  cd {cd_target}")
    ui.info("  Edit strategy.py")
    ui.info(f"  {run_prefix} build")
    ui.info(f"  {run_prefix} backtest")
