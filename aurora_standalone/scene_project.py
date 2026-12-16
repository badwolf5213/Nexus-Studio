# SPDX-License-Identifier: GPL-2.0-or-later
"""Typed project-file bridge between Aurora scenes and the `.nexus` container."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
from typing import Mapping

from .project_format import NexusFormatError, NexusProject, load_project, save_project
from .scene import Scene, SceneError
from .viewport import ViewportError, ViewportLayout


@dataclass(frozen=True)
class SceneProject:
    metadata: NexusProject
    scene: Scene
    viewport_layout: ViewportLayout
    display_unit: str = "m"


_DISPLAY_UNITS = frozenset({"m", "cm", "in"})


def _validate_texture_references(scene: Scene, assets: Mapping[str, bytes]) -> None:
    available = set(assets)
    missing = sorted({
        asset_id
        for material in scene.materials.values()
        for asset_id in material.texture_maps.values()
        if asset_id not in available
    })
    if missing:
        raise NexusFormatError(
            "Scene materials reference texture assets missing from the project: " + ", ".join(missing)
        )


def save_scene_project(
    path: str | os.PathLike[str],
    *,
    name: str,
    scene: Scene,
    assets: Mapping[str, bytes] | None = None,
    media_types: Mapping[str, str] | None = None,
    project_id: str | None = None,
    created_at: str | None = None,
    viewport_layout: ViewportLayout | None = None,
    display_unit: str = "m",
) -> NexusProject:
    """Save typed Aurora scene data and its referenced textures into one file."""
    try:
        scene_data = scene.to_dict()
    except SceneError as exc:
        raise NexusFormatError(f"Cannot save invalid Aurora scene: {exc}") from exc
    supplied_assets = assets or {}
    _validate_texture_references(scene, supplied_assets)
    if not isinstance(display_unit, str) or display_unit not in _DISPLAY_UNITS:
        raise NexusFormatError("Display unit must be 'm', 'cm', or 'in'")
    layout = viewport_layout or ViewportLayout()
    try:
        document = {
            "document_version": 1,
            "scene": scene_data,
            "viewport_layout": layout.to_dict(),
            "display_unit": display_unit,
        }
    except ViewportError as exc:
        raise NexusFormatError(f"Cannot save invalid viewport layout: {exc}") from exc
    return save_project(
        path,
        name=name,
        scene=document,
        assets=supplied_assets,
        media_types=media_types,
        project_id=project_id,
        created_at=created_at,
    )


def load_scene_project(path: str | os.PathLike[str]) -> SceneProject:
    """Load a `.nexus` project into Aurora's scene types without extracting assets."""
    metadata = load_project(path)
    try:
        if metadata.scene.get("document_version") == 1 and "scene" in metadata.scene:
            scene = Scene.from_dict(metadata.scene["scene"])
            layout = ViewportLayout.from_dict(metadata.scene.get("viewport_layout"))
            display_unit = metadata.scene.get("display_unit", "m")
            if not isinstance(display_unit, str) or display_unit not in _DISPLAY_UNITS:
                raise NexusFormatError("Project contains an unsupported display unit")
        else:
            # Load early typed prototype files which stored the bare scene object.
            scene = Scene.from_dict(metadata.scene)
            layout = ViewportLayout()
            display_unit = "m"
    except (SceneError, TypeError, RecursionError) as exc:
        raise NexusFormatError(f"Project contains invalid Aurora scene data: {exc}") from exc
    except ViewportError as exc:
        raise NexusFormatError(f"Project contains invalid viewport state: {exc}") from exc
    available = set(metadata.assets)
    missing = sorted({
        asset_id
        for material in scene.materials.values()
        for asset_id in material.texture_maps.values()
        if asset_id not in available
    })
    if missing:
        raise NexusFormatError(
            "Project scene references missing texture assets: " + ", ".join(missing)
        )
    return SceneProject(metadata, scene, layout, display_unit)
