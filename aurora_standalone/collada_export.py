# SPDX-License-Identifier: GPL-2.0-or-later
"""Standalone static-mesh COLLADA 1.4.1 export for viewer upload workflows."""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from html import escape
import math
import os
from pathlib import Path
import re
import tempfile
from typing import Mapping

from .scene import Scene, SceneError, SceneObject
from .viewport_render import ViewportRenderError, _transform_point, _world_matrices
from .task_control import ProgressCallback, check_cancelled, report_progress


# NLG Viewer COLLADA mesh import accepts polygon lists up to this many corners
# (crates/aurora-assets/src/import_mesh/collada.rs). Keep this export-side
# guard aligned so a DAE intended for that viewer is not silently rejected.
NLG_COLLADA_MAX_POLYGON_CORNERS = 4096

_IMAGE_EXTENSIONS = {
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/bmp": "bmp",
    "image/tga": "tga",
    "image/x-tga": "tga",
    "image/jp2": "jp2",
    "image/j2k": "j2k",
    "image/j2c": "j2c",
}


def _texture_extension(payload: bytes, media_type: str | None) -> str:
    """Choose a viewer-readable sidecar extension without trusting asset names."""
    detected = None
    if payload.startswith(b"\x89PNG\r\n\x1a\n"):
        detected = "png"
    elif payload.startswith(b"\xff\xd8\xff"):
        detected = "jpg"
    elif payload.startswith(b"BM"):
        detected = "bmp"
    elif payload.startswith(b"\xff\x4f"):
        detected = "j2c"
    elif payload[4:12] == b"jP  \r\n\x87\n":
        detected = "jp2"

    declared = _IMAGE_EXTENSIONS.get((media_type or "").casefold())
    if detected and declared and detected != declared and {detected, declared} != {"j2c", "j2k"}:
        raise ColladaExportError(f"Diffuse texture data does not match its declared media type ({media_type})")
    extension = detected or declared
    if extension is None:
        raise ColladaExportError(
            "Diffuse texture format is unsupported; use PNG, JPEG, BMP, TGA or JPEG 2000 before COLLADA export"
        )
    return extension


def _write_texture_sidecar(path: Path, payload: bytes, *, cancel_event=None, progress: ProgressCallback | None = None) -> None:
    """Create a sidecar without overwriting an existing user file."""
    if path.is_symlink():
        raise ColladaExportError(f"Refusing to replace a texture symlink: {path.name}")
    if path.exists():
        if not path.is_file() or path.stat().st_size != len(payload):
            raise ColladaExportError(f"A different file already exists at texture path {path.name}")
        digest = hashlib.sha256()
        with path.open("rb") as existing:
            while chunk := existing.read(1024 * 1024):
                digest.update(chunk)
        if digest.hexdigest() != hashlib.sha256(payload).hexdigest():
            raise ColladaExportError(f"A different file already exists at texture path {path.name}")
        return

    temporary = None
    try:
        with tempfile.NamedTemporaryFile("wb", prefix=f".{path.name}.", suffix=".tmp", dir=path.parent, delete=False) as stream:
            temporary = stream.name
            for offset in range(0, len(payload), 1024 * 1024):
                check_cancelled(cancel_event)
                stream.write(payload[offset:offset + 1024 * 1024])
                report_progress(progress, offset + min(1024 * 1024, len(payload) - offset), len(payload), "Writing texture sidecars")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        temporary = None
    finally:
        if temporary is not None:
            try:
                os.unlink(temporary)
            except OSError:
                pass


class ColladaExportError(ValueError):
    """Invalid scene data or an unsafe COLLADA export request."""


def _xml(value: str) -> str:
    return escape(value, quote=True)


def _collada_name(value: str) -> str:
    """Normalize display labels for COLLADA's NCName-typed name attributes."""
    normalized = re.sub(r"[^A-Za-z0-9_.-]", "_", value.strip())
    if not normalized or not re.match(r"[A-Za-z_]", normalized) or normalized.casefold().startswith("xml"):
        normalized = f"_{normalized}"
    return normalized


def _display_name_extra(value: str) -> str:
    return (
        '<extra><technique profile="AURORA_NEXUS"><display_name>'
        f'{_xml(value)}</display_name></technique></extra>'
    )


def export_collada(
    path: str | os.PathLike[str],
    scene: Scene,
    object_ids: tuple[str, ...] | None = None,
    *,
    assets: Mapping[str, bytes] | None = None,
    media_types: Mapping[str, str] | None = None,
    cancel_event=None,
    progress: ProgressCallback | None = None,
) -> Path:
    """Write a meter-based, Z-up COLLADA 1.4.1 static mesh for viewer upload.

    Polygons and source scene geometry are preserved with transforms baked into
    positions. Diffuse images are written as content-addressed sidecar files and
    referenced through standard COLLADA image/material bindings. Other map roles,
    rigs, fitted weights, animations, and physics meshes are not serialized.
    """
    try:
        scene.validate()
    except SceneError as exc:
        raise ColladaExportError(f"Cannot export invalid scene: {exc}") from exc
    selected = tuple(scene.objects) if object_ids is None else object_ids
    if not isinstance(selected, tuple) or not selected:
        raise ColladaExportError("Select one or more scene objects to export")
    if len(set(selected)) != len(selected):
        raise ColladaExportError("Select each scene object only once")
    objects = []
    for object_id in selected:
        if not isinstance(object_id, str) or object_id not in scene.objects:
            raise ColladaExportError(f"Unknown scene object: {object_id}")
        source_obj = scene.objects[object_id]
        obj = SceneObject.from_dict(source_obj.to_dict())
        if obj.modifiers:
            obj.mesh = obj.mesh.evaluated(obj.modifiers)
        if any(len(face) > NLG_COLLADA_MAX_POLYGON_CORNERS for face in obj.mesh.faces):
            raise ColladaExportError(
                "NLG Viewer cannot import a COLLADA polygon with more than "
                f"{NLG_COLLADA_MAX_POLYGON_CORNERS:,} corners; triangulate or split the oversized polygon first"
            )
        objects.append(obj)
    try:
        world_matrices = _world_matrices(scene)
    except (ViewportRenderError, KeyError, OverflowError, ValueError) as exc:
        raise ColladaExportError(f"Cannot export object hierarchy: {exc}") from exc

    world_reflections = {}
    for obj in objects:
        matrix = world_matrices[obj.id]
        a, b, c = (tuple(matrix[row][column] for column in range(3)) for row in range(3))
        determinant = (
            a[0] * (b[1] * c[2] - b[2] * c[1])
            - a[1] * (b[0] * c[2] - b[2] * c[0])
            + a[2] * (b[0] * c[1] - b[1] * c[0])
        )
        if not math.isfinite(determinant) or determinant == 0.0:
            raise ColladaExportError(f"{obj.name}: world transform is not finite and invertible")
        world_reflections[obj.id] = determinant < 0.0

    asset_payloads = assets or {}
    asset_types = media_types or {}
    texture_refs: dict[int, tuple[str, int]] = {}
    texture_payloads: dict[str, tuple[str, bytes]] = {}
    texture_indices: dict[str, int] = {}
    material_entries = []
    object_material_slots = []
    total_work = 1
    completed_work = 0
    next_effect = 0
    for object_index, obj in enumerate(objects):
        check_cancelled(cancel_event)
        mesh = obj.mesh
        face_materials = []
        face_indices_by_material: dict[str | None, list[int]] = {}
        for face_index in range(len(mesh.faces)):
            if face_index % 2048 == 0:
                check_cancelled(cancel_event)
            material_id = (mesh.face_material_ids[face_index] if mesh.face_material_ids else None) or obj.material_id
            face_materials.append(material_id)
            face_indices_by_material.setdefault(material_id, []).append(face_index)
        slot_ids = list(dict.fromkeys(face_materials)) or [obj.material_id]
        slots = []
        for slot_index, material_id in enumerate(slot_ids):
            effect_index = next_effect
            next_effect += 1
            symbol = (f"material-symbol-{object_index}" if slot_index == 0
                      else f"material-symbol-{object_index}-{slot_index}")
            entry = {
                "object_index": object_index,
                "slot_index": slot_index,
                "material_id": material_id,
                "effect_index": effect_index,
                "symbol": symbol,
                "face_indices": face_indices_by_material.get(material_id, []),
            }
            slots.append(entry)
            material_entries.append(entry)
            material = scene.materials.get(material_id) if material_id else None
            asset_id = material.texture_maps.get("diffuse") if material else None
            if not asset_id:
                continue
            if not mesh.active_uv_map or mesh.active_uv_map not in mesh.uv_maps:
                raise ColladaExportError(
                    f"{obj.name}: material {material.name!r} has a diffuse texture but the mesh has no active UV map"
                )
            payload = asset_payloads.get(asset_id)
            if not isinstance(payload, bytes) or not payload:
                raise ColladaExportError(f"Diffuse texture asset is missing from the project: {asset_id}")
            extension = _texture_extension(payload, asset_types.get(asset_id))
            digest = hashlib.sha256(payload).hexdigest()
            filename = f"AuroraTexture_{digest}.{extension}"
            if filename not in texture_payloads:
                texture_indices[filename] = len(texture_payloads)
                texture_payloads[filename] = (digest, payload)
            texture_refs[effect_index] = (filename, texture_indices[filename])
        object_material_slots.append((face_materials, slots))

    total_work = sum(
        len(obj.mesh.vertices) + sum(len(face) for face in obj.mesh.faces)
        + (sum(len(face) for face in obj.mesh.faces) if obj.mesh.uv_maps.get(obj.mesh.active_uv_map or "") is not None else 0)
        for obj in objects
    ) + sum(len(payload) for _, payload in texture_payloads.values())

    target = Path(path).expanduser().resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    exported_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", newline="\n", prefix=f".{target.name}.",
            suffix=".tmp", dir=target.parent, delete=False,
        ) as stream:
            temporary = stream.name
            stream.write('<?xml version="1.0" encoding="utf-8"?>\n')
            stream.write('<COLLADA xmlns="http://www.collada.org/2005/11/COLLADASchema" version="1.4.1">\n')
            stream.write('<asset><contributor><authoring_tool>Aurora Nexus</authoring_tool></contributor>'
                         f'<created>{exported_at}</created><modified>{exported_at}</modified>'
                         '<unit name="meter" meter="1"/><up_axis>Z_UP</up_axis></asset>\n')
            stream.write('<library_effects>\n')
            for entry in material_entries:
                check_cancelled(cancel_event)
                effect_index = entry["effect_index"]
                material = scene.materials.get(entry["material_id"]) if entry["material_id"] else None
                rgba = material.diffuse_color if material else (0.8, 0.8, 0.8, 1.0)
                color = " ".join(f"{component:.9g}" for component in rgba)
                texture = texture_refs.get(effect_index)
                if texture:
                    _, image_index = texture
                    stream.write(f'<effect id="effect-{effect_index}"><profile_COMMON>'
                                 f'<newparam sid="surface-{effect_index}"><surface type="2D"><init_from>image-{image_index}</init_from></surface></newparam>'
                                 f'<newparam sid="sampler-{effect_index}"><sampler2D><source>surface-{effect_index}</source></sampler2D></newparam>'
                                 f'<technique sid="common"><lambert><diffuse><texture texture="sampler-{effect_index}" texcoord="UVSET0"/></diffuse></lambert>'
                                 f'</technique></profile_COMMON></effect>\n')
                else:
                    stream.write(f'<effect id="effect-{effect_index}"><profile_COMMON><technique sid="common">'
                                 f'<lambert><diffuse><color>{color}</color></diffuse></lambert>'
                                 f'</technique></profile_COMMON></effect>\n')
            stream.write('</library_effects><library_geometries>\n')
            for index, obj in enumerate(objects):
                check_cancelled(cancel_event)
                mesh = obj.mesh
                mesh.validate()
                label = obj.name.strip() or f"Object {index + 1}"
                geometry_id = f"geometry-{index}"
                stream.write(f'<geometry id="{geometry_id}" name="{_collada_name(label)}"><mesh>')
                stream.write(f'<source id="positions-{index}"><float_array id="positions-array-{index}" count="{len(mesh.vertices) * 3}">')
                matrix = world_matrices[obj.id]
                for vertex_index, point in enumerate(mesh.vertices):
                    if vertex_index % 2048 == 0:
                        check_cancelled(cancel_event)
                        report_progress(progress, completed_work, total_work, "Writing COLLADA vertices")
                    world = _transform_point(matrix, point)
                    if any(not math.isfinite(value) or abs(value) > 3.402823466e38 for value in world):
                        raise ColladaExportError(
                            f"{obj.name}: transformed geometry exceeds the COLLADA float range"
                        )
                    stream.write(" ".join(f"{value:.9g}" for value in world) + " ")
                    completed_work += 1
                stream.write(f'</float_array><technique_common><accessor source="#positions-array-{index}" count="{len(mesh.vertices)}" stride="3">')
                stream.write('<param name="X" type="float"/><param name="Y" type="float"/><param name="Z" type="float"/>')
                stream.write('</accessor></technique_common></source>')
                uv_faces = mesh.uv_maps.get(mesh.active_uv_map or "")
                if uv_faces is not None:
                    corner_count = sum(len(face) for face in mesh.faces)
                    stream.write(f'<source id="uv-{index}"><float_array id="uv-array-{index}" count="{corner_count * 2}">')
                    for uv_index, face_uvs in enumerate(uv_faces):
                        if uv_index % 2048 == 0:
                            check_cancelled(cancel_event)
                        for u, v in face_uvs:
                            stream.write(f"{u:.9g} {v:.9g} ")
                            completed_work += 1
                    stream.write(f'</float_array><technique_common><accessor source="#uv-array-{index}" count="{corner_count}" stride="2">')
                    stream.write('<param name="S" type="float"/><param name="T" type="float"/>')
                    stream.write('</accessor></technique_common></source>')
                stream.write(f'<vertices id="vertices-{index}"><input semantic="POSITION" source="#positions-{index}"/></vertices>')
                _, slots = object_material_slots[index]
                uv_offsets = []
                running_uv_offset = 0
                for face in mesh.faces:
                    uv_offsets.append(running_uv_offset)
                    running_uv_offset += len(face)
                for entry in slots:
                    check_cancelled(cancel_event)
                    face_indices = entry["face_indices"]
                    if not face_indices and mesh.faces:
                        continue
                    stream.write(f'<polylist count="{len(face_indices)}" material="{entry["symbol"]}">')
                    stream.write(f'<input semantic="VERTEX" source="#vertices-{index}" offset="0"/>')
                    if uv_faces is not None:
                        stream.write(f'<input semantic="TEXCOORD" source="#uv-{index}" offset="1" set="0"/>')
                    stream.write('<vcount>')
                    stream.write(" ".join(str(len(mesh.faces[i])) for i in face_indices))
                    stream.write('</vcount><p>')
                    for face_index in face_indices:
                        if face_index % 2048 == 0:
                            check_cancelled(cancel_event)
                            report_progress(progress, completed_work, total_work, "Writing COLLADA faces")
                        face = mesh.faces[face_index]
                        corner_indices = range(len(face) - 1, -1, -1) if world_reflections[obj.id] else range(len(face))
                        for uv_corner in corner_indices:
                            vertex_index = face[uv_corner]
                            stream.write(str(vertex_index))
                            if uv_faces is not None:
                                stream.write(f" {uv_offsets[face_index] + uv_corner}")
                            stream.write(" ")
                            completed_work += 1
                    stream.write('</p></polylist>')
                stream.write('</mesh></geometry>\n')
            stream.write('</library_geometries>')
            if texture_payloads:
                stream.write('<library_images>\n')
                for index, filename in enumerate(texture_payloads):
                    stream.write(f'<image id="image-{index}" name="{_xml(filename)}"><init_from>{_xml(filename)}</init_from></image>\n')
                stream.write('</library_images>')
            stream.write('<library_materials>\n')
            for entry in material_entries:
                index = entry["effect_index"]
                obj = objects[entry["object_index"]]
                material = scene.materials.get(entry["material_id"]) if entry["material_id"] else None
                label = material.name if material else (obj.name.strip() or f"Object {entry['object_index'] + 1}")
                stream.write(f'<material id="material-{index}" name="{_collada_name(label)}">'
                             f'<instance_effect url="#effect-{index}"/>{_display_name_extra(label)}</material>\n')
            stream.write('</library_materials>')
            stream.write('<library_visual_scenes><visual_scene id="scene" name="Aurora_Nexus_Scene">')
            for index, obj in enumerate(objects):
                label = obj.name.strip() or f"Object {index + 1}"
                stream.write(f'<node id="node-{index}" name="{_collada_name(label)}"><instance_geometry url="#geometry-{index}">')
                stream.write('<bind_material><technique_common>')
                for entry in object_material_slots[index][1]:
                    effect_index = entry["effect_index"]
                    stream.write(f'<instance_material symbol="{entry["symbol"]}" target="#material-{effect_index}">')
                    if effect_index in texture_refs:
                        stream.write(
                            '<bind_vertex_input semantic="UVSET0" '
                            'input_semantic="TEXCOORD" input_set="0"/>'
                        )
                    stream.write('</instance_material>')
                stream.write('</technique_common></bind_material>')
                stream.write(f'</instance_geometry>{_display_name_extra(label)}</node>')
            stream.write('</visual_scene></library_visual_scenes><scene><instance_visual_scene url="#scene"/></scene></COLLADA>\n')
            stream.flush()
            os.fsync(stream.fileno())
        check_cancelled(cancel_event)
        for filename, (_, payload) in texture_payloads.items():
            _write_texture_sidecar(target.parent / filename, payload, cancel_event=cancel_event, progress=progress)
        check_cancelled(cancel_event)
        report_progress(progress, total_work, total_work, "Finalizing COLLADA")
        os.replace(temporary, target)
        temporary = None
    except ColladaExportError:
        raise
    except (OSError, MemoryError) as exc:
        detail = "insufficient memory while writing geometry" if isinstance(exc, MemoryError) else str(exc)
        raise ColladaExportError(f"Could not write COLLADA export: {detail}") from exc
    finally:
        if temporary is not None:
            try:
                os.unlink(temporary)
            except OSError:
                pass
    return target
