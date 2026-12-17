# SPDX-License-Identifier: GPL-2.0-or-later
"""Copy application and runtime dependency notices into a standalone build."""

from __future__ import annotations

import importlib.metadata
import shutil
import sys
from pathlib import Path


PACKAGES = {
    "altgraph",
    "pyside6_essentials",
    "shiboken6",
    "numpy",
    "mapbox_earcut",
    "zstandard",
    "manifold3d",
    "pyjwt",
    "cryptography",
    "cffi",
    "pycparser",
    "pyinstaller",
    "pillow",
    "packaging",
    "pefile",
    "pyinstaller_hooks_contrib",
    "pywin32_ctypes",
}


def main() -> int:
    if len(sys.argv) != 3:
        print("Usage: copy_runtime_licenses.py REPOSITORY_ROOT OUTPUT_LICENSE_DIR", file=sys.stderr)
        return 2

    repository = Path(sys.argv[1]).resolve()
    destination = Path(sys.argv[2]).resolve()
    destination.mkdir(parents=True, exist_ok=True)
    root_license = repository / "COPYING"
    if not root_license.is_file():
        print(f"Required application license is missing: {root_license}", file=sys.stderr)
        return 1
    shutil.copy2(root_license, destination / "Aurora-Nexus-COPYING.txt")

    found: set[str] = set()
    for distribution in importlib.metadata.distributions():
        name = (distribution.metadata.get("Name") or "").lower().replace("-", "_")
        if name not in PACKAGES:
            continue
        found.add(name)
        license_dir = Path(distribution._path) / "licenses"
        if license_dir.is_dir():
            target = destination / name
            shutil.copytree(license_dir, target, dirs_exist_ok=True)
        else:
            license_files = [path for path in Path(distribution._path).glob("LICENSE*") if path.is_file()]
            if license_files:
                target = destination / name
                target.mkdir(parents=True, exist_ok=True)
                for license_file in license_files:
                    shutil.copy2(license_file, target / license_file.name)

    missing = PACKAGES - found
    if missing:
        print("Missing package metadata for required bundled dependencies: " + ", ".join(sorted(missing)), file=sys.stderr)
        return 1

    python_license = Path(sys.base_prefix) / "LICENSE.txt"
    if not python_license.is_file():
        print(f"Python runtime license is missing: {python_license}", file=sys.stderr)
        return 1
    shutil.copy2(python_license, destination / "Python-LICENSE.txt")

    print(f"Copied application and dependency license notices to {destination}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
