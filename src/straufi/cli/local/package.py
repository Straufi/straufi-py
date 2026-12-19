"""Project packaging into a reproducible gzipped tarball."""

import gzip
import hashlib
import io
import os
import tarfile
from collections.abc import Iterator
from dataclasses import dataclass
from fnmatch import fnmatch
from pathlib import Path

from pathspec import GitIgnoreSpec

from straufi.cli.local.project import Project, ProjectError

EXCLUDED_DIRS = {
    ".git",
    ".hg",
    ".venv",
    "venv",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".idea",
    ".vscode",
    "node_modules",
    "dist",
    "build",
    ".ipynb_checkpoints",
}
EXCLUDED_FILES = {".DS_Store"}
EXCLUDED_SUFFIXES = {".pyc", ".pyo", ".pyd"}
SECRET_PATTERNS = ("*.pem", "*.key", "credentials*", "id_rsa*", "*.p12")

MAX_ARCHIVE_BYTES = 20 * 1024 * 1024
MAX_SOURCE_BYTES = 200 * 1024 * 1024
MAX_SOURCE_FILES = 5000

Ignores = tuple[tuple[Path, GitIgnoreSpec], ...]


@dataclass
class Package:
    files: list[str]
    data: bytes
    sha256: str


def _is_ignored(path: Path, ignores: Ignores) -> bool:
    suffix = "/" if path.is_dir() else ""
    return any(spec.match_file(path.relative_to(root).as_posix() + suffix) for root, spec in ignores)


def _is_excluded(path: Path) -> bool:
    if path.is_dir():
        return path.name in EXCLUDED_DIRS or (path / "pyvenv.cfg").exists()
    return path.name in EXCLUDED_FILES or path.suffix in EXCLUDED_SUFFIXES or path.name.startswith(".env")


def _walk_project_files(directory: Path, root: Path, ignores: Ignores) -> Iterator[Path]:
    gitignore = directory / ".gitignore"
    if gitignore.is_file():
        spec = GitIgnoreSpec.from_lines(gitignore.read_text().splitlines())
        ignores = (*ignores, (directory, spec))

    for path in sorted(directory.iterdir()):
        if _is_excluded(path) or _is_ignored(path, ignores):
            continue

        if path.is_symlink():
            raise ProjectError(f"Cannot package symbolic link {path.relative_to(root)}.")

        if path.is_dir():
            yield from _walk_project_files(path, root, ignores)
        elif path.is_file():
            yield path


def collect_files(project: Project) -> list[Path]:
    """Return sorted project files, excluding virtualenvs, caches, secrets, and gitignored paths."""
    files = list(_walk_project_files(project.path, project.path, ()))

    if len(files) > MAX_SOURCE_FILES:
        raise ProjectError(f"Project contains {len(files)} files (maximum is {MAX_SOURCE_FILES}).")

    if sum(path.stat().st_size for path in files) > MAX_SOURCE_BYTES:
        raise ProjectError(
            f"Project exceeds the {MAX_SOURCE_BYTES // 1024 // 1024} MB size limit. "
            "Remove large files or add them to .gitignore."
        )

    return files


def secret_files(project: Project, files: list[Path]) -> list[str]:
    """Return relative paths of files that look like secrets."""
    return [
        path.relative_to(project.path).as_posix()
        for path in files
        if any(fnmatch(path.name, pattern) for pattern in SECRET_PATTERNS)
    ]


def _make_tar_info(path: Path, name: str) -> tarfile.TarInfo:
    info = tarfile.TarInfo(name)
    info.size = path.stat().st_size
    info.mode = 0o755 if os.access(path, os.X_OK) else 0o644
    return info


def build_package(project: Project, files: list[Path]) -> Package:
    buffer = io.BytesIO()

    # Use GzipFile with mtime=0 for reproducible archives.
    with (
        gzip.GzipFile(filename="", mode="wb", fileobj=buffer, mtime=0) as compressed,
        tarfile.open(fileobj=compressed, mode="w") as archive,
    ):
        for path in files:
            relative_name = path.relative_to(project.path).as_posix()
            with path.open("rb") as content:
                archive.addfile(_make_tar_info(path, relative_name), content)

    data = buffer.getvalue()
    if len(data) > MAX_ARCHIVE_BYTES:
        raise ProjectError(
            f"Compressed archive is {len(data) // 1024 // 1024} MB (maximum is "
            f"{MAX_ARCHIVE_BYTES // 1024 // 1024} MB). Remove large files or add them to .gitignore."
        )

    names = [path.relative_to(project.path).as_posix() for path in files]
    return Package(files=names, data=data, sha256=hashlib.sha256(data).hexdigest())
