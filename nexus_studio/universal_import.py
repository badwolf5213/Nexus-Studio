# SPDX-License-Identifier: GPL-2.0-or-later
"""Blender-free dispatch for standalone mesh interchange importers."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import os
from pathlib import Path

from .collada_io import import_collada
from .fbx_import import import_fbx
from .gltf_io import import_gltf
from .maya_ascii_io import import_maya_ascii
from .obj_io import import_obj
from .scene import Scene
from .stl_io import import_stl
from .three_ds_io import import_3ds
from .skeleton_import import import_blend_avatar
from .source_documents import MAX_SOURCE_DOCUMENT_BYTES, SourceDocument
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
    source_documents: tuple[SourceDocument, ...] = ()


def _preserve_source(result: UniversalImportResult, source: Path, *, max_asset_bytes: int,
                     cancel_event=None) -> UniversalImportResult:
    """Attach the unchanged source file to the staged import within the asset budget."""
    if type(max_asset_bytes) is not int or max_asset_bytes < 0:
        raise UniversalImportError("The project has no valid remaining embedded-data budget")
    try:
        source_stat = source.stat()
        size = source_stat.st_size
        if size <= 0 or size > MAX_SOURCE_DOCUMENT_BYTES:
            raise UniversalImportError(
                "Original-source preservation requires files from 1 byte through 512 MiB; "
                "the scene was not committed."
            )
        existing_assets = dict(result.assets or {})
        current_size = sum(len(value) for value in existing_assets.values())
        if current_size + size > max_asset_bytes:
            raise UniversalImportError(
                "The original file and imported media exceed the remaining 512 MiB project asset budget; "
                "the scene was not committed."
            )
        check_cancelled(cancel_event)
        payload = source.read_bytes()
        check_cancelled(cancel_event)
        after_read = source.stat()
        if (len(payload) != size or after_read.st_size != size
                or after_read.st_mtime_ns != source_stat.st_mtime_ns):
            raise UniversalImportError("The source file changed while it was being preserved; the scene was not committed")
    except OSError as exc:
        raise UniversalImportError(f"Could not preserve original source file {source.name}: {exc}") from exc
    digest = hashlib.sha256(payload).hexdigest()
    asset_id = f"source:{digest}"
    media_types = dict(result.media_types or {})
    if asset_id in existing_assets and existing_assets[asset_id] != payload:
        raise UniversalImportError("Source document asset digest collision; the scene was not committed")
    existing_assets[asset_id] = payload
    media_types[asset_id] = "application/vnd.nexus.source-document"
    document = SourceDocument(asset_id, source.name, source.suffix.casefold(), digest, size)
    document.validate()
    warning = (
        f"The unchanged {source.suffix.casefold()} source is retained as embedded project data. "
        "Save the .nexus project to keep it across sessions. This importer is not a lossless scene converter; "
        "review the Universal Import fidelity matrix and the format-specific warnings before relying on the conversion."
    )
    return UniversalImportResult(
        result.format, result.object_ids,
        tuple(dict.fromkeys((*result.warnings, warning))),
        existing_assets, media_types, (document,),
    )


def _commit_import(target: Scene, staged: Scene, result: UniversalImportResult) -> UniversalImportResult:
    """Commit the validated import delta only after source preservation succeeds."""
    if len(set(result.object_ids)) != len(result.object_ids) or any(
        object_id not in staged.objects for object_id in result.object_ids
    ):
        raise UniversalImportError("Importer returned missing or duplicate object IDs; no scene changes were made")
    try:
        staged.validate()
    except ValueError as exc:
        raise UniversalImportError(f"Importer produced an invalid staged scene; no scene changes were made: {exc}") from exc
    target_object_ids = set(target.objects)
    target_material_ids = set(target.materials)
    target_skeleton_ids = set(target.skeletons)
    target_clip_ids = set(target.animation_clips)
    if set(result.object_ids) & (target_object_ids | target_material_ids | target_skeleton_ids):
        raise UniversalImportError("Imported object identifiers conflict with existing scene data; no scene changes were made")
    if target_material_ids & set(staged.materials) and any(
        staged.materials[key].to_dict() != target.materials[key].to_dict()
        for key in target_material_ids & set(staged.materials)
    ):
        raise UniversalImportError("Importer modified existing materials in its staged scene; no scene changes were made")
    if target_skeleton_ids & set(staged.skeletons) and any(
        staged.skeletons[key].to_dict() != target.skeletons[key].to_dict()
        for key in target_skeleton_ids & set(staged.skeletons)
    ):
        raise UniversalImportError("Importer modified existing skeletons in its staged scene; no scene changes were made")
    if target_clip_ids & set(staged.animation_clips) and any(
        staged.animation_clips[key].to_dict() != target.animation_clips[key].to_dict()
        for key in target_clip_ids & set(staged.animation_clips)
    ):
        raise UniversalImportError("Importer modified existing animation clips in its staged scene; no scene changes were made")
    original_materials = set(target.materials)
    original_skeletons = set(target.skeletons)
    new_materials = {key: value for key, value in staged.materials.items() if key not in original_materials}
    new_skeletons = {key: value for key, value in staged.skeletons.items() if key not in original_skeletons}
    new_clips = {key: value for key, value in staged.animation_clips.items() if key not in target_clip_ids}
    target.materials.update(new_materials)
    target.objects.update({key: staged.objects[key] for key in result.object_ids})
    target.skeletons.update(new_skeletons)
    target.animation_clips.update(new_clips)
    return result


def import_asset(
    path: str | os.PathLike[str],
    scene: Scene,
    *,
    max_asset_bytes: int = 256 * 1024 * 1024,
    asset_root: str | os.PathLike[str] | None = None,
    cancel_event=None,
    progress: ProgressCallback | None = None,
) -> UniversalImportResult:
    """Import one supported mesh file into a standalone Nexus scene.

    This intentionally dispatches only to implemented Blender-free readers;
    unsupported formats fail clearly instead of invoking an installed DCC.
    """
    source = Path(path).expanduser()
    extension = source.suffix.casefold()
    try:
        check_cancelled(cancel_event)
        if extension in {".blend", ".dae", ".fbx", ".gltf", ".glb", ".ma", ".obj", ".stl", ".3ds"}:
            if type(max_asset_bytes) is not int or max_asset_bytes < 0:
                raise UniversalImportError("The project has no valid remaining embedded-data budget")
            source_size = source.stat().st_size
            if source_size <= 0 or source_size > MAX_SOURCE_DOCUMENT_BYTES or source_size > max_asset_bytes:
                raise UniversalImportError(
                    "The original file and imported media exceed the source-preservation limit or remaining "
                    "512 MiB project asset budget; the scene was not changed."
                )
        staged = Scene.from_dict(scene.to_dict())
        if extension == ".blend":
            result = import_blend_avatar(source, staged)
            result = _preserve_source(UniversalImportResult("blend", result.object_ids, result.warnings,
                                         result.assets, result.media_types), source,
                                    max_asset_bytes=max_asset_bytes, cancel_event=cancel_event)
            return _commit_import(scene, staged, result)
        if extension == ".dae":
            result = import_collada(
                source, staged, max_asset_bytes=max_asset_bytes, asset_root=asset_root,
                cancel_event=cancel_event, progress=progress,
            )
            result = _preserve_source(UniversalImportResult("dae", result.object_ids, result.warnings,
                                         result.assets, result.media_types), source,
                                    max_asset_bytes=max_asset_bytes, cancel_event=cancel_event)
            if result.source_documents:
                source_asset_id = result.source_documents[0].asset_id
                for object_id in result.object_ids:
                    metadata = staged.objects[object_id].source_metadata
                    if metadata is not None and metadata.get("format") == "collada":
                        metadata["source_document_asset_id"] = source_asset_id
                    controller = staged.objects[object_id].collada_skin_controller
                    if controller is not None:
                        controller.source_document_asset_id = source_asset_id
                        from .collada_roundtrip import (
                            controller_data_fingerprint, editable_geometry_fingerprint,
                        )
                        metadata["source_geometry_fingerprint"] = editable_geometry_fingerprint(
                            staged, staged.objects[object_id])
                        metadata["source_controller_fingerprint"] = controller_data_fingerprint(controller)
                        metadata["source_document_object_count"] = len(result.object_ids)
            return _commit_import(scene, staged, result)
        if extension == ".fbx":
            result = import_fbx(source, staged, max_asset_bytes=max_asset_bytes,
                                cancel_event=cancel_event, progress=progress)
            result = _preserve_source(UniversalImportResult("fbx", result.object_ids, result.warnings,
                                         result.assets, result.media_types), source,
                                    max_asset_bytes=max_asset_bytes, cancel_event=cancel_event)
            return _commit_import(scene, staged, result)
        if extension == ".ma":
            result = import_maya_ascii(source, staged)
            result = _preserve_source(UniversalImportResult("ma", result.object_ids, result.warnings,
                                         result.assets, result.media_types), source,
                                    max_asset_bytes=max_asset_bytes, cancel_event=cancel_event)
            return _commit_import(scene, staged, result)
        if extension in {".gltf", ".glb"}:
            result = import_gltf(source, staged)
            result = _preserve_source(UniversalImportResult(extension[1:], result.object_ids, result.warnings,
                                         result.assets, result.media_types), source,
                                    max_asset_bytes=max_asset_bytes, cancel_event=cancel_event)
            return _commit_import(scene, staged, result)
        if extension == ".obj":
            result = import_obj(source, staged, max_asset_bytes=max_asset_bytes,
                                cancel_event=cancel_event, progress=progress)
            result = _preserve_source(UniversalImportResult("obj", result.object_ids, result.warnings,
                                         result.assets, result.media_types), source,
                                    max_asset_bytes=max_asset_bytes, cancel_event=cancel_event)
            return _commit_import(scene, staged, result)
        if extension == ".stl":
            object_id = import_stl(source, staged, cancel_event=cancel_event, progress=progress)
            result = _preserve_source(UniversalImportResult(
                "stl", (object_id,),
                ("STL triangle geometry and facet orientation are imported. STL color/material extensions, UVs, scene hierarchy, transforms, and authored vertex normals are not represented.",),
            ), source, max_asset_bytes=max_asset_bytes, cancel_event=cancel_event)
            return _commit_import(scene, staged, result)
        if extension == ".3ds":
            result = import_3ds(source, staged)
            result = _preserve_source(UniversalImportResult("3ds", result.object_ids, result.warnings,
                                         result.assets, result.media_types), source,
                                    max_asset_bytes=max_asset_bytes, cancel_event=cancel_event)
            return _commit_import(scene, staged, result)
    except (OSError, ValueError) as exc:
        raise UniversalImportError(f"Could not import {source.name}: {exc}") from exc
    raise UniversalImportError(
        f"Standalone import for {extension or 'extensionless files'} is not implemented yet. "
        "Available Blender-free importers: .blend, .dae, .fbx, .gltf, .glb, .ma, .obj, .stl and .3ds."
    )
