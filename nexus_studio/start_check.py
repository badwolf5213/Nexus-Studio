# SPDX-License-Identifier: GPL-2.0-or-later
"""Nexus repairs its own start when the graphics card does not work.

Each start writes a small note and marks it finished once the views are drawn. A note that was never
finished means that start crashed or got stuck, so the next one leaves the graphics card alone.
"""

from __future__ import annotations

import ctypes
import json
import os
import shutil
import sys
import time
from pathlib import Path

STILL_STARTING = 30.0  # seconds in which another Nexus may simply not be ready yet
_NOTE, _FOLDER, _NAME = "start-check.json", "software-graphics", "opengl32.dll"


def _running(pid) -> bool:
    if type(pid) is not int or pid <= 0 or sys.platform != "win32":
        return False
    kernel = ctypes.WinDLL("kernel32")
    kernel.OpenProcess.restype = ctypes.c_void_p
    kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    handle = kernel.OpenProcess(0x00100000, False, pid)  # only to ask whether it has ended
    if not handle:
        return False
    try:
        return kernel.WaitForSingleObject(handle, 0) == 0x102
    finally:
        kernel.CloseHandle(handle)


class StartCheck:
    def __init__(self, folder: Path, version: str, clock=time.time, running=_running):
        self.path, self.version, self.clock, self.running = Path(folder) / _NOTE, version, clock, running
        self.repaired = False  # this start leaves the graphics card alone because an earlier one failed

    def begin(self) -> bool:
        """Note that a start begins. Return whether it has to leave the graphics card alone."""
        note = self._read()
        if note.get("version") == self.version:  # a new version tries the graphics card again
            started = note.get("started")
            waiting = (self.running(note.get("pid")) and isinstance(started, (int, float))
                       and 0 <= self.clock() - started < STILL_STARTING)
            self.repaired = note.get("avoid_card") is True or note.get("finished") is False and not waiting
        self._write(finished=self.repaired, avoid_card=self.repaired)
        return self.repaired

    def finish(self):
        self._write(finished=True, avoid_card=self.repaired)

    def failed(self):
        """The views cannot be drawn with the graphics card. The next start leaves it alone."""
        self._write(finished=True, avoid_card=True)

    def try_card_again(self):
        self._write(finished=True, avoid_card=False)

    def _read(self) -> dict:
        try:
            note = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return note if isinstance(note, dict) else {}

    def _write(self, **values):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(
                {"version": self.version, "pid": os.getpid(), "started": self.clock(), **values}), encoding="utf-8")
        except OSError:
            pass  # a full or locked disk must not stop Nexus


def load_software_opengl(app_folder: Path, cache: Path) -> bool:
    """Load the drawing library that comes with Nexus, before Windows looks for the one of the graphics card.

    It has to be called opengl32.dll: Windows then uses it for everything. Under its own name Windows still
    loads the graphics driver next to it, and a damaged driver stops Nexus although nothing needs it.
    """
    if sys.platform != "win32":
        return False
    library = Path(app_folder) / _FOLDER / _NAME  # finished builds have it there
    try:
        if not library.is_file():
            import PySide6
            source, library = Path(PySide6.__file__).parent / "opengl32sw.dll", Path(cache) / _FOLDER / _NAME
            if not library.is_file() or library.stat().st_size != source.stat().st_size:
                library.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, library)
        ctypes.WinDLL(str(library.resolve()))
        return True
    except OSError:
        return False
