# SPDX-License-Identifier: GPL-2.0-or-later
"""Bounded ASCII and binary STL import/export independent of Blender."""

from __future__ import annotations

import math
import os
from pathlib import Path
import struct
import tempfile

from .scene import MeshData, Scene, SceneError, SceneObject
from .task_control import ProgressCallback, check_cancelled, report_progress


MAX_STL_BYTES = 256 * 1024 * 1024
MAX_STL_TRIANGLES = 250_000
MAX_STL_LINE_BYTES = 1024 * 1024
_BINARY_TRIANGLE = struct.Struct("<12fH")


class StlFormatError(ValueError):
    """An STL file is malformed or exceeds safe resource limits."""


def _point(values: tuple[float, float, float], line_number: int | None = None) -> tuple[float, float, float]:
    if len(values) != 3 or any(not math.isfinite(value) for value in values):
        location = f" at line {line_number}" if line_number is not None else ""
        raise StlFormatError(f"STL vertex{location} must contain three finite coordinates")
    return values


def _triangle_normal(a, b, c):
    ab = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
    ac = (c[0] - a[0], c[1] - a[1], c[2] - a[2])
    normal = (
        ab[1] * ac[2] - ab[2] * ac[1],
        ab[2] * ac[0] - ab[0] * ac[2],
        ab[0] * ac[1] - ab[1] * ac[0],
    )
    length = math.sqrt(sum(component * component for component in normal))
    if not math.isfinite(length) or length <= 1e-15:
        raise StlFormatError("STL contains a degenerate triangle")
    return tuple(component / length for component in normal)


def _build_mesh(triangles, name: str, *, cancel_event=None, progress: ProgressCallback | None = None) -> MeshData:
    if not triangles:
        raise StlFormatError("STL contains no triangles")
    vertices: list[tuple[float, float, float]] = []
    vertex_lookup: dict[tuple[float, float, float], int] = {}
    faces: list[tuple[int, int, int]] = []
    for triangle_index, (points, supplied_normal) in enumerate(triangles):
        if triangle_index % 1024 == 0:
            check_cancelled(cancel_event)
            report_progress(progress, triangle_index, len(triangles), "Building STL mesh")
        a, b, c = points
        geometric_normal = _triangle_normal(a, b, c)
        if supplied_normal is not None and sum(geometric_normal[i] * supplied_normal[i] for i in range(3)) < 0.0:
            b, c = c, b
        face = []
        for point in (a, b, c):
            index = vertex_lookup.get(point)
            if index is None:
                index = len(vertices)
                vertex_lookup[point] = index
                vertices.append(point)
            face.append(index)
        faces.append(tuple(face))
    mesh = MeshData(vertices, faces)
    try:
        mesh.validate()
    except SceneError as exc:
        raise StlFormatError(f"STL geometry could not be represented: {exc}") from exc
    return mesh


def _read_binary(path: Path, size: int, *, cancel_event=None, progress: ProgressCallback | None = None):
    try:
        with path.open("rb") as stream:
            header = stream.read(84)
            if len(header) != 84:
                raise StlFormatError("Binary STL header is truncated")
            triangle_count = struct.unpack_from("<I", header, 80)[0]
            if triangle_count > MAX_STL_TRIANGLES:
                raise StlFormatError("Binary STL contains too many triangles")
            expected_size = 84 + triangle_count * _BINARY_TRIANGLE.size
            if size != expected_size:
                raise StlFormatError("Binary STL length does not match its triangle count")
            triangles = []
            for index in range(triangle_count):
                if index % 1024 == 0:
                    check_cancelled(cancel_event)
                    report_progress(progress, stream.tell(), size, "Reading binary STL")
                data = stream.read(_BINARY_TRIANGLE.size)
                if len(data) != _BINARY_TRIANGLE.size:
                    raise StlFormatError("Binary STL triangle data is truncated")
                values = _BINARY_TRIANGLE.unpack(data)
                normal = _point(tuple(values[:3]))
                points = tuple(_point(tuple(values[start:start + 3])) for start in (3, 6, 9))
                if any(point == points[0] for point in points[1:]) or len(set(points)) != 3:
                    raise StlFormatError("Binary STL contains a degenerate triangle")
                normal_length = math.sqrt(sum(value * value for value in normal))
                triangles.append((points, None if normal_length <= 1e-15 else tuple(value / normal_length for value in normal)))
    except StlFormatError:
        raise
    except OSError as exc:
        raise StlFormatError(f"Could not read binary STL: {exc}") from exc
    return triangles


def _read_ascii(path: Path, *, cancel_event=None, progress: ProgressCallback | None = None, total_bytes: int = 0):
    triangles = []
    current_normal = None
    current_vertices = None
    try:
        with path.open("rb") as stream:
            for line_number in range(1, 2_000_001):
                if line_number % 1024 == 0:
                    check_cancelled(cancel_event)
                    report_progress(progress, stream.tell(), total_bytes, "Reading ASCII STL")
                raw_bytes = stream.readline(MAX_STL_LINE_BYTES + 1)
                if not raw_bytes:
                    break
                if len(raw_bytes) > MAX_STL_LINE_BYTES:
                    raise StlFormatError("ASCII STL contains a line longer than the 1 MiB safety limit")
                try:
                    raw_line = raw_bytes.decode("utf-8-sig" if line_number == 1 else "utf-8")
                except UnicodeError as exc:
                    raise StlFormatError(f"ASCII STL line {line_number}: text is not valid UTF-8") from exc
                fields = raw_line.strip().split()
                if not fields:
                    continue
                keyword = fields[0].lower()
                if keyword == "facet":
                    if len(fields) != 5 or fields[1].lower() != "normal" or current_vertices is not None:
                        raise StlFormatError(f"ASCII STL line {line_number}: malformed facet declaration")
                    try:
                        current_normal = tuple(float(value) for value in fields[2:5])
                    except ValueError as exc:
                        raise StlFormatError(f"ASCII STL line {line_number}: malformed facet normal") from exc
                    if any(not math.isfinite(value) for value in current_normal):
                        raise StlFormatError(f"ASCII STL line {line_number}: non-finite facet normal")
                    current_vertices = []
                elif keyword == "vertex":
                    if len(fields) != 4 or current_vertices is None:
                        raise StlFormatError(f"ASCII STL line {line_number}: vertex is outside a facet")
                    try:
                        vertex = tuple(float(value) for value in fields[1:4])
                    except ValueError as exc:
                        raise StlFormatError(f"ASCII STL line {line_number}: malformed vertex") from exc
                    current_vertices.append(_point(vertex, line_number))
                    if len(current_vertices) > 3:
                        raise StlFormatError(f"ASCII STL line {line_number}: facet has more than three vertices")
                elif keyword == "endfacet":
                    if current_vertices is None or len(current_vertices) != 3:
                        raise StlFormatError(f"ASCII STL line {line_number}: facet must contain exactly three vertices")
                    triangles.append((tuple(current_vertices), current_normal))
                    if len(triangles) > MAX_STL_TRIANGLES:
                        raise StlFormatError("ASCII STL contains too many triangles")
                    current_normal = current_vertices = None
                elif keyword in {"solid", "endsolid", "outer", "endloop"}:
                    continue
                else:
                    raise StlFormatError(f"ASCII STL line {line_number}: unsupported or misplaced record {keyword!r}")
            else:
                if stream.read(1):
                    raise StlFormatError("ASCII STL contains too many records")
    except StlFormatError:
        raise
    except (OSError, UnicodeError) as exc:
        raise StlFormatError(f"Could not read ASCII STL: {exc}") from exc
    if current_vertices is not None or not triangles:
        raise StlFormatError("ASCII STL is incomplete or contains no facets")
    return triangles


def import_stl(path: str | os.PathLike[str], scene: Scene, *, name: str | None = None,
               cancel_event=None, progress: ProgressCallback | None = None) -> str:
    """Import ASCII or binary triangles as one mesh; malformed input leaves the scene unchanged."""
    source = Path(path).expanduser()
    try:
        size = source.stat().st_size
    except OSError as exc:
        raise StlFormatError(f"Could not open STL file: {exc}") from exc
    if size > MAX_STL_BYTES:
        raise StlFormatError("STL file exceeds the 256 MiB import limit")
    try:
        with source.open("rb") as stream:
            prefix = stream.read(84)
        if len(prefix) >= 84:
            count = struct.unpack_from("<I", prefix, 80)[0]
            is_binary = size == 84 + count * _BINARY_TRIANGLE.size
        else:
            is_binary = False
        triangles = (_read_binary(source, size, cancel_event=cancel_event, progress=progress) if is_binary
                     else _read_ascii(source, cancel_event=cancel_event, progress=progress, total_bytes=size))
        mesh = _build_mesh(triangles, name or source.stem, cancel_event=cancel_event, progress=progress)
    except StlFormatError:
        raise
    except (OSError, SceneError, OverflowError, struct.error) as exc:
        raise StlFormatError(f"Could not import STL: {exc}") from exc
    return scene.add_mesh(name or source.stem or "STL Mesh", mesh).id


def _world_point(obj: SceneObject, point):
    x, y, z = (point[index] * obj.scale[index] for index in range(3))
    rx, ry, rz = (math.radians(value) for value in obj.rotation_degrees)
    y, z = y * math.cos(rx) - z * math.sin(rx), y * math.sin(rx) + z * math.cos(rx)
    x, z = x * math.cos(ry) + z * math.sin(ry), -x * math.sin(ry) + z * math.cos(ry)
    x, y = x * math.cos(rz) - y * math.sin(rz), x * math.sin(rz) + y * math.cos(rz)
    return (x + obj.position[0], y + obj.position[1], z + obj.position[2])


def export_stl(path: str | os.PathLike[str], scene: Scene, object_ids: tuple[str, ...] | None = None,
               *, cancel_event=None, progress: ProgressCallback | None = None) -> Path:
    """Write selected, unparented geometry as binary STL with transforms applied."""
    try:
        scene.validate()
    except SceneError as exc:
        raise StlFormatError(f"Cannot export invalid scene: {exc}") from exc
    selected = tuple(scene.objects) if object_ids is None else object_ids
    if not isinstance(selected, tuple) or not selected or any(not isinstance(item, str) for item in selected):
        raise StlFormatError("Select one or more scene object IDs to export")
    if len(set(selected)) != len(selected):
        raise StlFormatError("Selected objects contain duplicate IDs")
    objects: list[SceneObject] = []
    triangle_count = 0
    for object_id in selected:
        if object_id not in scene.objects:
            raise StlFormatError(f"Unknown scene object: {object_id}")
        source_obj = scene.objects[object_id]
        obj = SceneObject.from_dict(source_obj.to_dict())
        if obj.modifiers:
            obj.mesh = obj.mesh.evaluated(obj.modifiers)
        if obj.parent_id is not None:
            raise StlFormatError("STL export of parented objects is not supported yet")
        triangle_count += sum(len(face) - 2 for face in obj.mesh.faces)
        objects.append(obj)
    if triangle_count <= 0 or triangle_count > MAX_STL_TRIANGLES:
        raise StlFormatError("Selected geometry is empty or exceeds the STL triangle limit")

    target = Path(path).expanduser().resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary: str | None = None
    try:
        with tempfile.NamedTemporaryFile("wb", prefix=f".{target.name}.", suffix=".tmp", dir=target.parent, delete=False) as stream:
            temporary = stream.name
            header = b"Nexus Studio binary STL export".ljust(80, b"\0")
            stream.write(header + struct.pack("<I", triangle_count))
            completed = 0
            for obj in objects:
                mirrored = obj.mirrored
                for face_index, face in enumerate(obj.mesh.faces):
                    if face_index % 1024 == 0:
                        check_cancelled(cancel_event)
                        report_progress(progress, completed, triangle_count, "Writing binary STL")
                    points = [_world_point(obj, obj.mesh.vertices[index]) for index in face]
                    for index in range(1, len(points) - 1):
                        a, b, c = points[0], points[index], points[index + 1]
                        if mirrored:  # keep the outside of a mirrored object outside
                            b, c = c, b
                        normal = _triangle_normal(a, b, c)
                        stream.write(_BINARY_TRIANGLE.pack(*normal, *a, *b, *c, 0))
                        completed += 1
            stream.flush()
            os.fsync(stream.fileno())
        check_cancelled(cancel_event)
        report_progress(progress, triangle_count, triangle_count, "Finalizing STL")
        os.replace(temporary, target)
        temporary = None
    except StlFormatError:
        raise
    except (OSError, OverflowError, struct.error) as exc:
        raise StlFormatError(f"Could not write STL file: {exc}") from exc
    finally:
        if temporary is not None:
            try:
                os.unlink(temporary)
            except OSError:
                pass
    return target
