# SPDX-License-Identifier: GPL-2.0-or-later
"""Choose between the graphics driver and Qt's bundled software OpenGL.

Nexus draws with the graphics card by default. A diagnostic test build can ask
for software OpenGL through its embedded build information, so that a suspected
driver fault can be separated from a fault in Nexus itself.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Mapping


BUILD_INFO_NAME = "nexus-build-info.json"
SOFTWARE_GRAPHICS_VARIABLE = "NEXUS_SOFTWARE_GRAPHICS"


def software_graphics_requested(build_info_directory: Path, environment: Mapping[str, str]) -> bool:
    """Return whether this run should avoid the graphics driver's OpenGL."""
    override = environment.get(SOFTWARE_GRAPHICS_VARIABLE, "").strip()
    if override in {"0", "1"}:
        return override == "1"
    try:
        info = json.loads((build_info_directory / BUILD_INFO_NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(info, dict) and info.get("software_graphics") is True
