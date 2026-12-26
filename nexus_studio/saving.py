# SPDX-License-Identifier: GPL-2.0-or-later
"""Saving on this computer or somewhere on the network, numbered saves, and a second place for autosaves."""

from __future__ import annotations

import hashlib
import os
import re
import sys
import threading
import uuid
import zipfile
from pathlib import Path

from .auto_recovery import AutoRecoveryEntry, AutoRecoveryStore
from .project_format import MANIFEST_MEMBER

_ANSWER_LIMIT = 4.0  # seconds; Windows itself can wait much longer for a computer that is switched off
_NO_ANSWER = {51, 53, 59, 64, 67, 121, 1203, 1222, 1231, 1232}


class Changed(Exception):
    """The file is not the one that was opened or saved last."""


class Stopped(Exception):
    pass


def on_network(path: Path) -> bool:
    text = os.path.abspath(path)
    if text.startswith("\\\\"):
        return not text.startswith(("\\\\?\\", "\\\\.\\")) or text.upper().startswith("\\\\?\\UNC\\")
    if sys.platform != "win32":
        return False
    import ctypes
    return ctypes.windll.kernel32.GetDriveTypeW(os.path.splitdrive(text)[0] + "\\") == 4


def full_path(path: str | Path) -> Path:
    """The complete path. For a network place this does not ask the network, which could take very long."""
    path = Path(path).expanduser()
    return Path(os.path.abspath(path)) if on_network(path) else path.resolve(strict=False)


def folder_is_there(folder: Path, limit: float = _ANSWER_LIMIT) -> bool:
    if not on_network(folder):
        return folder.is_dir()
    answer = []
    thread = threading.Thread(target=lambda: answer.append(os.path.isdir(folder)), daemon=True)
    thread.start()
    thread.join(limit)
    return bool(answer and answer[0])


def next_number(path: Path) -> Path:
    """House.nexus gives House01.nexus, House01 gives House02. Never a name that is already used."""
    base, digits = re.fullmatch(r"(.*?)(\d*)", path.stem, re.DOTALL).groups()
    highest = int(digits or 0)
    pattern = re.compile(re.escape(base) + r"(\d+)" + re.escape(path.suffix), re.IGNORECASE)
    for name in os.listdir(path.parent):
        found = pattern.fullmatch(name)
        if found and len(found[1]) <= max(len(digits), 2) + 1:  # House20261226 is a date, not a number of House01
            highest = max(highest, int(found[1]))
    return path.with_name(f"{base}{highest + 1:0{max(2, len(digits))}d}{path.suffix}")


def identity(path: Path) -> str | None:
    """Tells two saves of a project apart, reading only its table of contents. None when it cannot be read."""
    try:
        with zipfile.ZipFile(path) as archive:
            return hashlib.sha256(archive.read(MANIFEST_MEMBER)).hexdigest()
    except (OSError, KeyError, ValueError, zipfile.BadZipFile):
        return None


def check_unchanged(path: Path, expected: str | None) -> None:
    if expected is not None and path.exists() and identity(path) != expected:
        raise Changed


def _checksum(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def put(source: Path, target: Path, cancel: threading.Event | None = None, expected: str | None = None) -> None:
    """Copy a finished file. The old one stays complete until the new one has arrived and was checked."""
    check_unchanged(target, expected)
    waiting = target.with_name(f".{target.name}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        with source.open("rb") as read, waiting.open("xb") as write:
            while chunk := read.read(1024 * 1024):
                if cancel is not None and cancel.is_set():
                    raise Stopped
                write.write(chunk)
            write.flush()
            os.fsync(write.fileno())
        if _checksum(waiting) != _checksum(source):
            raise OSError("The file did not arrive correctly.")
        if cancel is not None and cancel.is_set():
            raise Stopped
        check_unchanged(target, expected)
        os.replace(waiting, target)
    finally:
        try:
            waiting.unlink(missing_ok=True)
        except OSError:
            pass


def reason(error: BaseException) -> str:
    code = getattr(error, "winerror", None)
    if isinstance(error, Stopped):
        return "It took too long."
    if code in _NO_ANSWER or isinstance(error, FileNotFoundError):
        return "That place cannot be reached right now. Is the other computer or drive switched on?"
    if code in (86, 1219, 1326):
        return "The other computer wants a user name and password. Open that folder in Windows first."
    if isinstance(error, PermissionError):
        return "You are not allowed to save there, or another program is using the file."
    if code == 112 or getattr(error, "errno", None) == 28:
        return "There is not enough free space there."
    return str(error)


class Autosaves:
    """Every autosave goes to this computer first, and then, if wanted, to a second folder.

    Each computer has a folder of its own there, so nobody's copies are tidied away by somebody else.
    """

    def __init__(self, here: AutoRecoveryStore, folder: str = ""):
        self.here, self.problem = here, ""
        self.folder = Path(folder) / "Nexus Autosave" / _computer() if folder else None
        self.chosen = Path(folder) if folder else None

    def write(self, **payload) -> AutoRecoveryEntry:
        entry = self.here.write(**payload)
        if self.folder is not None:
            try:
                if not folder_is_there(self.chosen):
                    raise FileNotFoundError
                self.folder.mkdir(parents=True, exist_ok=True)
                for path in (entry.snapshot_path, entry.snapshot_path.with_suffix(".json")):
                    put(path, self.folder / path.name)
                self._there().prune()
            except (OSError, ValueError) as error:
                self.problem = reason(error)
        return entry

    def _there(self) -> AutoRecoveryStore:
        return AutoRecoveryStore(self.folder, retention=self.here.retention)

    def entries(self) -> tuple[AutoRecoveryEntry, ...]:
        found = {entry.created_at: entry for entry in self.here.entries()}
        if self.folder is not None and folder_is_there(self.folder):
            for entry in self._there().entries():
                found.setdefault(entry.created_at, entry)
        return tuple(sorted(found.values(), key=lambda entry: entry.created_at, reverse=True))


def _computer() -> str:
    return re.sub(r'[<>:"/\\|?*]', "_", os.environ.get("COMPUTERNAME", "")).strip(". ") or "This computer"
