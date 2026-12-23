# SPDX-License-Identifier: GPL-2.0-or-later
"""Start a portable Windows build and open the avatar reference preview.

Runs in the build environment, not in the shipped app. It drives the real
NexusStudio.exe through Windows UI Automation, saves screenshots, and fails
when the window, the preview, or a clean exit is missing.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from PIL import ImageGrab
from pywinauto import Desktop


def wait_for(description, probe, timeout=90):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = probe()
        if result:
            return result
        time.sleep(1)
    raise RuntimeError(f"Timed out waiting for {description}")


def screenshot(directory: Path, name: str) -> None:
    ImageGrab.grab().save(directory / f"{name}.png")


def screenshot_box(executable: Path, shots: Path) -> None:
    """Show a solid-shaded, selected box; the unsaved scene is then discarded."""
    process = subprocess.Popen([str(executable)], cwd=executable.parent)
    try:
        def find(kind, title):
            for window in Desktop(backend="uia").windows(process=process.pid):
                found = window.descendants(control_type=kind, title=title)
                if found:
                    return found[0]
            return None

        # The app reopens on the last used tab, which was Avatar.
        wait_for("the Create tab", lambda: find("TabItem", "Create")).select()
        wait_for("the Box button", lambda: find("Button", "Box"), timeout=20).invoke()
        time.sleep(7)  # the splash screen stays up for 3 seconds
        screenshot(shots, "4-shaded-box")
    finally:
        process.kill()


def main() -> int:
    if len(sys.argv) != 3:
        print("Usage: smoke_test_portable.py NEXUS_EXE SCREENSHOT_DIR", file=sys.stderr)
        return 2
    executable = Path(sys.argv[1]).resolve()
    shots = Path(sys.argv[2]).resolve()
    shots.mkdir(parents=True, exist_ok=True)

    process = subprocess.Popen([str(executable)], cwd=executable.parent)
    try:
        def windows():
            if process.poll() is not None:
                raise RuntimeError(f"Nexus Studio exited early with code {process.returncode}")
            return Desktop(backend="uia").windows(process=process.pid)

        def main_window():
            titles = [window.window_text() for window in windows()]
            if any("exception" in title.lower() for title in titles):
                raise RuntimeError(f"Nexus Studio showed an error at startup: {titles}")
            return next((window for window in windows()
                         if window.window_text().startswith("Nexus Studio")
                         and window.descendants(control_type="TabItem", title="Avatar")), None)

        window = wait_for("the main window", main_window)
        time.sleep(7)  # the splash screen stays up for 3 seconds
        screenshot(shots, "1-started")
        print("Main window:", window.window_text())

        window.descendants(control_type="TabItem", title="Avatar")[0].select()
        time.sleep(1)

        def control(kind, title):
            found = window.descendants(control_type=kind, title=title)
            if not found:
                raise RuntimeError(f"Control not found: {title}")
            return found[0]

        # The avatar preview controls sit in a section that starts closed.
        sections = window.descendants(title="Avatar Shape Preview")
        if not sections:
            raise RuntimeError("Section not found: Avatar Shape Preview")
        if sections[0].element_info.control_type == "CheckBox":
            sections[0].toggle()
        else:
            sections[0].invoke()
        time.sleep(1)
        control("Button", "Preview Pinned Viewer Mesh").invoke()
        time.sleep(3)
        screenshot(shots, "2-single-mesh")
        control("CheckBox", "Assemble supported weighted meshes at selected LOD").toggle()
        time.sleep(5)
        screenshot(shots, "3-assembly")
        close = control("Button", "Close Reference Preview")
        if not close.is_enabled():
            raise RuntimeError("The avatar reference preview did not open")
        close.invoke()
        time.sleep(1)

        window.close()
        exit_code = process.wait(timeout=30)
        if exit_code:
            raise RuntimeError(f"Nexus Studio closed with code {exit_code}")
    except Exception:
        screenshot(shots, "failure")
        raise
    finally:
        if process.poll() is None:
            process.kill()
        logs = [path for path in Path(os.environ["APPDATA"]).glob("Aurora Systems/Nexus Studio/logs/*")
                if path.is_file()]
        log_text = "\n".join(path.read_text(encoding="utf-8", errors="replace") for path in logs)
        print("--- application log ---")
        print(log_text)

    if not log_text or " ERROR " in log_text or " CRITICAL " in log_text:
        raise RuntimeError("The application log is missing or records an error")
    build_info = json.loads(
        (executable.parent / "_internal" / "nexus-build-info.json").read_text(encoding="utf-8"))
    if build_info.get("software_graphics"):
        if "software OpenGL (graphics driver bypassed)" not in log_text or not re.search(
                r"renderer=[^;]*llvmpipe", log_text):
            raise RuntimeError("The software graphics build did not draw with software OpenGL")
        if "using CPU renderer" in log_text:
            raise RuntimeError("Software OpenGL failed and the viewport used its fallback")
        print("Software OpenGL confirmed; the graphics driver was bypassed.")
    screenshot_box(executable, shots)
    print("Portable build started, opened the avatar preview and closed cleanly.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
