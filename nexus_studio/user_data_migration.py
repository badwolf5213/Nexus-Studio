# SPDX-License-Identifier: GPL-2.0-or-later
"""Non-destructive migration helpers for the Nexus Studio product rename."""

from __future__ import annotations

import os
from pathlib import Path
import shutil


def copy_missing_settings(old_settings, new_settings) -> int:
    """Copy preference keys missing from the new product namespace."""
    copied = 0
    for key in old_settings.allKeys():
        if not new_settings.contains(key):
            new_settings.setValue(key, old_settings.value(key))
            copied += 1
    new_settings.sync()
    return copied


def copy_missing_user_files(source: str | os.PathLike[str], destination: str | os.PathLike[str]) -> int:
    """Copy regular user files into a renamed data directory without overwriting.

    The original directory is retained. Symlinks and non-regular files are
    ignored, and each destination is opened exclusively to avoid replacing
    data created concurrently by the renamed application.
    """
    old_root = Path(source)
    new_root = Path(destination)
    if (old_root.resolve(strict=False) == new_root.resolve(strict=False)
            or old_root.is_symlink() or not old_root.is_dir()):
        return 0
    copied = 0
    for current, dirs, files in os.walk(old_root, followlinks=False):
        current_path = Path(current)
        dirs[:] = [name for name in dirs if not (current_path / name).is_symlink()]
        relative = current_path.relative_to(old_root)
        target_dir = new_root / relative
        for name in files:
            source_file = current_path / name
            target_file = target_dir / name
            created = False
            try:
                if source_file.is_symlink() or not source_file.is_file():
                    continue
                target_dir.mkdir(parents=True, exist_ok=True)
                if target_dir.is_symlink():
                    continue
                with source_file.open("rb") as reader, target_file.open("xb") as writer:
                    created = True
                    shutil.copyfileobj(reader, writer, length=1024 * 1024)
                try:
                    shutil.copystat(source_file, target_file, follow_symlinks=False)
                except OSError:
                    pass
                copied += 1
            except FileExistsError:
                continue
            except OSError:
                # Never leave a partial file that could shadow a valid source.
                if created:
                    try:
                        target_file.unlink(missing_ok=True)
                    except OSError:
                        pass
    return copied
