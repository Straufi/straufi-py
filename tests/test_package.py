import hashlib
import io
import os
import tarfile

import pytest

from straufi.cli.local.package import build_package, collect_files, secret_files
from straufi.cli.local.project import Project, ProjectError


def make_project(path) -> Project:
    (path / "strategy.py").write_text("code")
    return Project(path=path, entrypoint="strategy:Moon", strategy_id="id", pyproject={})


def collected_names(project: Project) -> list[str]:
    return [p.relative_to(project.path).as_posix() for p in collect_files(project)]


def test_exclusions_and_gitignore(tmp_path):
    project = make_project(tmp_path)
    (tmp_path / ".gitignore").write_text("*.parquet\ndata/\n")

    for name in (
        ".env",
        "module.pyc",
        ".DS_Store",
        ".venv/lib.py",
        "__pycache__/a.pyc",
        "prices.parquet",
        "data/a.csv",
    ):
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text("x")

    assert collected_names(project) == [".gitignore", "strategy.py"]


def test_symlinks_rejected_unless_ignored(tmp_path):
    project = make_project(tmp_path)
    (tmp_path / "link.py").symlink_to("/etc/hosts")

    with pytest.raises(ProjectError, match=r"Cannot package symbolic link link\.py"):
        collect_files(project)

    (tmp_path / ".gitignore").write_text("link.py\n")
    assert collected_names(project) == [".gitignore", "strategy.py"]


def test_secret_files_detected(tmp_path):
    project = make_project(tmp_path)
    (tmp_path / "private.pem").write_text("x")
    (tmp_path / "credentials.json").write_text("x")

    assert secret_files(project, collect_files(project)) == ["credentials.json", "private.pem"]


def test_reproducible_archive_without_machine_metadata(tmp_path):
    project = make_project(tmp_path)
    script = tmp_path / "run.sh"
    script.write_text("x")
    script.chmod(0o775)

    first = build_package(project, collect_files(project))
    os.utime(tmp_path / "strategy.py", (1, 1))
    second = build_package(project, collect_files(project))

    assert first.sha256 == second.sha256 == hashlib.sha256(first.data).hexdigest()

    with tarfile.open(fileobj=io.BytesIO(first.data)) as archive:
        members = {m.name: m for m in archive.getmembers()}
        assert archive.extractfile("strategy.py").read() == b"code"  # pyright: ignore[reportOptionalMemberAccess]

    assert (members["run.sh"].mode, members["strategy.py"].mode) == (0o755, 0o644)
    assert all((m.mtime, m.uid, m.gid, m.uname, m.gname) == (0, 0, 0, "", "") for m in members.values())
