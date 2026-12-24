# SPDX-License-Identifier: GPL-2.0-or-later
"""The version shown to people: release.feature.bugfix.commit.

``nexus_studio.__version__`` holds the first three parts. A commit cannot contain its
own ID, so the build adds the fourth part through its embedded build information.
"""

from __future__ import annotations

import json
from pathlib import Path
import re

from . import __version__
from .graphics_mode import BUILD_INFO_NAME

COMMIT_LENGTH = 8


def full_version(build_info_directory: Path) -> str:
    """Return for example 0.1.59.5fbf3808, or three parts when not run from a build.

    A build made from files that differ from the commit ends in ``-modified``.
    """
    try:
        info = json.loads((Path(build_info_directory) / BUILD_INFO_NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return __version__
    revision = info.get("source_revision") if isinstance(info, dict) else None
    if not isinstance(revision, str) or not re.fullmatch(r"[0-9a-f]{40,64}", revision):
        return __version__
    changed = "-modified" if info.get("source_modified") is True else ""
    return f"{__version__}.{revision[:COMMIT_LENGTH]}{changed}"
