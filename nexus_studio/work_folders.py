# SPDX-License-Identifier: GPL-2.0-or-later
"""The folder for the user's own work, like the project folder of 3ds Max: Documents\\Nexus Studio.

A finished build makes it at its first start. Deleting one of its folders is fine; Nexus only makes them
again when the whole folder is gone. Each kind of file window opens in its own folder until the user
picks another one, and then remembers that.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QStandardPaths, QUrl
from PySide6.QtGui import QDesktopServices

from . import saving

SCENES, IMPORT, EXPORT, PICTURES, ANIMATIONS, AVATARS = "Scenes", "Import", "Export", "Pictures", "Animations", "Avatars"
FOLDERS = {
    SCENES: "Your Nexus projects (.nexus).",
    IMPORT: "Models from other programs that you want to bring into Nexus.",
    EXPORT: "Models that are ready to upload, such as DAE files.",
    PICTURES: "Textures, UV templates and reference pictures.",
    ANIMATIONS: "Animations (.anim and .bvh).",
    AVATARS: "Avatar shapes and skeletons.",
}
NOTE = "About these folders.txt"


def root() -> Path:
    return Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)) / "Nexus Studio"


def make(place: Path | None = None) -> bool:
    """Make the folders when there are none yet. Never touches a folder that is there."""
    place = place or root()
    if place.exists():
        return False
    try:
        for name in FOLDERS:
            (place / name).mkdir(parents=True, exist_ok=True)
        (place / NOTE).write_text("Nexus Studio made these folders for your work. You can also save anywhere else.\n\n" + "".join(
            f"{name}\n    {text}\n" for name, text in FOLDERS.items()), encoding="utf-8")
    except OSError:
        return False  # for example a full or protected drive; Nexus works without them
    return True


def _key(kind: str) -> str:
    return f"standalone/folder_{kind.lower()}"


def start(settings, kind: str, name: str = "") -> str:
    """Where a file window opens. Without a folder it is only the name, and Windows chooses the place."""
    last = str(settings.value(_key(kind), "") or "")
    for folder in ([Path(last)] if last else []) + [root() / kind]:
        if saving.folder_is_there(folder):
            return str(folder / name) if name else str(folder)
    return name


def used(settings, kind: str, path) -> None:
    """Remember the folder of a file the user picked."""
    if path:
        settings.setValue(_key(kind), str(Path(path).parent))


def show() -> bool:
    make()
    return QDesktopServices.openUrl(QUrl.fromLocalFile(str(root())))
