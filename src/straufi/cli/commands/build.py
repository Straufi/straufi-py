import time
from pathlib import Path
from typing import Annotated

import typer

from straufi.cli import http, ui
from straufi.cli.client import StraufiClient
from straufi.cli.commands import account
from straufi.cli.local import package, project
from straufi.cli.models import Build, BuildStatus
from straufi.cli.options import JsonOption, ProjectOption
from straufi.lib.errors import StraufiError

POLL_SECONDS = 2.0

_WAITING_MESSAGES = {
    BuildStatus.QUEUED: "Waiting for a builder",
    BuildStatus.BUILDING: "Building your code",
}


def _prepare_package(found: project.Project) -> package.Package:
    """Validate the project and build a reproducible source archive."""
    with ui.spinner(f"Checking {found.entrypoint}"):
        warnings = project.check_project(found)
        loaded = project.load_strategy(found)

    instruments = ", ".join(str(instrument) for instrument in loaded.config.instruments.values())
    ui.success(f"Checked {found.entrypoint}, trades {instruments}")

    for warning in warnings:
        ui.warning(warning)

    with ui.spinner("Packaging"):
        files = package.collect_files(found)
        packaged = package.build_package(found, files)

    ui.success(f"Packaged {len(files)} files ({ui.format_size(len(packaged.data))})")

    if secrets := package.secret_files(found, files):
        ui.warning(f"Potential secret files included: {', '.join(secrets)}. Add them to .gitignore to exclude them.")

    return packaged


def _find_matching_build(client: StraufiClient, found: project.Project, packaged: package.Package) -> Build | None:
    """Return an existing build matching the current archive checksum and Python version, if any."""
    py_version = project.python_version()
    for existing in client.list_builds(found.strategy_id, BuildStatus.AVAILABLE):
        if existing.get("uploadChecksum") == packaged.sha256 and existing.get("pythonVersion") == py_version:
            return existing
    return None


def _wait_for_build(client: StraufiClient, current: Build) -> Build:
    started = time.monotonic()

    try:
        with ui.spinner("Waiting for a builder") as update:
            while current["status"] in _WAITING_MESSAGES:
                elapsed = ui.format_duration(time.monotonic() - started)
                update(f"{_WAITING_MESSAGES[current['status']]} ({elapsed})")
                time.sleep(POLL_SECONDS)
                current = client.get_build(current["id"])
    except KeyboardInterrupt:
        client.cancel_build(current["id"])
        ui.warning(f"Canceled build {current['id']}")
        raise typer.Exit(130) from None

    if current["status"] != BuildStatus.AVAILABLE:
        reason = current.get("failureMessage") or current.get("failureReason") or current["status"]
        raise StraufiError(f"Build {current['id']} failed: {reason}")

    ui.success(f"Built {current['id']} in {ui.format_duration(time.monotonic() - started)}")
    return current


def _check_quota(client: StraufiClient, package_size: int) -> None:
    """Check build quotas and upload size before uploading."""
    try:
        usage = client.get_usage()
    except http.GatewayError:
        return  # Let Straufi enforce quota if the usage endpoint fails.

    builds = usage["builds"]
    hourly = builds["hourly"]
    if account.remaining_quota(hourly) == 0:
        resets_at = hourly.get("resetsAt")
        frees_up = f". Next slot opens at {ui.format_time(resets_at)}" if resets_at else ""
        raise StraufiError(f"Hourly build limit reached ({hourly.get('limit')} builds){frees_up}.")

    in_progress = builds["inProgress"]
    if account.remaining_quota(in_progress) == 0:
        raise StraufiError(
            f"Concurrent build limit reached ({in_progress.get('limit')} in progress). "
            "Wait for a running build to finish."
        )

    max_upload = builds["maxUploadBytes"]
    if max_upload and package_size > max_upload:
        raise StraufiError(
            f"Package size ({ui.format_size(package_size)}) exceeds the {ui.format_size(max_upload)} upload limit."
        )


def build(
    path: ProjectOption = Path("."),
    dry_run: Annotated[bool, typer.Option(help="Validate and list files without uploading or building.")] = False,
    json_output: JsonOption = False,
) -> None:
    """Package and build the strategy on Straufi."""
    found = project.find_project(path)
    packaged = _prepare_package(found)
    package_info = {"files": packaged.files, "checksum": packaged.sha256, "sizeBytes": len(packaged.data)}

    if dry_run:
        for file in packaged.files:
            ui.info(f"  {file}")
        ui.result({"build": None, "reused": False, **package_info})
        return

    client = StraufiClient()

    with ui.spinner("Checking for existing build"):
        existing = _find_matching_build(client, found, packaged)

    if existing is not None:
        ui.success(f"No changes since build {existing['id']}")
        ui.result({"build": existing, "reused": True, **package_info})
        return

    with ui.spinner("Checking build quota"):
        _check_quota(client, len(packaged.data))

    with ui.spinner("Uploading"):
        created = client.create_build(found.strategy_id)
        http.upload(created["uploadUrl"], created["uploadHeaders"], packaged.data)
        committed = client.commit_build(
            created["build"]["id"],
            project.build_manifest(found),
            packaged.sha256,
            len(packaged.data),
            project.python_version(),
        )

    ui.success(f"Uploaded {ui.format_size(len(packaged.data))}")
    built = _wait_for_build(client, committed)
    ui.result({"build": built, "reused": False, **package_info})
