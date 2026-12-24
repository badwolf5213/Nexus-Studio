# SPDX-License-Identifier: GPL-2.0-or-later
"""Start a finished Windows build with no visible window and check its log.

Build machines may have no desktop, so this proves only that the packaged app
starts, stays running and logs no error. It does not check how the app looks.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

RUN_SECONDS = 20


def main() -> int:
    if len(sys.argv) != 2:
        print("Usage: check_portable_start.py NEXUS_EXE", file=sys.stderr)
        return 2
    executable = Path(sys.argv[1]).resolve()
    log = Path(os.environ["APPDATA"]) / "Aurora Systems" / "Nexus Studio" / "logs" / "nexus-studio.log"
    before = log.stat().st_size if log.is_file() else 0
    environment = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
    process = subprocess.Popen([str(executable)], cwd=executable.parent, env=environment)
    try:
        deadline = time.monotonic() + RUN_SECONDS
        while time.monotonic() < deadline and process.poll() is None:
            time.sleep(0.5)
        code = process.poll()
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=30)
    data = log.read_bytes() if log.is_file() else b""
    # A log that shrank was rotated during the run, so all of it is new.
    text = data[before if len(data) >= before else 0:].decode("utf-8", errors="replace")
    print("--- application log ---")
    print(text)
    if code is not None:
        print(f"Nexus Studio exited early with code {code}", file=sys.stderr)
        return 1
    if "session started" not in text or " ERROR " in text or " CRITICAL " in text:
        print("The application log is missing or records an error", file=sys.stderr)
        return 1
    print("The packaged app started and kept running without a logged error.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
