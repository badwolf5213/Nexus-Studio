# SPDX-License-Identifier: GPL-2.0-or-later
"""Change the installed Nexus: put a new version in place, go back if it does not start, install and remove.

Windows does not let a running program replace itself. The new version therefore starts once from its own
folder (``run``), waits until the old Nexus has closed, renames the old files to ``backup`` and the ``new``
ones into place, and opens Nexus. If that Nexus does not open, the old files come back. Projects and
settings are kept elsewhere and are never touched.
"""

from __future__ import annotations

import ctypes
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from .start_check import _NOTE as START_NOTE, _running
from .updates import (
    EXECUTABLE, NOTE, PACKAGE, PREPARED, PRODUCT, WORK, UpdateError, build_info, is_package, long_path,
    make_work_folder,
)

HELPER, INSTALL, UNINSTALL = "--nexus-update", "--install", "--uninstall"
STARTED_BY, FAILED = "NEXUS_UPDATE_STARTED_BY", "NEXUS_UPDATE_FAILED"  # tell the opened Nexus what happened
_START_LIMIT = 180.0  # seconds a new version may take to open
_CLOSE_LIMIT = 60.0
_LOCK_LIMIT = 15.0  # virus scanners hold new files for a moment
_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\NexusStudio"
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def special_start(arguments: list[str]) -> str:
    """Return which of the three small windows a finished build was started for, or "" for Nexus itself."""
    first = arguments[1] if len(arguments) > 1 else ""
    return first if first in (HELPER, INSTALL, UNINSTALL) and install_folder() is not None else ""


def install_folder() -> Path | None:
    """The folder of this Nexus, or None when it does not run from a finished build."""
    folder = Path(sys.executable).resolve().parent
    return folder if getattr(sys, "frozen", False) and is_package(folder) else None


def _read(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _remove(folder: Path) -> None:
    shutil.rmtree(long_path(folder), ignore_errors=True)


def _move(names, source: Path, target: Path) -> list[str]:
    """Move all of ``names`` that exist, or none: after a failure the ones already moved go back."""
    target.mkdir(exist_ok=True)
    moved = []
    try:
        for name in names:
            if not (source / name).exists():
                continue
            deadline = time.monotonic() + _LOCK_LIMIT
            while True:
                try:
                    os.rename(source / name, target / name)
                    break
                except OSError:
                    if time.monotonic() > deadline:
                        raise
                    time.sleep(0.25)
            moved.append(name)
    except OSError:
        for name in reversed(moved):
            os.rename(target / name, source / name)
        raise
    return moved


def exchange(install: Path, work: Path) -> None:
    """Put ``new`` in place and keep the old files in ``backup``. All or nothing."""
    backup = work / "backup"
    try:
        _move(PACKAGE, install, backup)
    except OSError:
        backup.rmdir()
        raise UpdateError("Some files of Nexus were still in use. Close every Nexus window and try again.") from None
    try:
        _move(PACKAGE, work / "new", install)
    except OSError:
        _move(PACKAGE, backup, install)
        backup.rmdir()
        raise UpdateError("Windows did not let the new files be put in place.") from None


def go_back(install: Path, work: Path) -> None:
    _move(PACKAGE, install, work / "failed")
    _move(PACKAGE, work / "backup", install)
    (work / "backup").rmdir()


def _environment(**values) -> dict:
    # Without this, a build started by another build looks for its files in the folder of the first one.
    environment = {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1", **values}
    for name in (STARTED_BY, FAILED):
        if name not in values:
            environment.pop(name, None)
    return environment


def _open_nexus(install: Path, **values):
    return subprocess.Popen([str(install / EXECUTABLE)], cwd=install, env=_environment(**values))


# --- the old Nexus hands over -------------------------------------------------------------------------------

def start_helper(work: Path, install: Path, version: str, app_data: Path):
    """Start the waiting copy of the new version. It changes nothing before ``agree``."""
    for name in ("ready", "go", "stop"):
        (work / name).unlink(missing_ok=True)
    (work / "plan.json").write_text(json.dumps({
        "install": str(install), "pid": os.getpid(), "version": version, "app_data": str(app_data)}), encoding="utf-8")
    return subprocess.Popen([str(work / "run" / EXECUTABLE), HELPER, str(work)], cwd=work, env=_environment())


def agree(work: Path) -> None:
    (work / "go").touch()


def call_off(work: Path) -> None:
    (work / "stop").touch()


# --- the copy that makes the change ---------------------------------------------------------------------------

class _Program:
    """Another running program. Holding it open keeps Windows from giving its number to a different one."""

    def __init__(self, pid: int):
        self.pid, self.handle = pid, None
        if sys.platform == "win32":
            self.kernel = ctypes.WinDLL("kernel32")
            self.kernel.OpenProcess.restype = ctypes.c_void_p
            self.kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
            self.handle = self.kernel.OpenProcess(0x00100000, False, pid)

    def ended(self) -> bool:
        return not self.handle or self.kernel.WaitForSingleObject(self.handle, 0) == 0


def _opened(child, work: Path, step, limit: float) -> bool:
    """Wait until the new Nexus says its window is there."""
    deadline = time.monotonic() + limit
    while time.monotonic() < deadline:
        if (work / "opened").exists():
            return True
        if child.poll() is not None:
            return (work / "opened").exists()
        if (work / "splash").exists():
            step("")  # its own start picture took over
        time.sleep(0.1)
    child.kill()
    child.wait()
    return False


def change_over(work: Path, step=lambda _text: None, open_nexus=None, limit: float = _START_LIMIT) -> str:
    """Wait for the old Nexus to close, update it and open it again.

    Returns "updated", "went back" or "stopped". ``step`` hears what happens; "" means nothing needs to be shown.
    """
    open_nexus = open_nexus or _open_nexus
    work = work.resolve()
    plan, note = _read(work / "plan.json"), _read(work / NOTE)
    install = Path(plan.get("install", ""))
    if (not work.name.startswith(WORK) or note.get("product") != PRODUCT or note.get("install") != str(install)
            or not install.is_absolute() or install.resolve().parent != work.parent
            or not is_package(install) or not is_package(work / "new")):
        raise UpdateError("This is not an update of Nexus.")
    old = _Program(int(plan["pid"]))
    (work / "ready").touch()
    since = None
    while not old.ended():
        if (work / "stop").exists():
            return "stopped"
        if (work / "go").exists():
            since = since or time.monotonic()
            if time.monotonic() - since > _CLOSE_LIMIT:
                return "stopped"  # it is still open, so nothing was changed and nothing is lost
        time.sleep(0.1)
    if not (work / "go").exists():
        return "stopped"

    step(f"Updating to version {plan['version']}")
    start_note = Path(plan["app_data"]) / START_NOTE
    remembered = start_note.read_bytes() if start_note.is_file() else None
    changed = False
    try:
        exchange(install, work)
        changed = True
        step(f"Opening version {plan['version']}")
        # Twice, because a start the graphics card spoiled repairs itself the next time.
        for _try in range(2):
            if _opened(open_nexus(install, **{STARTED_BY: str(work)}), work, step, limit):
                break
        else:
            raise UpdateError(f"Version {plan['version']} did not open on this computer.")
    except (UpdateError, OSError) as error:
        step("Going back to the version you had")
        if changed:
            go_back(install, work)
        if remembered is not None:
            start_note.write_bytes(remembered)
        (work / "failure.txt").write_text(str(error) if isinstance(error, UpdateError)
                                          else "Windows did not let the update finish.", encoding="utf-8")
        open_nexus(install, **{FAILED: str(work)})
        return "went back"
    _keep_previous(install, work)
    (work / "done").touch()
    return "updated"


def previous_folder(install: Path) -> Path:
    return install.with_name(f".{install.name}.previous")


def _keep_previous(install: Path, work: Path) -> None:
    """Keep exactly one earlier version beside the program."""
    previous = previous_folder(install)
    try:
        if previous.exists():
            if _read(previous / NOTE).get("install") != str(install):
                return  # not ours
            _remove(previous)
        (work / "backup" / NOTE).write_text(json.dumps({"product": PRODUCT, "install": str(install)}), encoding="utf-8")
        os.rename(work / "backup", previous)
    except OSError:
        pass  # the update itself worked; the old files stay in ``backup``


# --- the opened Nexus -------------------------------------------------------------------------------------------

class StartReport:
    """Tell the waiting copy how far this start is. Does nothing in a normal start."""

    def __init__(self, environment=os.environ):
        work = environment.pop(STARTED_BY, "")
        self.work = Path(work) if work and _read(Path(work) / NOTE).get("product") == PRODUCT else None
        failed = environment.pop(FAILED, "")
        self.failure = ""
        if failed and _read(Path(failed) / NOTE).get("product") == PRODUCT:
            try:
                self.failure = (Path(failed) / "failure.txt").read_text(encoding="utf-8")
            except OSError:
                self.failure = "The update did not finish."

    def say(self, name: str) -> None:
        if self.work is not None:
            try:
                (self.work / name).touch()
            except OSError:
                pass
            if name == "opened":
                self.work = None


def _updates_beside(install: Path):
    for work in install.parent.glob(WORK + "*"):
        note = _read(work / NOTE)
        if note.get("product") == PRODUCT and note.get("install") == str(install):
            yield work, note


def find_prepared(install: Path, revision: str) -> Path | None:
    """A version that was downloaded earlier but not used yet."""
    for work, _note in _updates_beside(install):
        if (_read(work / PREPARED).get("revision") == revision and not (work / "failure.txt").exists()
                and not (work / "done").exists() and not (work / "backup").exists()
                and is_package(work / "new") and is_package(work / "run")):
            return work
    return None


def tidy(install: Path, keep: Path | None = None) -> None:
    """Remove what earlier updates left beside the program."""
    for work, note in list(_updates_beside(install)):
        if work == keep or (note.get("pid") != os.getpid() and _running(note.get("pid"))):
            continue
        if (work / "backup").exists():
            continue  # could be the only copy of the old version
        _remove(work / "run")
        if (work / "run").exists():
            continue  # the waiting copy is just closing; the next start removes it
        for item in work.iterdir():
            if item.name != NOTE:
                _remove(item) if item.is_dir() else item.unlink(missing_ok=True)
        _remove(work)


# --- install and remove, for one person and without administrator rights ----------------------------------------

@dataclass(frozen=True)
class Places:
    program: Path
    start_menu: Path
    desktop: Path
    key: str = _KEY

    @classmethod
    def usual(cls) -> Places:
        from PySide6.QtCore import QStandardPaths
        locations = QStandardPaths.StandardLocation
        return cls(Path(os.environ["LOCALAPPDATA"]) / "Programs" / "Nexus Studio",
                   Path(QStandardPaths.writableLocation(locations.ApplicationsLocation)) / "Nexus Studio.lnk",
                   Path(QStandardPaths.writableLocation(locations.DesktopLocation)) / "Nexus Studio.lnk")


def _same(first: Path, second: Path) -> bool:
    return os.path.normcase(first.resolve()) == os.path.normcase(second.resolve())


def is_installed(install: Path, places: Places) -> bool:
    return _same(install, places.program)


def _shortcut_target(link: Path) -> Path | None:
    from PySide6.QtCore import QFile
    target = QFile.symLinkTarget(str(link)) if link.is_file() else ""
    return Path(target) if target else None


def _make_shortcut(link: Path, program: Path) -> bool:
    from PySide6.QtCore import QFile
    target = _shortcut_target(link)
    if link.exists():
        if target is None or target.name.casefold() != EXECUTABLE.casefold():
            return False  # something else of the same name stays
        link.unlink()
    link.parent.mkdir(parents=True, exist_ok=True)
    return QFile.link(str(program), str(link))


def _register(places: Places, version: str) -> None:
    import winreg
    program = places.program / EXECUTABLE
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, places.key) as key:
        for name, value in (("DisplayName", "Nexus Studio"), ("DisplayVersion", version),
                            ("DisplayIcon", f"{program},0"), ("Publisher", "Aurora Systems"),
                            ("InstallLocation", str(places.program)),
                            ("UninstallString", f'"{program}" {UNINSTALL}')):
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)
        for name in ("NoModify", "NoRepair"):
            winreg.SetValueEx(key, name, 0, winreg.REG_DWORD, 1)


def install_program(source: Path, version: str, places: Places, desktop: bool, progress=lambda _part: None) -> None:
    """Copy this Nexus to its own folder and add it to the Start menu and to Windows' list of apps."""
    target = places.program
    if not is_package(source):
        raise UpdateError("Only a finished Nexus build can be installed.")
    if _same(source, target):
        raise UpdateError("This Nexus is already installed.")
    try:
        target.mkdir(parents=True, exist_ok=True)
        work = make_work_folder(target)
        try:
            files = [file for name in PACKAGE for file in
                     ((source / name).rglob("*") if (source / name).is_dir() else [source / name]) if file.is_file()]
            for number, file in enumerate(files, 1):
                copy = Path(long_path(work / "new" / file.relative_to(source)))
                copy.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(long_path(file), copy)
                progress(number / len(files))
            if build_info(work / "new") != build_info(source):
                raise UpdateError("The files were not copied correctly.")
            exchange(target, work)
        except BaseException:
            if not (work / "backup").exists():  # otherwise it may be the only copy of the installed version
                _remove(work)
            raise
        _remove(work)
        _make_shortcut(places.start_menu, target / EXECUTABLE)
        if desktop:
            _make_shortcut(places.desktop, target / EXECUTABLE)
        _register(places, version)
    except OSError as error:
        raise UpdateError("There is not enough free space on this drive." if error.errno == 28
                          else "Windows did not let Nexus be installed.") from error


def refresh_registration(install: Path, version: str, places: Places) -> None:
    """After an update, Windows' list of apps shows the new version number."""
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, places.key, 0,
                            winreg.KEY_QUERY_VALUE | winreg.KEY_SET_VALUE) as key:
            if (_same(Path(winreg.QueryValueEx(key, "InstallLocation")[0]), install)
                    and winreg.QueryValueEx(key, "DisplayVersion")[0] != version):
                winreg.SetValueEx(key, "DisplayVersion", 0, winreg.REG_SZ, version)
    except OSError:
        pass  # not installed


# Nexus cannot delete itself while it runs, so this waits for it. The program file goes first: if another
# Nexus window is still open, that fails and everything stays installed.
_REMOVE = r"""@echo off
for /l %%i in (1,1,60) do (
  del /f /q "%NEXUS_FOLDER%\NexusStudio.exe" >nul 2>&1
  if not exist "%NEXUS_FOLDER%\NexusStudio.exe" goto gone
  ping -n 2 127.0.0.1 >nul
)
goto end
:gone
rd /s /q "%NEXUS_FOLDER%\_internal"
rd /s /q "%NEXUS_FOLDER%\licenses"
del /f /q "%NEXUS_FOLDER%\START HERE.txt" "%NEXUS_FOLDER%\Install Nexus Studio.cmd"
rd "%NEXUS_FOLDER%"
if defined NEXUS_PREVIOUS rd /s /q "%NEXUS_PREVIOUS%"
if defined NEXUS_START_MENU del /f /q "%NEXUS_START_MENU%"
if defined NEXUS_DESKTOP del /f /q "%NEXUS_DESKTOP%"
reg delete "HKCU\%NEXUS_KEY%" /f
:end
(goto) 2>nul & del "%~f0"
"""


def remove_program(places: Places):
    """Remove the installed Nexus as soon as it has closed. Projects and settings stay."""
    program = places.program / EXECUTABLE
    if not is_package(places.program):
        raise UpdateError("Nexus Studio is not installed here.")
    values = {"NEXUS_FOLDER": str(places.program), "NEXUS_KEY": places.key}
    previous = previous_folder(places.program)
    if _read(previous / NOTE).get("install") == str(places.program):
        values["NEXUS_PREVIOUS"] = str(previous)
    for name, link in (("NEXUS_START_MENU", places.start_menu), ("NEXUS_DESKTOP", places.desktop)):
        target = _shortcut_target(link)
        if target is not None and _same(target, program):
            values[name] = str(link)
    handle, script = tempfile.mkstemp(prefix="nexus-remove-", suffix=".cmd")
    with os.fdopen(handle, "w", encoding="ascii", newline="\r\n") as stream:
        stream.write(_REMOVE)
    return subprocess.Popen(["cmd.exe", "/d", "/c", script], cwd=tempfile.gettempdir(), creationflags=_NO_WINDOW,
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            env=_environment(**values))
