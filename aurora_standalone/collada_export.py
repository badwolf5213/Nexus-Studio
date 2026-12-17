# SPDX-License-Identifier: GPL-2.0-or-later
"""Standalone static-mesh COLLADA 1.4.1 export for viewer upload workflows."""

from __future__ import annotations

from html import escape
import os
from pathlib import Path
import tempfile

from .obj_io import _world_point
from .scene import Scene, SceneError


# NLG Viewer COLLADA mesh import accepts polygon lists up to this many corners
# (crates/aurora-assets/src/import_mesh/collada.rs). Keep this export-side
# guard aligned so a DAE intended for that viewer is not silently rejected.
NLG_COLLADA_MAX_POLYGON_CORNERS = 4096


class ColladaExportError(ValueError):
    """Invalid scene data or an unsafe COLLADA export request."""


def _xml(value: str) -> str:
    return escape(value, quote=True)


def export_collada(
    path: str | os.PathLike[str],
    scene: Scene,
    object_ids: tuple[str, ...] | None = None,
) -> Path:
    """Write a meter-based, Z-up COLLADA 1.4.1 static mesh for viewer upload.

    Polygons and source scene geometry are preserved.
    This emits conventional diffuse colors and active per-corner UVs; it does not
    serialize rigs, fitted weights, animations, texture files, or physics meshes.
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
        obj = scene.objects[object_id]
        if obj.parent_id is not None:
            raise ColladaExportError("COLLADA export of parented objects is not supported; unparent them first")
        if any(len(face) > NLG_COLLADA_MAX_POLYGON_CORNERS for face in obj.mesh.faces):
            raise ColladaExportError(
                "NLG Viewer cannot import a COLLADA polygon with more than "
                f"{NLG_COLLADA_MAX_POLYGON_CORNERS:,} corners; triangulate or split the oversized polygon first"
            )
        objects.append(obj)

    target = Path(path).expanduser().resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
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
                         '<unit name="meter" meter="1"/><up_axis>Z_UP</up_axis></asset>\n')
            stream.write('<library_effects>\n')
            for index, obj in enumerate(objects):
                material = scene.materials.get(obj.material_id) if obj.material_id else None
                rgba = material.diffuse_color if material else (0.8, 0.8, 0.8, 1.0)
                color = " ".join(f"{component:.9g}" for component in rgba)
                stream.write(f'<effect id="effect-{index}"><profile_COMMON><technique sid="common">'
                             f'<lambert><diffuse><color>{color}</color></diffuse></lambert>'
                             f'</technique></profile_COMMON></effect>\n')
            stream.write('</library_effects><library_materials>\n')
            for index, obj in enumerate(objects):
                label = obj.name.strip() or f"Object {index + 1}"
                stream.write(f'<material id="material-{index}" name="{_xml(label)}">'
                             f'<instance_effect url="#effect-{index}"/></material>\n')
            stream.write('</library_materials><library_geometries>\n')
            for index, obj in enumerate(objects):
                mesh = obj.mesh
                mesh.validate()
                label = obj.name.strip() or f"Object {index + 1}"
                geometry_id = f"geometry-{index}"
                stream.write(f'<geometry id="{geometry_id}" name="{_xml(label)}"><mesh>')
                stream.write(f'<source id="positions-{index}"><float_array id="positions-array-{index}" count="{len(mesh.vertices) * 3}">')
                for point in mesh.vertices:
                    stream.write(" ".join(f"{value:.9g}" for value in _world_point(obj, point)) + " ")
                stream.write(f'</float_array><technique_common><accessor source="#positions-array-{index}" count="{len(mesh.vertices)}" stride="3">')
                stream.write('<param name="X" type="float"/><param name="Y" type="float"/><param name="Z" type="float"/>')
                stream.write('</accessor></technique_common></source>')
                uv_faces = mesh.uv_maps.get(mesh.active_uv_map or "")
                if uv_faces is not None:
                    corner_count = sum(len(face) for face in mesh.faces)
                    stream.write(f'<source id="uv-{index}"><float_array id="uv-array-{index}" count="{corner_count * 2}">')
                    for face_uvs in uv_faces:
                        for u, v in face_uvs:
                            stream.write(f"{u:.9g} {v:.9g} ")
                    stream.write(f'</float_array><technique_common><accessor source="#uv-array-{index}" count="{corner_count}" stride="2">')
                    stream.write('<param name="S" type="float"/><param name="T" type="float"/>')
                    stream.write('</accessor></technique_common></source>')
                stream.write(f'<vertices id="vertices-{index}"><input semantic="POSITION" source="#positions-{index}"/></vertices>')
                stream.write(f'<polylist count="{len(mesh.faces)}" material="material-symbol-{index}">')
                stream.write(f'<input semantic="VERTEX" source="#vertices-{index}" offset="0"/>')
                if uv_faces is not None:
                    stream.write(f'<input semantic="TEXCOORD" source="#uv-{index}" offset="1" set="0"/>')
                stream.write('<vcount>')
                stream.write(" ".join(str(len(face)) for face in mesh.faces))
                stream.write('</vcount><p>')
                uv_offset = 0
                for face_index, face in enumerate(mesh.faces):
                    for corner_index, vertex_index in enumerate(face):
                        stream.write(str(vertex_index))
                        if uv_faces is not None:
                            stream.write(f" {uv_offset + corner_index}")
                        stream.write(" ")
                    uv_offset += len(face)
                stream.write('</p></polylist></mesh></geometry>\n')
            stream.write('</library_geometries><library_visual_scenes><visual_scene id="scene" name="Aurora Nexus Scene">')
            for index, obj in enumerate(objects):
                label = obj.name.strip() or f"Object {index + 1}"
                stream.write(f'<node id="node-{index}" name="{_xml(label)}"><instance_geometry url="#geometry-{index}">')
                stream.write(f'<bind_material><technique_common><instance_material symbol="material-symbol-{index}" target="#material-{index}"/></technique_common></bind_material>')
                stream.write('</instance_geometry></node>')
            stream.write('</visual_scene></library_visual_scenes><scene><instance_visual_scene url="#scene"/></scene></COLLADA>\n')
            stream.flush()
            os.fsync(stream.fileno())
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
