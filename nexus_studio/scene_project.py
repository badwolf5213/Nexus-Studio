# SPDX-License-Identifier: GPL-2.0-or-later
"""Typed project-file bridge between Nexus scenes and the `.nexus` container."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
from typing import Mapping

from .project_format import NexusFormatError, NexusProject, load_project, save_project
from .scene import Scene, SceneError
from .source_documents import SourceDocument
from .viewport import ViewportError, ViewportLayout


@dataclass(frozen=True)
class SceneProject:
    metadata: NexusProject
    scene: Scene
    viewport_layout: ViewportLayout
    display_unit: str = "m"
    source_documents: tuple[SourceDocument, ...] = ()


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
    source_documents: tuple[SourceDocument, ...] | list[SourceDocument] = (),
    project_id: str | None = None,
    created_at: str | None = None,
    viewport_layout: ViewportLayout | None = None,
    display_unit: str = "m",
) -> NexusProject:
    """Save typed Nexus scene data and its referenced textures into one file."""
    try:
        scene_data = scene.to_dict()
    except SceneError as exc:
        raise NexusFormatError(f"Cannot save invalid Nexus scene: {exc}") from exc
    supplied_assets = assets or {}
    _validate_texture_references(scene, supplied_assets)
    if not isinstance(source_documents, (tuple, list)) or len(source_documents) > 10_000:
        raise NexusFormatError("Project source document list is invalid or excessive")
    seen_source_ids = set()
    serialized_sources = []
    for source in source_documents:
        if not isinstance(source, SourceDocument):
            raise NexusFormatError("Source document metadata has an invalid type")
        try:
            source.validate()
        except ValueError as exc:
            raise NexusFormatError(f"Source document metadata is invalid: {exc}") from exc
        if source.asset_id in seen_source_ids:
            raise NexusFormatError("Project contains a duplicate source document reference")
        seen_source_ids.add(source.asset_id)
        payload = supplied_assets.get(source.asset_id)
        if (not isinstance(payload, bytes) or len(payload) != source.size
                or hashlib.sha256(payload).hexdigest() != source.sha256):
            raise NexusFormatError(f"Preserved source file is missing or damaged: {source.filename}")
        if (media_types or {}).get(source.asset_id) not in {
                "application/vnd.nexus.source-document", "application/vnd.aurora.source-document"}:
            raise NexusFormatError(f"Preserved source file has invalid media metadata: {source.filename}")
        serialized_sources.append(source.to_dict())
    if not isinstance(display_unit, str) or display_unit not in _DISPLAY_UNITS:
        raise NexusFormatError("Display unit must be 'm', 'cm', or 'in'")
    layout = viewport_layout or ViewportLayout()
    try:
        document = {
            # Optional source_documents extends version 1; older readers ignore
            # the field and still load the scene and ordinary assets.
            "document_version": 1,
            "scene": scene_data,
            "viewport_layout": layout.to_dict(),
            "display_unit": display_unit,
            "source_documents": serialized_sources,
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
    """Load a `.nexus` project into Nexus's scene types without extracting assets."""
    metadata = load_project(path)
    try:
        source_documents = ()
        if metadata.scene.get("document_version") in (1, 2) and "scene" in metadata.scene:
            scene = Scene.from_dict(metadata.scene["scene"])
            layout = ViewportLayout.from_dict(metadata.scene.get("viewport_layout"))
            display_unit = metadata.scene.get("display_unit", "m")
            if not isinstance(display_unit, str) or display_unit not in _DISPLAY_UNITS:
                raise NexusFormatError("Project contains an unsupported display unit")
            raw_sources = metadata.scene.get("source_documents", [])
            if not isinstance(raw_sources, list) or len(raw_sources) > 10_000:
                raise NexusFormatError("Project source document list is invalid or excessive")
            parsed_sources = []
            seen_source_ids = set()
            for raw_source in raw_sources:
                try:
                    source = SourceDocument.from_dict(raw_source)
                except (ValueError, TypeError) as exc:
                    raise NexusFormatError(f"Project source document metadata is invalid: {exc}") from exc
                record = metadata.assets.get(source.asset_id)
                if (record is None or record.sha256 != source.sha256 or record.size != source.size
                        or record.media_type not in {"application/vnd.nexus.source-document",
                                                     "application/vnd.aurora.source-document"}):
                    raise NexusFormatError(f"Project source file is missing or inconsistent: {source.filename}")
                if source.asset_id in seen_source_ids:
                    raise NexusFormatError("Project contains a duplicate source document reference")
                seen_source_ids.add(source.asset_id)
                parsed_sources.append(source)
            source_documents = tuple(parsed_sources)
        else:
            # Load early typed prototype files which stored the bare scene object.
            scene = Scene.from_dict(metadata.scene)
            layout = ViewportLayout()
            display_unit = "m"
    except (SceneError, TypeError, RecursionError) as exc:
        raise NexusFormatError(f"Project contains invalid Nexus scene data: {exc}") from exc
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
    return SceneProject(metadata, scene, layout, display_unit, source_documents)
