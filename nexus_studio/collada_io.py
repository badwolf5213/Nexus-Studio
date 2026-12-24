# SPDX-License-Identifier: GPL-2.0-or-later
"""Bounded COLLADA 1.4 mesh import for the Blender-free scene core."""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import math
import mimetypes
import os
from pathlib import Path
import re
from urllib.parse import unquote, urlsplit
import uuid
import xml.etree.ElementTree as ET

from .rigging import Bone, ColladaSkinControllerData, RiggingError, Skeleton, UnresolvedSkinData
from .scene import Material, MeshData, Scene, SceneError
from .smoothing import groups_from_normals
from .task_control import ProgressCallback, TaskCancelled, check_cancelled, report_progress


# COLLADA is verbose text. Geometry limits are separate from byte limits so a
# compact but pathological document cannot allocate unbounded Python objects.
MAX_DAE_BYTES = 2 * 1024 * 1024 * 1024
MAX_XML_ELEMENTS = 500_000
MAX_XML_DEPTH = 256
MAX_DAE_FLOATS = 120_000_000
MAX_DAE_POLYGONS = 10_000_000
MAX_DAE_VERTICES = 10_000_000
MAX_DAE_GEOMETRIES = 100_000
MAX_DAE_INSTANCES = 100_000
MAX_DAE_INDICES = 60_000_000
MAX_DAE_INDEX_TEXT_BYTES = 512 * 1024 * 1024
MAX_DAE_TEXTURE_BYTES = 256 * 1024 * 1024
PACKAGE_TEXTURE_DIRECTORIES = frozenset({
    "asset", "assets", "image", "images", "map", "maps", "material", "materials",
    "material_maps", "texture", "textures",
})


class ColladaImportError(ValueError):
    """A COLLADA file is malformed, unsupported, or exceeds safe import limits."""


@dataclass(frozen=True)
class ColladaImportResult:
    object_ids: tuple[str, ...]
    warnings: tuple[str, ...]
    assets: dict[str, bytes] = field(default_factory=dict)
    media_types: dict[str, str] = field(default_factory=dict)


_IDENTITY = (
    (1.0, 0.0, 0.0, 0.0),
    (0.0, 1.0, 0.0, 0.0),
    (0.0, 0.0, 1.0, 0.0),
    (0.0, 0.0, 0.0, 1.0),
)


def _tag(element) -> str:
    return element.tag.rsplit("}", 1)[-1]


def _children(element, name: str):
    return [child for child in element if _tag(child) == name]


def _descendants(element, name: str):
    return [child for child in element.iter() if child is not element and _tag(child) == name]


def _text_numbers(element, count: int | None = None, *, cancel_event=None) -> list[float]:
    try:
        values = []
        text = element.text or ""
        for index, match in enumerate(re.finditer(r"\S+", text)):
            if index % 16384 == 0:
                check_cancelled(cancel_event)
            if index >= MAX_DAE_FLOATS:
                raise ColladaImportError(f"COLLADA array exceeds the {MAX_DAE_FLOATS:,}-float limit")
            values.append(float(match.group(0)))
    except ColladaImportError:
        raise
    except ValueError as exc:
        raise ColladaImportError(f"Invalid number in COLLADA <{_tag(element)}>") from exc
    if (count is not None and len(values) != count) or any(not math.isfinite(value) for value in values):
        raise ColladaImportError(f"Invalid numeric data in COLLADA <{_tag(element)}>")
    return values


def _int_value(value: str, label: str) -> int:
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise ColladaImportError(f"Invalid integer for COLLADA {label}") from exc


def _multiply(left, right):
    result = tuple(tuple(sum(left[row][k] * right[k][column] for k in range(4)) for column in range(4)) for row in range(4))
    if any(not math.isfinite(value) for row in result for value in row):
        raise ColladaImportError("COLLADA node transform overflows numeric range")
    return result


def _transform_matrix(node):
    result = _IDENTITY
    for item in node:
        kind = _tag(item)
        if kind == "translate":
            x, y, z = _text_numbers(item, 3)
            operation = [list(row) for row in _IDENTITY]
            operation[0][3], operation[1][3], operation[2][3] = x, y, z
        elif kind == "scale":
            x, y, z = _text_numbers(item, 3)
            operation = [list(row) for row in _IDENTITY]
            operation[0][0], operation[1][1], operation[2][2] = x, y, z
        elif kind == "rotate":
            x, y, z, degrees = _text_numbers(item, 4)
            length = math.sqrt(x * x + y * y + z * z)
            if length <= 1e-12:
                raise ColladaImportError("COLLADA rotation has a zero-length axis")
            x, y, z = x / length, y / length, z / length
            angle = math.radians(degrees)
            cosine, sine, inverse = math.cos(angle), math.sin(angle), 1.0 - math.cos(angle)
            operation = [
                [cosine + x*x*inverse, x*y*inverse - z*sine, x*z*inverse + y*sine, 0.0],
                [y*x*inverse + z*sine, cosine + y*y*inverse, y*z*inverse - x*sine, 0.0],
                [z*x*inverse - y*sine, z*y*inverse + x*sine, cosine + z*z*inverse, 0.0],
                [0.0, 0.0, 0.0, 1.0],
            ]
        elif kind == "matrix":
            values = _text_numbers(item, 16)
            operation = [list(values[row * 4:(row + 1) * 4]) for row in range(4)]
        elif kind in {"lookat", "skew"}:
            raise ColladaImportError(f"COLLADA <{kind}> node transforms are not supported")
        else:
            continue
        result = _multiply(result, operation)
    return result


def _point(matrix, point, unit_scale: float, up_axis: str):
    x, y, z = point
    transformed = tuple(sum(matrix[row][column] * value for column, value in enumerate((x, y, z, 1.0))) for row in range(3))
    x, y, z = (value * unit_scale for value in transformed)
    if up_axis == "Y_UP":
        result = (x, -z, y)
    elif up_axis == "X_UP":
        result = (-z, y, x)
    else:
        result = (x, y, z)
    if any(not math.isfinite(value) for value in result):
        raise ColladaImportError("COLLADA transformed vertex exceeds the numeric range")
    return result


def _source_arrays(mesh_element, *, cancel_event=None):
    sources = {}
    total_floats = 0
    for source in _children(mesh_element, "source"):
        source_id = source.get("id")
        array = next((child for child in source if _tag(child) == "float_array"), None)
        accessor = next((item for technique in _children(source, "technique_common") for item in _children(technique, "accessor")), None)
        if not source_id or array is None or accessor is None:
            continue
        if source_id in sources:
            raise ColladaImportError(f"COLLADA contains duplicate source ID {source_id!r}")
        values = _text_numbers(array, cancel_event=cancel_event)
        total_floats += len(values)
        if total_floats > MAX_DAE_FLOATS:
            raise ColladaImportError(f"COLLADA mesh exceeds the {MAX_DAE_FLOATS:,}-float safety limit")
        declared_array_count = _int_value(array.get("count", str(len(values))), "float array count")
        stride = _int_value(accessor.get("stride", "1"), "accessor stride")
        offset = _int_value(accessor.get("offset", "0"), "accessor offset")
        count = _int_value(accessor.get("count", "0"), "accessor count")
        if accessor.get("source", "").lstrip("#") != array.get("id"):
            raise ColladaImportError(f"COLLADA source {source_id!r} accessor references a different array")
        if declared_array_count != len(values) or stride < 1 or stride > 16 or offset < 0 or count < 0 or count > MAX_DAE_FLOATS:
            raise ColladaImportError("COLLADA accessor declares invalid or excessive dimensions")
        if offset + count * stride > len(values):
            raise ColladaImportError(f"COLLADA source {source_id!r} accessor exceeds its float array")
        sources[source_id] = (values, stride, offset, count)
    return sources


def _make_mesh(geometry, *, cancel_event=None, progress: ProgressCallback | None = None):
    mesh_element = next(iter(_children(geometry, "mesh")), None)
    if mesh_element is None:
        raise ColladaImportError("COLLADA geometry has no <mesh>")
    sources = _source_arrays(mesh_element, cancel_event=cancel_event)
    vertices_map = {}
    vertex_normal_sources = {}
    for vertices in _children(mesh_element, "vertices"):
        position = next((item.get("source", "").lstrip("#") for item in _children(vertices, "input") if item.get("semantic") == "POSITION"), None)
        if position:
            vertices_id = vertices.get("id", "")
            if not vertices_id or vertices_id in vertices_map:
                raise ColladaImportError("COLLADA contains a missing or duplicate vertices ID")
            vertices_map[vertices_id] = position
            shared = next((item.get("source", "").lstrip("#") for item in _children(vertices, "input")
                           if item.get("semantic") == "NORMAL"), None)
            if shared:
                vertex_normal_sources[vertices_id] = shared

    raw_vertices = []
    vertex_source_bases = {}
    faces = []
    uv_faces = []
    face_material_symbols = []
    any_uv = False
    corner_normals: list | None = []  # None once a part of the mesh has no usable normals
    total_indices = 0
    for primitive in mesh_element:
        check_cancelled(cancel_event)
        kind = _tag(primitive)
        if kind not in {"triangles", "polylist", "polygons", "trifans", "tristrips"}:
            continue
        inputs = _children(primitive, "input")
        if not inputs:
            raise ColladaImportError(f"COLLADA <{kind}> has no input declarations")
        offsets = [_int_value(item.get("offset", "0"), "input offset") for item in inputs]
        if any(value < 0 or value > 32 for value in offsets):
            raise ColladaImportError("COLLADA primitive input offset is invalid")
        tuple_width = max(offsets) + 1
        vertex_input = next((item for item in inputs if item.get("semantic") == "VERTEX"), None)
        position_input = next((item for item in inputs if item.get("semantic") == "POSITION"), None)
        if position_input is None and vertex_input is not None:
            position_source = vertices_map.get(vertex_input.get("source", "").lstrip("#"))
            vertex_offset = _int_value(vertex_input.get("offset", "0"), "vertex input offset")
        elif position_input is not None:
            position_source = position_input.get("source", "").lstrip("#")
            vertex_offset = _int_value(position_input.get("offset", "0"), "position input offset")
        else:
            raise ColladaImportError("COLLADA primitive has no position input")
        if position_source not in sources:
            raise ColladaImportError(f"COLLADA position source {position_source!r} is missing")
        if position_source not in vertex_source_bases:
            pos_values, pos_stride, pos_start, pos_count = sources[position_source]
            if pos_stride < 3 or pos_count > MAX_DAE_VERTICES or len(raw_vertices) + pos_count > MAX_DAE_VERTICES:
                raise ColladaImportError("COLLADA position source exceeds the vertex limit or has an invalid stride")
            vertex_source_bases[position_source] = len(raw_vertices)
            for index in range(pos_count):
                if index % 8192 == 0:
                    check_cancelled(cancel_event)
                    report_progress(progress, index, pos_count, "Building COLLADA geometry")
                start = pos_start + index * pos_stride
                raw_vertices.append(tuple(pos_values[start:start + 3]))
        uv_input = min(
            (item for item in inputs if item.get("semantic") == "TEXCOORD"),
            key=lambda item: _int_value(item.get("set", "0"), "texture-coordinate set"),
            default=None,
        )
        uv_source = uv_input.get("source", "").lstrip("#") if uv_input is not None else None
        uv_offset = _int_value(uv_input.get("offset", "0"), "UV input offset") if uv_input is not None else None
        if uv_source is not None and uv_source not in sources:
            raise ColladaImportError(f"COLLADA texture-coordinate source {uv_source!r} is missing")
        if uv_source is not None:
            any_uv = True

        # Normals only decide which edges look smooth, so bad ones are left out instead of refused.
        normal_input = next((item for item in inputs if item.get("semantic") == "NORMAL"), None)
        if normal_input is not None:
            normal_source = sources.get(normal_input.get("source", "").lstrip("#"))
            normal_offset = _int_value(normal_input.get("offset", "0"), "normal input offset")
        else:
            normal_source = sources.get(vertex_normal_sources.get(
                vertex_input.get("source", "").lstrip("#") if vertex_input is not None else None))
            normal_offset = vertex_offset
        if normal_source is None or normal_source[1] < 3:
            corner_normals = None

        p_elements = _children(primitive, "p")
        if kind == "polygons":
            records = []
            for polygon_element in p_elements:
                flat_polygon = _text_indices(polygon_element.text, cancel_event=cancel_event)
                if len(flat_polygon) % tuple_width:
                    raise ColladaImportError("COLLADA polygon has an incomplete vertex tuple")
                records.append([
                    flat_polygon[index:index + tuple_width]
                    for index in range(0, len(flat_polygon), tuple_width)
                ])
        elif kind in {"trifans", "tristrips"}:
            if not p_elements:
                raise ColladaImportError(f"COLLADA <{kind}> has no index strips")
            records = []
            for polygon_element in p_elements:
                flat = _text_indices(polygon_element.text, cancel_event=cancel_event)
                if len(flat) % tuple_width:
                    raise ColladaImportError(f"COLLADA <{kind}> has an incomplete vertex tuple")
                strip = [flat[index:index + tuple_width] for index in range(0, len(flat), tuple_width)]
                if len(strip) < 3:
                    raise ColladaImportError(f"COLLADA <{kind}> contains fewer than three vertices")
                if kind == "trifans":
                    records.extend((strip[0], strip[index], strip[index + 1])
                                   for index in range(1, len(strip) - 1))
                else:
                    records.extend((strip[index], strip[index + 1], strip[index + 2])
                                   if index % 2 == 0 else
                                   (strip[index + 1], strip[index], strip[index + 2])
                                   for index in range(len(strip) - 2))
        else:
            if len(p_elements) != 1:
                raise ColladaImportError(f"COLLADA <{kind}> must contain one index list")
            flat = _text_indices(p_elements[0].text, cancel_event=cancel_event)
            if len(flat) % tuple_width:
                raise ColladaImportError("COLLADA primitive index list has an incomplete vertex tuple")
            tuples = [flat[index:index + tuple_width] for index in range(0, len(flat), tuple_width)]
            if kind == "triangles":
                if len(tuples) % 3:
                    raise ColladaImportError("COLLADA triangle list does not contain groups of three")
                records = [tuples[index:index + 3] for index in range(0, len(tuples), 3)]
            elif kind == "polylist":
                counts = _text_indices(next(iter(_children(primitive, "vcount")), None).text if _children(primitive, "vcount") else "", cancel_event=cancel_event)
                cursor = 0
                records = []
                for count in counts:
                    if count < 3 or cursor + count > len(tuples):
                        raise ColladaImportError("COLLADA polylist has invalid polygon counts")
                    records.append(tuples[cursor:cursor + count])
                    cursor += count
                if cursor != len(tuples):
                    raise ColladaImportError("COLLADA polylist has unreferenced indices")
        total_indices += sum(len(polygon) * tuple_width for polygon in records)
        if total_indices > MAX_DAE_INDICES:
            raise ColladaImportError(f"COLLADA mesh exceeds the {MAX_DAE_INDICES:,}-index safety limit")
        declared_polygon_count = primitive.get("count")
        if declared_polygon_count is not None and _int_value(declared_polygon_count, "primitive count") != len(records):
            raise ColladaImportError(f"COLLADA <{kind}> count does not match its polygon data")

        for polygon_index, polygon in enumerate(records):
            if polygon_index % 2048 == 0:
                check_cancelled(cancel_event)
                report_progress(progress, polygon_index, len(records), "Building COLLADA faces")
            if len(polygon) < 3 or len(faces) >= MAX_DAE_POLYGONS:
                raise ColladaImportError("COLLADA mesh has a degenerate or excessive polygon count")
            face = []
            face_uvs = []
            for entry in polygon:
                index_tuple = entry
                position_index = index_tuple[vertex_offset]
                pos_values, pos_stride, pos_start, pos_count = sources[position_source]
                if position_index < 0 or position_index >= pos_count or pos_stride < 3:
                    raise ColladaImportError("COLLADA polygon references an invalid position")
                face.append(vertex_source_bases[position_source] + position_index)
                if uv_source is not None:
                    uv_index = index_tuple[uv_offset]
                    uv_values, uv_stride, uv_start, uv_count = sources[uv_source]
                    if uv_index < 0 or uv_index >= uv_count or uv_stride < 2:
                        raise ColladaImportError("COLLADA polygon references invalid texture coordinates")
                    offset = uv_start + uv_index * uv_stride
                    face_uvs.append((uv_values[offset], uv_values[offset + 1]))
                else:
                    face_uvs.append((0.0, 0.0))
                if corner_normals is not None:
                    normal_values, normal_stride, normal_start, normal_count = normal_source
                    if 0 <= index_tuple[normal_offset] < normal_count:
                        offset = normal_start + index_tuple[normal_offset] * normal_stride
                        corner_normals.append(tuple(normal_values[offset:offset + 3]))
                    else:
                        corner_normals = None
            faces.append(tuple(face))
            uv_faces.append(face_uvs)
            face_material_symbols.append(primitive.get("material"))
    if not faces:
        raise ColladaImportError("COLLADA mesh contains no supported triangles, polylist, or polygons")
    if len(raw_vertices) > MAX_DAE_VERTICES:
        raise ColladaImportError(f"COLLADA mesh exceeds the {MAX_DAE_VERTICES:,}-vertex import limit")
    mesh = MeshData(raw_vertices, faces)
    # The loop-local vertices above deliberately preserve per-corner texture seams.
    if any_uv:
        mesh.uv_maps["UVMap"] = uv_faces
        mesh.active_uv_map = "UVMap"
    try:
        mesh.validate()
    except SceneError as exc:
        raise ColladaImportError(f"Imported COLLADA geometry is invalid: {exc}") from exc
    if corner_normals:
        mesh.face_smoothing = groups_from_normals(raw_vertices, faces, corner_normals)
    return mesh, face_material_symbols


def _text_indices(value: str | None, *, cancel_event=None) -> list[int]:
    if value is not None:
        byte_count = 0
        for offset in range(0, len(value), 1024 * 1024):
            check_cancelled(cancel_event)
            byte_count += len(value[offset:offset + 1024 * 1024].encode("utf-8"))
            if byte_count > MAX_DAE_INDEX_TEXT_BYTES:
                raise ColladaImportError(f"COLLADA index text exceeds the {MAX_DAE_INDEX_TEXT_BYTES // (1024 * 1024)} MiB safety limit")
    try:
        indices = []
        for index, match in enumerate(re.finditer(r"\S+", value or "")):
            if index % 16384 == 0:
                check_cancelled(cancel_event)
            if index >= MAX_DAE_INDICES:
                raise ColladaImportError(f"COLLADA index list exceeds the {MAX_DAE_INDICES:,}-index safety limit")
            indices.append(int(match.group(0)))
        return indices
    except ColladaImportError:
        raise
    except ValueError as exc:
        raise ColladaImportError("COLLADA index list contains a non-integer") from exc


def _nexus_display_name(element) -> str | None:
    for extra in _children(element, "extra"):
        for technique in _children(extra, "technique"):
            if technique.get("profile") not in {"NEXUS_STUDIO", "AURORA_NEXUS"}:
                continue
            display_name = next(iter(_children(technique, "display_name")), None)
            if display_name is not None and display_name.text and display_name.text.strip():
                return display_name.text.strip()
    return None


def _geometry_instances(root, geometries):
    scene = next(iter(_children(root, "scene")), None)
    instance = next(iter(_children(scene, "instance_visual_scene")), None) if scene is not None else None
    visual_scenes = {item.get("id"): item for library in _children(root, "library_visual_scenes") for item in _children(library, "visual_scene")}
    visual = visual_scenes.get(instance.get("url", "").lstrip("#")) if instance is not None else None
    controllers = {}
    for library in _children(root, "library_controllers"):
        for item in _children(library, "controller"):
            controller_id = item.get("id")
            if not controller_id or controller_id in controllers:
                raise ColladaImportError("COLLADA contains a controller with a missing or duplicate ID")
            controllers[controller_id] = item
    instances = []

    def material_bindings(item):
        bindings = {}
        bind_material = next(iter(_children(item, "bind_material")), None)
        technique = next(iter(_children(bind_material, "technique_common")), None) if bind_material is not None else None
        if technique is not None:
            for binding in _children(technique, "instance_material"):
                symbol, target = binding.get("symbol"), binding.get("target")
                if symbol and target:
                    bindings[symbol] = target.lstrip("#")
        return bindings

    def local_reference(value: str | None, label: str) -> str:
        if not value or not value.startswith("#") or len(value) < 2 or value[1:].startswith("#"):
            raise ColladaImportError(f"COLLADA {label} must use a local fragment reference")
        if len(value[1:].encode("utf-8")) > 512 or any(ord(char) < 32 for char in value[1:]):
            raise ColladaImportError(f"COLLADA {label} exceeds the 512-byte reference limit")
        return value[1:]

    def controller_instance(item):
        controller_id = local_reference(item.get("url"), "controller reference")
        controller = controllers.get(controller_id)
        if controller is None:
            raise ColladaImportError("COLLADA scene references a missing controller")
        skins = _children(controller, "skin")
        morphs = _children(controller, "morph")
        if len(skins) + len(morphs) != 1:
            raise ColladaImportError("COLLADA controller must contain exactly one supported skin or morph source")
        skin = skins[0] if skins else None
        morph = morphs[0] if morphs else None
        source = skin.get("source") if skin is not None else morph.get("source")
        geometry_id = local_reference(source, "controller geometry source")
        geometry = geometries.get(geometry_id)
        if geometry is None:
            raise ColladaImportError("COLLADA controller references a missing source geometry")
        skeleton_refs = []
        for skeleton in _children(item, "skeleton"):
            skeleton_refs.append(local_reference((skeleton.text or "").strip(), "controller skeleton reference"))
        if len(skeleton_refs) > 2048 or sum(len(value.encode("utf-8")) for value in skeleton_refs) > 64 * 1024:
            raise ColladaImportError("COLLADA controller has too many skeleton references to retain safely")
        controller_data = {
            "id": controller_id,
            "kind": "skin" if skin is not None else "morph",
            "source_geometry_id": geometry_id,
            "skeleton_refs": skeleton_refs,
            "status": "preserved_uninterpreted",
        }
        if skin is not None:
            vertex_weights = next(iter(_children(skin, "vertex_weights")), None)
            if vertex_weights is not None and vertex_weights.get("count") is not None:
                count = _int_value(vertex_weights.get("count"), "vertex_weights count")
                if count < 0 or count > MAX_DAE_VERTICES:
                    raise ColladaImportError("COLLADA vertex_weights count exceeds the supported vertex limit")
                controller_data["vertex_weight_vertex_count"] = count
            joints = next(iter(_children(skin, "joints")), None)
            joint_source = next((entry.get("source") for entry in _children(joints, "input")
                                 if entry.get("semantic") == "JOINT"), None) if joints is not None else None
            if joint_source:
                source_id = local_reference(joint_source, "joint-name source")
                source_element = next((entry for entry in _children(skin, "source")
                                       if entry.get("id") == source_id), None)
                if source_element is not None:
                    name_array = next((entry for entry in _children(source_element, "Name_array")
                                       + _children(source_element, "IDREF_array")), None)
                    if name_array is not None and name_array.get("count") is not None:
                        count = _int_value(name_array.get("count"), "joint-name count")
                        if count < 0 or count > MAX_DAE_VERTICES:
                            raise ColladaImportError("COLLADA joint-name count exceeds the supported limit")
                        controller_data["joint_count"] = count
        return geometry, controller_data, controller

    def visit(node, parent_matrix, depth):
        if depth > MAX_XML_DEPTH:
            raise ColladaImportError("COLLADA node hierarchy exceeds the 256-level safety limit")
        world = _multiply(parent_matrix, _transform_matrix(node))
        node_name = _nexus_display_name(node) or node.get("name") or node.get("id") or "Object"
        for item in _children(node, "instance_geometry"):
            geometry = geometries.get(item.get("url", "").lstrip("#"))
            if geometry is None:
                raise ColladaImportError("COLLADA scene references a missing geometry")
            instances.append((geometry, node_name, world, material_bindings(item), None, None, None))
            if len(instances) > MAX_DAE_INSTANCES:
                raise ColladaImportError("COLLADA scene exceeds the 100,000-instance limit")
        for item in _children(node, "instance_controller"):
            geometry, controller_data, controller = controller_instance(item)
            instances.append((geometry, node_name, world, material_bindings(item), controller_data, item, controller))
            if len(instances) > MAX_DAE_INSTANCES:
                raise ColladaImportError("COLLADA scene exceeds the 100,000-instance limit")
        for child in _children(node, "node"):
            visit(child, world, depth + 1)

    if visual is not None:
        for node in _children(visual, "node"):
            visit(node, _IDENTITY, 1)
    else:
        instances.extend((geometry, geometry.get("name") or geometry.get("id") or "Object",
                          _IDENTITY, {}, None, None, None)
                         for geometry in geometries.values())
    return instances


def _array_accessor(source, *, strings: bool = False, cancel_event=None):
    arrays = [child for child in source if _tag(child) in {"float_array", "Name_array", "IDREF_array"}]
    accessors = [accessor for technique in _children(source, "technique_common")
                 for accessor in _children(technique, "accessor")]
    if len(arrays) != 1 or len(accessors) != 1:
        raise ColladaImportError("COLLADA controller source must have exactly one array and accessor")
    array, accessor = arrays[0], accessors[0]
    if strings != (_tag(array) in {"Name_array", "IDREF_array"}):
        raise ColladaImportError("COLLADA controller array type does not match its use")
    if not array.get("id"):
        raise ColladaImportError("COLLADA controller array is missing its ID")
    local_ref = accessor.get("source")
    if not local_ref or not local_ref.startswith("#") or local_ref[1:] != array.get("id"):
        raise ColladaImportError("COLLADA controller accessor references a missing or nonlocal array")
    count = _int_value(accessor.get("count"), "controller accessor count")
    stride = _int_value(accessor.get("stride", "1"), "controller accessor stride")
    offset = _int_value(accessor.get("offset", "0"), "controller accessor offset")
    array_count = _int_value(array.get("count"), "controller source array count")
    if count < 0 or count > MAX_DAE_INDICES or stride < 1 or stride > 256 or offset < 0:
        raise ColladaImportError("COLLADA controller accessor count, stride, or offset is invalid")
    values = ([match.group(0) for match in re.finditer(r"\S+", array.text or "")]
              if strings else _text_numbers(array, cancel_event=cancel_event))
    if len(values) != array_count or array_count > MAX_DAE_FLOATS:
        raise ColladaImportError("COLLADA controller source array count does not match its data")
    if count and offset + (count - 1) * stride + stride > len(values):
        raise ColladaImportError("COLLADA controller accessor exceeds its source array")
    if strings:
        records = [values[offset + index * stride: offset + index * stride + stride]
                   for index in range(count)]
    else:
        records = [values[offset + index * stride: offset + index * stride + stride]
                   for index in range(count)]
    return records, stride


def _collada_matrix(values: list[float]) -> list[float]:
    """Convert COLLADA matrix records to the row-major matrix convention used by Scene.

    COLLADA's accessor records are consumed in their declared component order;
    pycollada exposes the same records as a 4x4 row-major array.
    """
    if len(values) != 16:
        raise ColladaImportError("COLLADA controller matrix must contain exactly 16 values")
    return [float(value) for value in values]


def _matrix_is_identity(matrix, tolerance=1e-8) -> bool:
    return all(abs(matrix[row][column] - _IDENTITY[row][column]) <= tolerance
               for row in range(4) for column in range(4))


def _controller_joint_hierarchy(root, joint_names, inverse_bind_matrices, skeleton_refs,
                                controller_world, *, unit_scale, up_axis):
    """Build a source skeleton only when the referenced hierarchy is complete and bind-space is simple."""
    blockers = []
    visual_instance = next(iter(_children(next(iter(_children(root, "scene")), None),
                                         "instance_visual_scene")), None)
    visual_scenes = {item.get("id"): item for library in _children(root, "library_visual_scenes")
                     for item in _children(library, "visual_scene")}
    visual = (visual_scenes.get(visual_instance.get("url", "").lstrip("#"))
              if visual_instance is not None else None)
    node_by_id = {}
    parent_by_id = {}
    world_by_id = {}

    def visit(node, parent_id, parent_world, depth):
        if depth > MAX_XML_DEPTH:
            raise ColladaImportError("COLLADA joint hierarchy exceeds the 256-level limit")
        node_id = node.get("id")
        if node_id:
            if node_id in node_by_id:
                raise ColladaImportError("COLLADA visual scene contains duplicate node IDs")
            node_by_id[node_id] = node
            parent_by_id[node_id] = parent_id
        world = _multiply(parent_world, _transform_matrix(node))
        if node_id:
            world_by_id[node_id] = world
        for child in _children(node, "node"):
            visit(child, node_id, world, depth + 1)

    if visual is None:
        blockers.append("the active visual scene containing skeleton joints is unavailable")
    else:
        for node in _children(visual, "node"):
            visit(node, None, _IDENTITY, 1)
    refs = [value for value in skeleton_refs if value]
    if not refs:
        blockers.append("the controller provides no explicit skeleton root references")
    if up_axis != "Z_UP" or not math.isclose(unit_scale, 1.0, rel_tol=0.0, abs_tol=1e-9):
        blockers.append("controller bind-space conversion is only reviewed for Z_UP meter documents")
    missing_refs = [reference for reference in refs if reference not in node_by_id]
    if missing_refs:
        blockers.append(f"{len(missing_refs)} controller skeleton references do not resolve to visual-scene nodes")

    palette_nodes = {}
    ambiguous = []
    for name in joint_names:
        node = node_by_id.get(name)
        if node is None or node.get("type") != "JOINT":
            ambiguous.append(name)
        else:
            palette_nodes[name] = node
    if ambiguous:
        blockers.append(f"{len(ambiguous)} palette joint names do not resolve exactly to unique JOINT node IDs")
    if len({name.casefold() for name in joint_names}) != len(joint_names):
        blockers.append("the controller joint palette contains duplicate names")

    covered = set()
    def cover(node):
        node_id = node.get("id")
        if node_id and node.get("type") == "JOINT":
            covered.add(node_id)
        for child in _children(node, "node"):
            cover(child)
    for reference in refs:
        node = node_by_id.get(reference)
        if node is not None:
            if node.get("type") != "JOINT":
                blockers.append(f"controller skeleton reference {reference!r} is not a JOINT node")
            cover(node)
    if not set(joint_names).issubset(covered):
        blockers.append("not every weighted palette joint is inside the controller's referenced skeleton roots")

    if not _matrix_is_identity(controller_world):
        blockers.append("the controller instance has a nonidentity scene transform; bind-space conversion is not yet reviewable")
    if refs and not missing_refs:
        ref_parents = {parent_by_id.get(reference) for reference in refs}
        if len(ref_parents) != 1 or None in ref_parents:
            blockers.append("controller skeleton references do not share one verifiable hierarchy root")
        else:
            wrapper_id = next(iter(ref_parents))
            if not _matrix_is_identity(world_by_id.get(wrapper_id, _IDENTITY)):
                blockers.append("the referenced skeleton root has a nonidentity scene transform")

    if blockers:
        return None, blockers

    bone_ids = {name: str(uuid.uuid4()) for name in joint_names}
    bones = []
    inverse_by_name = dict(zip(joint_names, inverse_bind_matrices))
    for name in joint_names:
        node = palette_nodes[name]
        node_id = node.get("id")
        global_matrix = world_by_id[node_id]
        head = tuple(global_matrix[row][3] for row in range(3))
        child = next((child for child in _children(node, "node")
                      if child.get("type") == "JOINT" and child.get("id") in bone_ids), None)
        if child is not None:
            child_head = world_by_id[child.get("id")]
            tail = tuple(child_head[row][3] for row in range(3))
        else:
            direction = tuple(global_matrix[row][1] for row in range(3))
            length = math.sqrt(sum(value * value for value in direction))
            if length < 1e-9:
                direction, length = (0.0, 0.0, 1.0), 1.0
            tail = tuple(head[axis] + direction[axis] * 0.05 / length for axis in range(3))
        if math.dist(head, tail) < 1e-8:
            tail = (head[0], head[1], head[2] + 0.01)
        parent_node = parent_by_id.get(node_id)
        parent_id = bone_ids.get(parent_node)
        bones.append(Bone(
            bone_ids[name], name, parent_id, head, tail,
            rest_matrix=tuple(tuple(row) for row in global_matrix),
            inverse_bind_matrix=tuple(tuple(inverse_by_name[name][row * 4 + column]
                                             for column in range(4)) for row in range(4)),
            use_deform=True, inverse_bind_source="source", rest_transform_source="source",
        ))
    try:
        skeleton = Skeleton(str(uuid.uuid4()), "COLLADA " + (visual.get("name") or "Skin"), bones=bones,
                            profile_id="collada_controller_import")
        skeleton.validate()
    except (RiggingError, ValueError) as exc:
        return None, [f"the referenced joint hierarchy cannot be represented safely: {exc}"]
    return skeleton, []


def _parse_controller_skin(root, controller_element, instance_element, controller_world,
                           geometry_id, geometry_vertex_count, *, unit_scale=1.0,
                           up_axis="Z_UP", cancel_event=None):
    controller_id = controller_element.get("id", "")
    skin = next(iter(_children(controller_element, "skin")), None)
    if skin is None:
        return None, None, None, ["controller does not contain skin data"]
    sources = {}
    for source in _children(skin, "source"):
        source_id = source.get("id")
        if not source_id or source_id in sources:
            raise ColladaImportError("COLLADA skin controller has a missing or duplicate source ID")
        sources[source_id] = source

    def source_records(source_ref, *, strings=False):
        source_id = source_ref[1:] if source_ref and source_ref.startswith("#") else None
        source = sources.get(source_id)
        if source is None:
            raise ColladaImportError("COLLADA skin controller references a missing or nonlocal source")
        return _array_accessor(source, strings=strings, cancel_event=cancel_event)[0]

    joint_elements = _children(skin, "joints")
    if len(joint_elements) != 1:
        raise ColladaImportError("COLLADA skin controller must contain exactly one joints element")
    joints = joint_elements[0]
    joint_inputs = _children(joints, "input") if joints is not None else []
    joint_sources = {}
    for entry in joint_inputs:
        semantic = entry.get("semantic")
        if semantic not in {"JOINT", "INV_BIND_MATRIX"} or semantic in joint_sources:
            raise ColladaImportError("COLLADA <joints> has unsupported or duplicate input semantics")
        joint_sources[semantic] = entry.get("source")
    if set(joint_sources) != {"JOINT", "INV_BIND_MATRIX"}:
        raise ColladaImportError("COLLADA skin controller is missing joint names or inverse-bind matrices")
    joint_rows = source_records(joint_sources["JOINT"], strings=True)
    matrix_rows = source_records(joint_sources["INV_BIND_MATRIX"])
    joint_names = [row[0] for row in joint_rows if len(row) == 1]
    if len(joint_names) != len(joint_rows) or any(not name for name in joint_names):
        raise ColladaImportError("COLLADA joint-name accessor must have stride one and nonempty names")
    inverse_bind_matrices = [_collada_matrix(row) for row in matrix_rows if len(row) == 16]
    if len(inverse_bind_matrices) != len(matrix_rows) or len(inverse_bind_matrices) != len(joint_names):
        raise ColladaImportError("COLLADA inverse-bind accessor must contain one 4x4 matrix per joint")

    vertex_weight_elements = _children(skin, "vertex_weights")
    if len(vertex_weight_elements) != 1:
        raise ColladaImportError("COLLADA skin controller has no vertex_weights records")
    vertex_weights = vertex_weight_elements[0]
    declared_vertices = _int_value(vertex_weights.get("count"), "vertex_weights count")
    if declared_vertices != geometry_vertex_count:
        raise ColladaImportError("COLLADA vertex_weights count does not match the controller's source geometry vertex order")
    weight_inputs = _children(vertex_weights, "input")
    semantics = {}
    offsets = []
    for entry in weight_inputs:
        semantic = entry.get("semantic")
        if semantic not in {"JOINT", "WEIGHT"} or semantic in semantics:
            raise ColladaImportError("COLLADA vertex_weights has unsupported or duplicate input semantics")
        offset = _int_value(entry.get("offset"), "vertex_weights input offset")
        if offset < 0 or offset > 32:
            raise ColladaImportError("COLLADA vertex_weights input offset exceeds the supported range")
        offsets.append(offset)
        semantics[semantic] = (entry.get("source"), offset)
    if set(semantics) != {"JOINT", "WEIGHT"}:
        raise ColladaImportError("COLLADA vertex_weights is missing JOINT or WEIGHT input")
    if semantics["JOINT"][0] != joint_sources["JOINT"]:
        raise ColladaImportError("COLLADA vertex_weights joint source does not match the controller joint palette")
    weight_rows = source_records(semantics["WEIGHT"][0])
    if any(len(row) != 1 for row in weight_rows):
        raise ColladaImportError("COLLADA skin weight accessor must have stride one")
    weight_values = [float(row[0]) for row in weight_rows]
    if any(not math.isfinite(value) or value < 0.0 or value > 1.0 for value in weight_values):
        raise ColladaImportError("COLLADA skin weight source contains an invalid value")
    vcount_elements = _children(vertex_weights, "vcount")
    v_elements = _children(vertex_weights, "v")
    if len(vcount_elements) != 1 or len(v_elements) != 1:
        raise ColladaImportError("COLLADA vertex_weights is missing vcount or v indices")
    vcount_element, v_element = vcount_elements[0], v_elements[0]
    vcounts = _text_indices(vcount_element.text, cancel_event=cancel_event)
    if len(vcounts) != declared_vertices or any(value < 0 or value > 1024 for value in vcounts):
        raise ColladaImportError("COLLADA vertex_weights row counts are malformed or exceed the influence limit")
    total_influences = sum(vcounts)
    tuple_width = max(offsets, default=-1) + 1
    if total_influences > MAX_DAE_INDICES // max(1, tuple_width):
        raise ColladaImportError("COLLADA vertex_weights exceeds the total index safety limit")
    indices = _text_indices(v_element.text, cancel_event=cancel_event)
    if len(indices) != total_influences * tuple_width:
        raise ColladaImportError("COLLADA vertex_weights index array length does not match its row counts")
    joint_offset, weight_offset = semantics["JOINT"][1], semantics["WEIGHT"][1]
    vertex_pairs = []
    cursor = 0
    for row_count in vcounts:
        row = []
        for _ in range(row_count):
            joint_index = indices[cursor + joint_offset]
            weight_index = indices[cursor + weight_offset]
            cursor += tuple_width
            if not 0 <= joint_index < len(joint_names) or not 0 <= weight_index < len(weight_values):
                raise ColladaImportError("COLLADA vertex_weights references an out-of-range joint or weight")
            row.append([joint_index, weight_index])
        vertex_pairs.append(row)

    bind_shape_element = next(iter(_children(skin, "bind_shape_matrix")), None)
    bind_shape_matrix = None
    if bind_shape_element is not None:
        bind_values = _text_numbers(bind_shape_element, 16, cancel_event=cancel_event)
        bind_shape_matrix = _collada_matrix(bind_values)
    refs = []
    for item in _children(instance_element, "skeleton"):
        reference = (item.text or "").strip()
        if not reference.startswith("#") or len(reference) < 2 or reference[1:].startswith("#"):
            raise ColladaImportError("COLLADA controller skeleton references must be local fragments")
        refs.append(reference[1:])
    blockers = []
    if len(joint_names) > 256:
        blockers.append("the native skeleton review limit is 256 joints")
    if max(vcounts, default=0) > 256:
        blockers.append("one or more vertices exceed the native 256-influence review limit")
    if bind_shape_matrix is None:
        # COLLADA defines an omitted bind-shape matrix as identity, but this
        # importer leaves it explicit as missing and does not use that default
        # to create an operational binding.
        blockers.append("the source omits bind_shape_matrix; a default was not promoted into bind provenance")
    elif any(abs(value - expected) > 1e-8 for value, expected in zip(
            bind_shape_matrix, [1.0, 0.0, 0.0, 0.0,
                                0.0, 1.0, 0.0, 0.0,
                                0.0, 0.0, 1.0, 0.0,
                                0.0, 0.0, 0.0, 1.0])):
        blockers.append("nonidentity bind_shape_matrix conversion is not yet enabled for creator approval")
    skeleton, hierarchy_blockers = _controller_joint_hierarchy(
        root, joint_names, inverse_bind_matrices, refs, controller_world,
        unit_scale=unit_scale, up_axis=up_axis,
    )
    blockers.extend(hierarchy_blockers)
    data = ColladaSkinControllerData(
        controller_id, geometry_id, joint_names, inverse_bind_matrices, weight_values,
        vertex_pairs, bind_shape_matrix, refs, review_status="blocked" if blockers else "ready_for_creator_review",
        review_blockers=list(dict.fromkeys(blockers)),
    )
    try:
        data.validate(geometry_vertex_count)
    except RiggingError as exc:
        raise ColladaImportError(f"Invalid COLLADA controller data: {exc}") from exc
    if blockers:
        skeleton = None
    unresolved = None
    if skeleton is not None:
        indexed_weights = []
        raw_records = []
        for row in vertex_pairs:
            aggregate = {}
            records = []
            for joint_index, weight_index in row:
                value = weight_values[weight_index]
                aggregate[joint_index] = aggregate.get(joint_index, 0.0) + value
                records.append([joint_index, value])
            indexed_weights.append(aggregate)
            raw_records.append(records)
        unresolved = UnresolvedSkinData(
            [list(joint_names)], indexed_weights,
            "COLLADA instance_controller directly associates this ordered skin controller, joint palette, and vertex weights with its source geometry. Review and approve the bind before use.",
            source_armature_name=skeleton.name,
            source_mesh_data_name=geometry_id,
            source_linkage="controller_instance",
            raw_weight_records=raw_records,
            group_map_record_ids=[controller_id],
        )
        try:
            unresolved.validate(geometry_vertex_count)
        except RiggingError as exc:
            data.review_status = "blocked"
            data.review_blockers.append(f"controller weights cannot enter the safe review workflow: {exc}")
            skeleton = None
            unresolved = None
    return data, skeleton, unresolved, data.review_blockers


def _material_specs(root):
    """Read COLLADA profile_COMMON diffuse colors and image references."""
    image_uris = {}
    for library in _children(root, "library_images"):
        for image in _children(library, "image"):
            image_id = image.get("id")
            init = next(iter(_children(image, "init_from")), None)
            if image_id and init is not None and init.text:
                image_uris[image_id] = init.text.strip()

    effects = {}
    for library in _children(root, "library_effects"):
        for effect in _children(library, "effect"):
            effect_id = effect.get("id")
            if not effect_id:
                continue
            profile = next(iter(_children(effect, "profile_COMMON")), None)
            diffuse = next(iter(_descendants(profile, "diffuse")), None) if profile is not None else None
            color = (0.8, 0.8, 0.8, 1.0)
            image_uri = None
            if diffuse is not None:
                color_element = next(iter(_children(diffuse, "color")), None)
                if color_element is not None and color_element.text:
                    values = _text_numbers(color_element)
                    if len(values) in {3, 4}:
                        rgba = (*values[:3], values[3] if len(values) == 4 else 1.0)
                        color = tuple(min(1.0, max(0.0, value)) for value in rgba)
                texture = next(iter(_children(diffuse, "texture")), None)
                if texture is not None:
                    params = {
                        item.get("sid"): item
                        for item in _descendants(profile, "newparam")
                        if item.get("sid")
                    }
                    reference = texture.get("texture", "")
                    for _ in range(4):
                        if reference in image_uris:
                            image_uri = image_uris[reference]
                            break
                        param = params.get(reference)
                        if param is None:
                            break
                        next_ref = next(iter(_descendants(param, "source")), None)
                        if next_ref is None:
                            next_ref = next(iter(_descendants(param, "init_from")), None)
                        if next_ref is None or not next_ref.text:
                            break
                        reference = next_ref.text.strip()
            effects[effect_id] = (color, image_uri)

    specs = {}
    for library in _children(root, "library_materials"):
        for material in _children(library, "material"):
            material_id = material.get("id")
            instance = next(iter(_children(material, "instance_effect")), None)
            effect_id = instance.get("url", "").lstrip("#") if instance is not None else ""
            if material_id and effect_id in effects:
                color, image_uri = effects[effect_id]
                specs[material_id] = (
                    _nexus_display_name(material) or material.get("name") or material_id,
                    color,
                    image_uri,
                )
    return specs


def _local_texture_path(
    source_folder: Path,
    uri: str,
    asset_root: Path,
    *,
    package_subdir_only: bool = False,
) -> Path:
    uri = uri.strip()
    # urlsplit treats a native Windows drive letter as a URI scheme (for
    # example, ``C:\\textures\\wall.png``). Preserve that path form on
    # Windows; containment checks below still prevent reading outside the
    # selected package root.
    windows_drive_path = re.match(r"^[A-Za-z]:[\\/]", uri) is not None
    parsed = urlsplit(uri) if not windows_drive_path else None
    if parsed is not None and parsed.scheme and parsed.scheme.casefold() != "file":
        raise ColladaImportError("remote COLLADA texture references are not loaded")
    if parsed is not None and parsed.netloc:
        raise ColladaImportError("UNC COLLADA texture references are not loaded")
    raw = uri if parsed is None else unquote(parsed.path if parsed.scheme else uri)
    if not raw:
        raise ColladaImportError("COLLADA texture path is empty")
    if os.name == "nt" and re.match(r"^/[A-Za-z]:[\\/]", raw):
        raw = raw[1:]
    candidate = Path(raw)
    target = (candidate if candidate.is_absolute() else source_folder / candidate).resolve(strict=True)
    if not target.is_file() or not target.is_relative_to(asset_root):
        raise ColladaImportError("COLLADA texture must resolve to a local file inside the selected import package")
    if package_subdir_only:
        relative = target.relative_to(asset_root)
        in_source_folder = target.is_relative_to(source_folder)
        in_asset_folder = (
            len(relative.parts) >= 2
            and relative.parts[0].casefold() in PACKAGE_TEXTURE_DIRECTORIES
        )
        if not (in_source_folder or in_asset_folder):
            raise ColladaImportError(
                "package-relative textures may only be read from a conventional texture/image/assets subfolder"
            )
    return target


def _texture_media_type(path: Path, payload: bytes) -> str:
    if payload.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if payload.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if payload.startswith(b"BM"):
        return "image/bmp"
    if payload.startswith(b"\xff\x4f"):
        return "image/j2c"
    if payload[4:12] == b"jP  \r\n\x87\n":
        return "image/jp2"
    media_type = mimetypes.guess_type(path.name)[0]
    if media_type in {"image/png", "image/jpeg", "image/bmp", "image/tga", "image/x-tga", "image/jp2", "image/j2k", "image/j2c"}:
        return media_type
    raise ColladaImportError("COLLADA diffuse image format is unsupported")


def _reject_dtd_entities(source: Path, *, cancel_event=None, progress: ProgressCallback | None = None) -> None:
    """Reject DTD/entity declarations without loading a large XML document."""
    pattern = re.compile(rb"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)
    overlap = b""
    with source.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            check_cancelled(cancel_event)
            report_progress(progress, stream.tell(), source.stat().st_size, "Checking COLLADA security")
            data = overlap + chunk
            if pattern.search(data):
                raise ColladaImportError("COLLADA DTD and entity declarations are not accepted")
            overlap = data[-64:]


def _stream_collada_root(source: Path, *, cancel_event=None, progress: ProgressCallback | None = None):
    """Build a small document tree while converting and releasing each mesh element."""
    root = None
    stack = []
    elements = 0
    geometries = {}
    geometry_face_symbols = {}
    meshes = {}
    geometry_errors = {}
    iterator = ET.iterparse(source, events=("start", "end"))
    try:
        for event, element in iterator:
            if elements % 1024 == 0:
                check_cancelled(cancel_event)
                report_progress(progress, 0, 0, "Reading COLLADA document")
            if event == "start":
                elements += 1
                if elements > MAX_XML_ELEMENTS:
                    raise ColladaImportError("COLLADA XML exceeds the 500,000-element limit")
                if len(stack) + 1 > MAX_XML_DEPTH:
                    raise ColladaImportError("COLLADA XML nesting exceeds the 256-level safety limit")
                if root is None:
                    root = element
                stack.append(element)
                continue

            if _tag(element) == "geometry" and len(stack) >= 2:
                geometry_id = element.get("id")
                if not geometry_id or geometry_id in geometries:
                    raise ColladaImportError("COLLADA contains a missing or duplicate geometry ID")
                if len(geometries) >= MAX_DAE_GEOMETRIES:
                    raise ColladaImportError("COLLADA file contains too many geometry definitions")
                mesh_element = next(iter(_children(element, "mesh")), None)
                stub = ET.Element(element.tag, {key: value for key, value in element.attrib.items()
                                                if key in {"id", "name"}})
                geometries[geometry_id] = stub
                try:
                    meshes[geometry_id], geometry_face_symbols[geometry_id] = _make_mesh(
                        element, cancel_event=cancel_event, progress=progress,
                    )
                except ColladaImportError as exc:
                    # Ignore unsupported, unreferenced geometry; report it if
                    # the scene actually instantiates it below.
                    geometry_errors[geometry_id] = exc
                parent = stack[-2]
                parent.remove(element)
                parent.append(stub)
            stack.pop()
        if root is None:
            raise ColladaImportError("COLLADA document is empty")
        return root, geometries, meshes, geometry_errors, geometry_face_symbols
    finally:
        close = getattr(iterator, "close", None)
        if close is not None:
            close()


def import_collada(
    path: str | os.PathLike[str],
    scene: Scene,
    *,
    max_asset_bytes: int = 512 * 1024 * 1024,
    asset_root: str | os.PathLike[str] | None = None,
    cancel_event=None,
    progress: ProgressCallback | None = None,
) -> ColladaImportResult:
    """Import bounded COLLADA geometry, primary UVs, diffuse materials and local images."""
    if type(max_asset_bytes) is not int or max_asset_bytes < 0:
        raise ColladaImportError("COLLADA texture asset budget must be a non-negative integer")
    source = Path(path).expanduser()
    try:
        if source.suffix.casefold() != ".dae":
            raise ColladaImportError("COLLADA import requires a .dae file")
        if source.stat().st_size > MAX_DAE_BYTES:
            raise ColladaImportError("COLLADA file exceeds the 2 GiB import limit")
        _reject_dtd_entities(source, cancel_event=cancel_event, progress=progress)
        try:
            root, geometries, meshes, geometry_errors, geometry_face_symbols = _stream_collada_root(
                source, cancel_event=cancel_event, progress=progress,
            )
        except MemoryError as exc:
            raise ColladaImportError("Insufficient memory while parsing COLLADA; the scene was not changed") from exc
    except ColladaImportError:
        raise
    except (OSError, ET.ParseError, UnicodeError) as exc:
        raise ColladaImportError(f"Could not read COLLADA file: {exc}") from exc

    if _tag(root) != "COLLADA" or root.get("version", "1.4.1") not in {"1.4.0", "1.4.1"}:
        raise ColladaImportError("Only COLLADA 1.4.0 and 1.4.1 are supported")

    unit_scale = 1.0
    up_axis = "Y_UP"
    asset = next(iter(_children(root, "asset")), None)
    if asset is not None:
        unit = next(iter(_children(asset, "unit")), None)
        if unit is not None:
            try:
                unit_scale = float(unit.get("meter", "1"))
            except ValueError as exc:
                raise ColladaImportError("COLLADA unit scale is invalid") from exc
        axis = next(iter(_children(asset, "up_axis")), None)
        if axis is not None and axis.text:
            up_axis = axis.text.strip()
    if not math.isfinite(unit_scale) or unit_scale <= 0 or up_axis not in {"X_UP", "Y_UP", "Z_UP"}:
        raise ColladaImportError("COLLADA unit or up-axis setting is unsupported")

    if not geometries:
        raise ColladaImportError("COLLADA file contains no geometry library")
    instances = _geometry_instances(root, geometries)
    if not instances:
        raise ColladaImportError("COLLADA scene contains no supported mesh instances")

    prepared = []
    total_vertices = 0
    total_faces = 0
    instance_counts: dict[str, int] = {}
    for geometry, _, _, _, _, _, _ in instances:
        geometry_id = geometry.get("id", "")
        instance_counts[geometry_id] = instance_counts.get(geometry_id, 0) + 1
    material_specs = _material_specs(root)
    texture_assets: dict[str, bytes] = {}
    texture_media_types: dict[str, str] = {}
    texture_paths: dict[str, str | None] = {}
    texture_bytes_used = 0
    warnings = []
    source_path = source.resolve()
    root_directory = source_path.parent
    package_subdir_only = False
    if asset_root is not None:
        try:
            allowed_asset_root = Path(asset_root).expanduser().resolve(strict=True)
        except (OSError, RuntimeError, ValueError) as exc:
            raise ColladaImportError(f"Selected COLLADA asset root is unavailable: {exc}") from exc
        if not allowed_asset_root.is_dir() or not source_path.is_relative_to(allowed_asset_root):
            raise ColladaImportError("Selected COLLADA asset root must contain the source DAE")
    elif root_directory.name.casefold() in {"model", "models"}:
        package_root = root_directory.parent.resolve()
        try:
            package_dirs = {item.name.casefold() for item in package_root.iterdir() if item.is_dir()}
        except OSError:
            package_dirs = set()
        if package_dirs & PACKAGE_TEXTURE_DIRECTORIES:
            allowed_asset_root = package_root
            package_subdir_only = True
        else:
            allowed_asset_root = root_directory
    else:
        allowed_asset_root = root_directory

    def texture_asset(uri: str | None, material_name: str) -> str | None:
        nonlocal texture_bytes_used
        if not uri:
            return None
        if uri in texture_paths:
            return texture_paths[uri]
        try:
            check_cancelled(cancel_event)
            texture_path = _local_texture_path(
                root_directory, uri, allowed_asset_root,
                package_subdir_only=package_subdir_only,
            )
            size = texture_path.stat().st_size
            if size < 1 or size > MAX_DAE_TEXTURE_BYTES:
                raise ColladaImportError(f"diffuse image exceeds the {MAX_DAE_TEXTURE_BYTES // (1024 * 1024)} MiB per-image limit")
            with texture_path.open("rb") as stream:
                chunks = []
                read_bytes = 0
                while chunk := stream.read(1024 * 1024):
                    check_cancelled(cancel_event)
                    read_bytes += len(chunk)
                    if read_bytes > MAX_DAE_TEXTURE_BYTES:
                        raise ColladaImportError("diffuse image exceeds the per-image limit")
                    chunks.append(chunk)
                    report_progress(progress, read_bytes, size, "Reading COLLADA texture")
                payload = b"".join(chunks)
            if len(payload) != size or len(payload) > MAX_DAE_TEXTURE_BYTES:
                raise ColladaImportError("diffuse image changed while it was being read")
            media_type = _texture_media_type(texture_path, payload)
            asset_id = f"sha256:{hashlib.sha256(payload).hexdigest()}"
            if asset_id not in texture_assets:
                if texture_bytes_used + len(payload) > max_asset_bytes:
                    raise ColladaImportError("diffuse images exceed the current project asset budget")
                texture_bytes_used += len(payload)
            texture_assets[asset_id] = payload
            texture_media_types[asset_id] = media_type
            texture_paths[uri] = asset_id
            return asset_id
        except TaskCancelled:
            raise
        except (MemoryError, OSError, ValueError, RuntimeError) as exc:
            warnings.append(f"Material {material_name}: diffuse texture skipped ({exc})")
            texture_paths[uri] = None
            return None

    imported_materials: dict[str, Material] = {}
    warned_multi_materials = set()
    controller_warnings = []
    prepared_skeletons = []
    for instance_index, (geometry, name, matrix, bindings, controller_data, controller_instance_element,
                         controller_element) in enumerate(instances):
        check_cancelled(cancel_event)
        report_progress(progress, instance_index, max(1, len(instances)), "Preparing COLLADA objects")
        if not name or len(name.encode("utf-8")) > 512 or any(ord(char) < 32 for char in name):
            raise ColladaImportError("COLLADA object name is invalid or exceeds 512 bytes")
        geometry_id = geometry.get("id", "")
        if geometry_id in geometry_errors:
            raise geometry_errors[geometry_id]
        mesh = meshes.get(geometry_id)
        if mesh is None:
            raise ColladaImportError("COLLADA scene references a geometry without supported mesh data")
        parsed_controller = None
        controller_skeleton = None
        unresolved_skin = None
        controller_blockers = []
        if controller_data is not None and controller_data.get("kind") == "skin":
            parsed_controller, controller_skeleton, unresolved_skin, controller_blockers = _parse_controller_skin(
                root, controller_element, controller_instance_element, matrix, geometry_id,
                len(mesh.vertices), unit_scale=unit_scale, up_axis=up_axis, cancel_event=cancel_event,
            )
            if controller_skeleton is not None:
                prepared_skeletons.append(controller_skeleton)
        total_vertices += len(mesh.vertices)
        total_faces += len(mesh.faces)
        if total_vertices > MAX_DAE_VERTICES or total_faces > MAX_DAE_POLYGONS:
            raise ColladaImportError("COLLADA scene exceeds standalone vertex or polygon limits")
        # Most exports contain one instance per geometry. Transform that mesh
        # in place to avoid holding a second full high-poly vertex array.
        if instance_counts[geometry_id] == 1:
            transformed = mesh
            for index, point in enumerate(transformed.vertices):
                if index % 8192 == 0:
                    check_cancelled(cancel_event)
                    report_progress(progress, index, max(1, len(transformed.vertices)), "Transforming COLLADA vertices")
                transformed.vertices[index] = _point(matrix, point, unit_scale, up_axis)
            meshes.pop(geometry_id, None)
        else:
            transformed = MeshData(
                [_point(matrix, point, unit_scale, up_axis) for point in mesh.vertices],
                mesh.faces,
                mesh.uv_maps,
                mesh.active_uv_map,
                list(mesh.face_material_ids),
                list(mesh.face_smoothing),
            )
        transformed.validate()
        symbols = geometry_face_symbols.get(geometry_id, ())
        material_keys = []
        for symbol in symbols:
            target = bindings.get(symbol, symbol if symbol in material_specs else None)
            material_keys.append(target if target in material_specs else None)
        for material_key in set(material_keys) - {None}:
            if material_key not in imported_materials:
                material_name, diffuse_color, image_uri = material_specs[material_key]
                asset_id = texture_asset(image_uri, material_name)
                maps = {"diffuse": asset_id} if asset_id else {}
                imported_materials[material_key] = Material(name=material_name[:512], diffuse_color=diffuse_color, texture_maps=maps)
        distinct_keys = set(material_keys)
        material_key = next((key for key in material_keys if key is not None), None)
        if len(material_keys) != len(transformed.faces):
            # Compatibility with geometry lacking material attributes.
            material_keys = [None] * len(transformed.faces)
            distinct_keys = {None}
        if len(distinct_keys) > 1:
            # A mixed mesh has no single default; preserve each polygon's
            # binding (including unbound faces) explicitly.
            transformed.face_material_ids = list(material_keys)
            material_key = None
        elif material_key is not None:
            # Uniform meshes keep the familiar object-level assignment.
            transformed.face_material_ids = []
        source_metadata = None
        if controller_data is not None:
            controller_data = dict(controller_data)
            controller_data["status"] = ("parsed_unbound" if parsed_controller is not None
                                          else "preserved_uninterpreted")
            if controller_blockers:
                controller_data["review_blockers"] = controller_blockers
            source_metadata = {
                "format": "collada",
                "controller": controller_data,
                "controller_data_note": (
                    "The unchanged controller source is embedded. Parsed controller arrays are retained separately "
                    "from an approved rig binding; review and approve a valid source relationship before use."
                ),
            }
            if parsed_controller is not None:
                parsed_controller.source_document_asset_id = None
            if controller_data["kind"] == "skin":
                if parsed_controller is None:
                    controller_warnings.append(
                        f"{name}: source skin controller {controller_data['id']} remains preserved but its "
                        f"weights are not available for safe review: {'; '.join(controller_blockers)}."
                    )
                else:
                    controller_warnings.append(
                        f"{name}: parsed {len(parsed_controller.joint_names)} controller joints and "
                        f"{len(parsed_controller.vertex_weight_indices):,} indexed weight rows from "
                        f"{controller_data['id']}; the controller is associated only with its source DAE "
                        f"geometry and remains unbound pending explicit approval"
                        + (f" ({'; '.join(controller_blockers)})" if controller_blockers else ".")
                    )
            else:
                controller_warnings.append(
                    f"{name}: imported editable source geometry from morph controller "
                    f"{controller_data['id']}; morph targets remain preserved but uninterpreted in the embedded DAE."
                )
        prepared.append((name, transformed, material_key, source_metadata, parsed_controller, unresolved_skin))

    # The parser and every imported mesh have already been validated. Adding
    # through Scene's normal path preserves selection behavior without cloning
    # every existing project mesh (which multiplied high-poly memory use).
    previous_state = (
        scene.active_object_id, list(scene.selected_object_ids), scene.selection_mode,
        scene.component_object_id, list(scene.selected_vertex_indices),
        list(scene.selected_edges), list(scene.selected_face_indices),
    )
    previous_ids = set(scene.objects)
    previous_material_ids = set(scene.materials)
    previous_skeleton_ids = set(scene.skeletons)
    created = []
    try:
        check_cancelled(cancel_event)
        material_ids = {}
        for key, material in imported_materials.items():
            check_cancelled(cancel_event)
            material_ids[key] = scene.add_material(material).id
        for skeleton in prepared_skeletons:
            check_cancelled(cancel_event)
            if skeleton.id in scene.skeletons:
                raise SceneError("Imported COLLADA skeleton identifier conflicts with the project")
            scene.skeletons[skeleton.id] = skeleton
        for name, mesh, material_key, source_metadata, parsed_controller, unresolved_skin in prepared:
            check_cancelled(cancel_event)
            if mesh.face_material_ids:
                mesh.face_material_ids = [
                    material_ids.get(key) if key is not None else None
                    for key in mesh.face_material_ids
                ]
            obj = scene.add_mesh(name, mesh)
            obj.material_id = material_ids.get(material_key)
            obj.source_metadata = source_metadata
            obj.collada_skin_controller = parsed_controller
            obj.unresolved_skin = unresolved_skin
            created.append(obj.id)
    except (MemoryError, SceneError, RuntimeError) as exc:
        for object_id in set(scene.objects) - previous_ids:
            scene.objects.pop(object_id, None)
        for material_id in set(scene.materials) - previous_material_ids:
            scene.materials.pop(material_id, None)
        for skeleton_id in set(scene.skeletons) - previous_skeleton_ids:
            scene.skeletons.pop(skeleton_id, None)
        (scene.active_object_id, scene.selected_object_ids, scene.selection_mode,
         scene.component_object_id, scene.selected_vertex_indices, scene.selected_edges,
         scene.selected_face_indices) = previous_state
        if isinstance(exc, MemoryError):
            raise ColladaImportError("Insufficient memory to add this COLLADA geometry; the scene was restored") from exc
        if isinstance(exc, TaskCancelled):
            raise
        raise ColladaImportError(f"Could not add COLLADA geometry; the scene was restored: {exc}") from exc
    warnings.extend((
        "Node transforms and unit/up-axis conversion are baked into imported vertices; scene hierarchy is flattened.",
        "Skinning, animation, cameras, lights, and strips/fans are not imported.",
    ))
    warnings.extend(controller_warnings)
    return ColladaImportResult(tuple(created), tuple(warnings), texture_assets, texture_media_types)
