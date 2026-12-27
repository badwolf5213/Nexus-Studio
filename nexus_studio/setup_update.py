# SPDX-License-Identifier: GPL-2.0-or-later
"""Update a Nexus that Setup put in Program Files, where only an administrator may change files.

Nexus downloads the Setup of the new version to the user's own folder and checks it against the signed
list. Windows then asks for permission. Setup says ``ready``, waits until this Nexus has closed (``go``),
installs, and opens Nexus again. If the answer is no, Setup ends and this Nexus simply stays open.
See build_files/standalone/nexus-setup.iss for the other half.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import threading

from .start_check import _running
from .update_install import _environment, _read, _remove
from .updates import NOTE, PREPARED, PRODUCT, WORK, UpdateError, download

SETUP, UNINSTALLER = "Nexus-Setup.exe", "unins000.exe"


def by_setup(install: Path | None) -> bool:
    return install is not None and (install / UNINSTALLER).is_file()


def home() -> Path:
    return Path(os.environ["LOCALAPPDATA"]) / "Aurora Systems" / "Nexus Studio" / "Updates"


def _sum(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def prepare(release, place: Path, progress, cancel: threading.Event) -> Path:
    work = place / (WORK + secrets.token_hex(4))
    try:
        work.mkdir(parents=True)
        (work / NOTE).write_text(json.dumps({"product": PRODUCT, "pid": os.getpid()}), encoding="utf-8")
        if shutil.disk_usage(work).free < release.size * 8:
            raise UpdateError("There is not enough free space on this drive for the update.")
        megabytes = release.size / 1048576
        download(release, work / SETUP, lambda got: progress(
            f"Downloading {got / 1048576:.0f} of {megabytes:.0f} MB", got / release.size), cancel)
        (work / PREPARED).write_text(json.dumps({"revision": release.revision, "sha256": release.sha256}), encoding="utf-8")
        return work
    except BaseException as error:
        _remove(work)
        if isinstance(error, OSError):
            raise UpdateError("The new version could not be saved on this drive.") from error
        raise


def find_prepared(release, place: Path) -> Path | None:
    for work in place.glob(WORK + "*"):
        if (_read(work / PREPARED).get("revision") == release.revision and not (work / "go").exists()
                and (work / SETUP).is_file() and _sum(work / SETUP) == release.sha256):
            return work
    return None


def tidy(place: Path, keep: Path | None = None) -> None:
    for work in list(place.glob(WORK + "*")):
        note = _read(work / NOTE)
        if (work != keep and note.get("product") == PRODUCT
                and (note.get("pid") == os.getpid() or not _running(note.get("pid")))):
            _remove(work)


def start(work: Path, release):
    """Start Setup. It shows only its progress, and changes nothing before ``go``."""
    if _sum(work / SETUP) != release.sha256:
        raise OSError("The downloaded Setup was changed")
    for name in ("ready", "go", "stop"):
        (work / name).unlink(missing_ok=True)
    return subprocess.Popen([str(work / SETUP), "/SILENT", "/NORESTART", f"/NEXUSUPDATE={work}"], cwd=work,
                            env=_environment())
