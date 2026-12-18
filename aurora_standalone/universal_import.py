# SPDX-License-Identifier: GPL-2.0-or-later
"""Blender-free dispatch for standalone mesh interchange importers."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path

from .collada_io import import_collada
from .gltf_io import import_gltf
from .maya_ascii_io import import_maya_ascii
from .obj_io import import_obj
from .scene import Scene
from .stl_io import import_stl
from .three_ds_io import import_3ds
from .skeleton_import import import_blend_avatar
from .task_control import ProgressCallback, check_cancelled


class UniversalImportError(ValueError):
    """An import format is not available or its importer rejected the file."""


@dataclass(frozen=True)
class UniversalImportResult:
    format: str
    object_ids: tuple[str, ...]
    warnings: tuple[str, ...]
    assets: dict[str, bytes] | None = None
    media_types: dict[str, str] | None = None


def import_asset(
    path: str | os.PathLike[str],
    scene: Scene,
    *,
    max_asset_bytes: int = 256 * 1024 * 1024,
    asset_root: str | os.PathLike[str] | None = None,
    cancel_event=None,
    progress: ProgressCallback | None = None,
) -> UniversalImportResult:
    """Import one supported mesh file into a standalone Aurora scene.

    This intentionally dispatches only to implemented Blender-free readers;
    unsupported formats fail clearly instead of invoking an installed DCC.
    """
    source = Path(path).expanduser()
    extension = source.suffix.casefold()
    try:
        check_cancelled(cancel_event)
        if extension == ".blend":
            result = import_blend_avatar(source, scene)
            return UniversalImportResult("blend", result.object_ids, result.warnings,
                                         result.assets, result.media_types)
        if extension == ".dae":
            result = import_collada(
                source, scene, max_asset_bytes=max_asset_bytes, asset_root=asset_root,
                cancel_event=cancel_event, progress=progress,
            )
            return UniversalImportResult("dae", result.object_ids, result.warnings,
                                         result.assets, result.media_types)
        if extension == ".ma":
            result = import_maya_ascii(source, scene)
            return UniversalImportResult("ma", result.object_ids, result.warnings,
                                         result.assets, result.media_types)
        if extension in {".gltf", ".glb"}:
            result = import_gltf(source, scene)
            return UniversalImportResult(extension[1:], result.object_ids, result.warnings,
                                         result.assets, result.media_types)
        if extension == ".obj":
            result = import_obj(source, scene, max_asset_bytes=max_asset_bytes,
                                cancel_event=cancel_event, progress=progress)
            return UniversalImportResult("obj", result.object_ids, result.warnings,
                                         result.assets, result.media_types)
        if extension == ".stl":
            object_id = import_stl(source, scene, cancel_event=cancel_event, progress=progress)
            return UniversalImportResult(
                "stl", (object_id,),
                ("STL triangle geometry and facet orientation are imported. STL color/material extensions, UVs, scene hierarchy, transforms, and authored vertex normals are not represented.",),
            )
        if extension == ".3ds":
            result = import_3ds(source, scene)
            return UniversalImportResult("3ds", result.object_ids, result.warnings,
                                         result.assets, result.media_types)
    except (OSError, ValueError) as exc:
        raise UniversalImportError(f"Could not import {source.name}: {exc}") from exc
    raise UniversalImportError(
        f"Standalone import for {extension or 'extensionless files'} is not implemented yet. "
        "Available Blender-free importers: .blend, .dae, .gltf, .glb, .ma, .obj, .stl and .3ds."
    )
