# SPDX-License-Identifier: GPL-2.0-or-later
"""Bounded COLLADA 1.4 mesh import for the Blender-free scene core."""

from __future__ import annotations

from dataclasses import dataclass
import math
import os
from pathlib import Path
import re
import xml.etree.ElementTree as ET

from .scene import MeshData, Scene, SceneError


MAX_DAE_BYTES = 256 * 1024 * 1024
MAX_XML_ELEMENTS = 500_000
MAX_XML_DEPTH = 256
MAX_DAE_FLOATS = 12_000_000
MAX_DAE_POLYGONS = 2_000_000
MAX_DAE_VERTICES = 2_000_000
MAX_DAE_GEOMETRIES = 100_000
MAX_DAE_INSTANCES = 100_000
MAX_DAE_INDICES = 6_000_000
MAX_DAE_INDEX_TEXT_BYTES = 64 * 1024 * 1024


class ColladaImportError(ValueError):
    """A COLLADA file is malformed, unsupported, or exceeds safe import limits."""


@dataclass(frozen=True)
class ColladaImportResult:
    object_ids: tuple[str, ...]
    warnings: tuple[str, ...]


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


def _text_numbers(element, count: int | None = None) -> list[float]:
    try:
        values = [float(value) for value in (element.text or "").split()]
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
            operation = [list(values[row::4]) for row in range(4)]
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


def _source_arrays(mesh_element):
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
        values = _text_numbers(array)
        total_floats += len(values)
        if total_floats > MAX_DAE_FLOATS:
            raise ColladaImportError("COLLADA mesh exceeds the 12,000,000-float safety limit")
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


def _make_mesh(geometry):
    mesh_element = next(iter(_children(geometry, "mesh")), None)
    if mesh_element is None:
        raise ColladaImportError("COLLADA geometry has no <mesh>")
    sources = _source_arrays(mesh_element)
    vertices_map = {}
    for vertices in _children(mesh_element, "vertices"):
        position = next((item.get("source", "").lstrip("#") for item in _children(vertices, "input") if item.get("semantic") == "POSITION"), None)
        if position:
            vertices_id = vertices.get("id", "")
            if not vertices_id or vertices_id in vertices_map:
                raise ColladaImportError("COLLADA contains a missing or duplicate vertices ID")
            vertices_map[vertices_id] = position

    raw_vertices = []
    vertex_source_bases = {}
    faces = []
    uv_faces = []
    any_uv = False
    total_indices = 0
    for primitive in mesh_element:
        kind = _tag(primitive)
        if kind not in {"triangles", "polylist", "polygons"}:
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

        p_elements = _children(primitive, "p")
        if kind == "polygons":
            records = []
            for polygon_element in p_elements:
                flat_polygon = _text_indices(polygon_element.text)
                if len(flat_polygon) % tuple_width:
                    raise ColladaImportError("COLLADA polygon has an incomplete vertex tuple")
                records.append([
                    flat_polygon[index:index + tuple_width]
                    for index in range(0, len(flat_polygon), tuple_width)
                ])
        else:
            if len(p_elements) != 1:
                raise ColladaImportError(f"COLLADA <{kind}> must contain one index list")
            flat = _text_indices(p_elements[0].text)
            if len(flat) % tuple_width:
                raise ColladaImportError("COLLADA primitive index list has an incomplete vertex tuple")
            tuples = [flat[index:index + tuple_width] for index in range(0, len(flat), tuple_width)]
            if kind == "triangles":
                if len(tuples) % 3:
                    raise ColladaImportError("COLLADA triangle list does not contain groups of three")
                records = [tuples[index:index + 3] for index in range(0, len(tuples), 3)]
            else:
                counts = _text_indices(next(iter(_children(primitive, "vcount")), None).text if _children(primitive, "vcount") else "")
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
            raise ColladaImportError("COLLADA mesh exceeds the 6,000,000-index safety limit")
        declared_polygon_count = primitive.get("count")
        if declared_polygon_count is not None and _int_value(declared_polygon_count, "primitive count") != len(records):
            raise ColladaImportError(f"COLLADA <{kind}> count does not match its polygon data")

        for polygon in records:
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
            faces.append(tuple(face))
            uv_faces.append(face_uvs)
    if not faces:
        raise ColladaImportError("COLLADA mesh contains no supported triangles, polylist, or polygons")
    if len(raw_vertices) > MAX_DAE_VERTICES:
        raise ColladaImportError("COLLADA mesh exceeds the 2,000,000-vertex import limit")
    mesh = MeshData(raw_vertices, faces)
    # The loop-local vertices above deliberately preserve per-corner texture seams.
    if any_uv:
        mesh.uv_maps["UVMap"] = uv_faces
        mesh.active_uv_map = "UVMap"
    try:
        mesh.validate()
    except SceneError as exc:
        raise ColladaImportError(f"Imported COLLADA geometry is invalid: {exc}") from exc
    return mesh


def _text_indices(value: str | None) -> list[int]:
    if value is not None and len(value.encode("utf-8")) > MAX_DAE_INDEX_TEXT_BYTES:
        raise ColladaImportError("COLLADA index text exceeds the 64 MiB safety limit")
    try:
        tokens = (value or "").split()
        if len(tokens) > MAX_DAE_INDICES:
            raise ColladaImportError("COLLADA index list exceeds the 6,000,000-index safety limit")
        return [int(item) for item in tokens]
    except ColladaImportError:
        raise
    except ValueError as exc:
        raise ColladaImportError("COLLADA index list contains a non-integer") from exc


def _geometry_instances(root, geometries):
    scene = next(iter(_children(root, "scene")), None)
    instance = next(iter(_children(scene, "instance_visual_scene")), None) if scene is not None else None
    visual_scenes = {item.get("id"): item for library in _children(root, "library_visual_scenes") for item in _children(library, "visual_scene")}
    visual = visual_scenes.get(instance.get("url", "").lstrip("#")) if instance is not None else None
    instances = []

    def visit(node, parent_matrix, depth):
        if depth > MAX_XML_DEPTH:
            raise ColladaImportError("COLLADA node hierarchy exceeds the 256-level safety limit")
        world = _multiply(parent_matrix, _transform_matrix(node))
        node_name = node.get("name") or node.get("id") or "Object"
        for item in _children(node, "instance_geometry"):
            geometry = geometries.get(item.get("url", "").lstrip("#"))
            if geometry is None:
                raise ColladaImportError("COLLADA scene references a missing geometry")
            instances.append((geometry, node_name, world))
            if len(instances) > MAX_DAE_INSTANCES:
                raise ColladaImportError("COLLADA scene exceeds the 100,000-instance limit")
        for child in _children(node, "node"):
            visit(child, world, depth + 1)

    if visual is not None:
        for node in _children(visual, "node"):
            visit(node, _IDENTITY, 1)
    else:
        instances.extend((geometry, geometry.get("name") or geometry.get("id") or "Object", _IDENTITY) for geometry in geometries.values())
    return instances


def import_collada(path: str | os.PathLike[str], scene: Scene) -> ColladaImportResult:
    """Import polygon geometry and primary UVs from bounded COLLADA 1.4 files."""
    source = Path(path).expanduser()
    try:
        if source.suffix.casefold() != ".dae":
            raise ColladaImportError("COLLADA import requires a .dae file")
        if source.stat().st_size > MAX_DAE_BYTES:
            raise ColladaImportError("COLLADA file exceeds the 256 MiB import limit")
        with source.open("rb") as stream:
            payload = stream.read(MAX_DAE_BYTES + 1)
        if len(payload) > MAX_DAE_BYTES:
            raise ColladaImportError("COLLADA file exceeds the 256 MiB import limit")
        if re.search(rb"<!\s*(DOCTYPE|ENTITY)", payload, flags=re.IGNORECASE):
            raise ColladaImportError("COLLADA DTD and entity declarations are not accepted")
        root = ET.fromstring(payload)
    except ColladaImportError:
        raise
    except (OSError, ET.ParseError, UnicodeError) as exc:
        raise ColladaImportError(f"Could not read COLLADA file: {exc}") from exc

    elements = list(root.iter())
    if len(elements) > MAX_XML_ELEMENTS:
        raise ColladaImportError("COLLADA XML exceeds the 2,000,000-element limit")
    # Check nesting iteratively to avoid recursion on hostile XML trees.
    stack = [(root, 1)]
    while stack:
        element, depth = stack.pop()
        if depth > MAX_XML_DEPTH:
            raise ColladaImportError("COLLADA XML nesting exceeds the 256-level safety limit")
        stack.extend((child, depth + 1) for child in element)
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

    geometry_list = [geometry for library in _children(root, "library_geometries") for geometry in _children(library, "geometry")]
    geometries = {}
    for geometry in geometry_list:
        geometry_id = geometry.get("id")
        if not geometry_id or geometry_id in geometries:
            raise ColladaImportError("COLLADA contains a missing or duplicate geometry ID")
        geometries[geometry_id] = geometry
    if not geometries:
        raise ColladaImportError("COLLADA file contains no geometry library")
    if len(geometries) > MAX_DAE_GEOMETRIES:
        raise ColladaImportError("COLLADA file contains too many geometry definitions")
    instances = _geometry_instances(root, geometries)
    if not instances:
        raise ColladaImportError("COLLADA scene contains no supported mesh instances")

    prepared = []
    total_vertices = 0
    total_faces = 0
    for geometry, name, matrix in instances:
        if not name or len(name.encode("utf-8")) > 512 or any(ord(char) < 32 for char in name):
            raise ColladaImportError("COLLADA object name is invalid or exceeds 512 bytes")
        mesh = _make_mesh(geometry)
        total_vertices += len(mesh.vertices)
        total_faces += len(mesh.faces)
        if total_vertices > MAX_DAE_VERTICES or total_faces > MAX_DAE_POLYGONS:
            raise ColladaImportError("COLLADA scene exceeds standalone vertex or polygon limits")
        transformed = MeshData(
            [_point(matrix, point, unit_scale, up_axis) for point in mesh.vertices],
            mesh.faces,
            mesh.uv_maps,
            mesh.active_uv_map,
        )
        transformed.validate()
        prepared.append((name, transformed))

    candidate = Scene.from_dict(scene.to_dict())
    created = tuple(candidate.add_mesh(name, mesh).id for name, mesh in prepared)
    candidate.validate()
    for object_id in created:
        scene.objects[object_id] = candidate.objects[object_id]
    return ColladaImportResult(created, (
        "Node transforms and unit/up-axis conversion are baked into imported vertices; scene hierarchy is flattened.",
        "Materials, textures, skinning, animation, cameras, lights, and strips/fans are not imported.",
    ))
