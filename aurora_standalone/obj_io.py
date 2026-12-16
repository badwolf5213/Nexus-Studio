# SPDX-License-Identifier: GPL-2.0-or-later
"""Bounded Wavefront OBJ mesh import/export independent of Blender."""

from __future__ import annotations

from dataclasses import dataclass
import math
import os
from pathlib import Path
import tempfile
from collections.abc import Iterable

from .scene import MeshData, Scene, SceneError, SceneObject


MAX_OBJ_BYTES = 256 * 1024 * 1024
MAX_OBJ_RECORDS = 2_000_000
MAX_OBJ_ELEMENTS = 1_000_000
MAX_FACE_CORNERS = 4096
MAX_OBJ_LINE_BYTES = 1024 * 1024


class ObjFormatError(ValueError):
    """An OBJ file is malformed, unsupported, or outside safe limits."""


@dataclass(frozen=True)
class ObjImportResult:
    object_ids: tuple[str, ...]
    warnings: tuple[str, ...]


def _finite_float(value: str, label: str, line_number: int) -> float:
    try:
        number = float(value)
    except ValueError as exc:
        raise ObjFormatError(f"OBJ line {line_number}: invalid {label}") from exc
    if not math.isfinite(number):
        raise ObjFormatError(f"OBJ line {line_number}: {label} must be finite")
    return number


def _resolve_index(value: str, count: int, label: str, line_number: int) -> int:
    try:
        index = int(value)
    except ValueError as exc:
        raise ObjFormatError(f"OBJ line {line_number}: invalid {label} index") from exc
    if index == 0:
        raise ObjFormatError(f"OBJ line {line_number}: {label} indices cannot be zero")
    resolved = index - 1 if index > 0 else count + index
    if not 0 <= resolved < count:
        raise ObjFormatError(f"OBJ line {line_number}: {label} index is out of range")
    return resolved


def _read_records(lines: Iterable[str]) -> tuple[list[tuple[float, float, float]], list[tuple[float, float]], list[tuple[str, list[tuple[tuple[int, int | None], ...]]]], list[str]]:
    vertices: list[tuple[float, float, float]] = []
    texcoords: list[tuple[float, float]] = []
    normal_count = 0
    objects: list[tuple[str, list[tuple[tuple[int, int | None], ...]]]] = []
    warnings: list[str] = []
    warning_set: set[str] = set()
    current_name = "Object"
    current_faces: list[tuple[tuple[int, int | None], ...]] = []
    records = 0
    elements = 0

    def warn(message: str) -> None:
        if len(warnings) >= 256:
            return
        if message in warning_set:
            return
        warning_set.add(message)
        warnings.append(message)

    for line_number, raw_line in enumerate(lines, 1):
        line = raw_line.partition("#")[0].strip()
        if not line:
            continue
        fields = line.split()
        kind, values = fields[0], fields[1:]
        records += 1
        if records > MAX_OBJ_RECORDS:
            raise ObjFormatError("OBJ contains too many geometry records")
        try:
            if kind == "v":
                if len(values) < 3:
                    raise ObjFormatError(f"OBJ line {line_number}: vertex requires three coordinates")
                x, y, z = (_finite_float(value, "vertex coordinate", line_number) for value in values[:3])
                if len(values) == 4:
                    weight = _finite_float(values[3], "vertex weight", line_number)
                    if weight == 0.0:
                        raise ObjFormatError(f"OBJ line {line_number}: homogeneous vertex weight cannot be zero")
                    x, y, z = x / weight, y / weight, z / weight
                vertices.append((x, y, z))
                elements += 1
            elif kind == "vt":
                if len(values) < 2:
                    raise ObjFormatError(f"OBJ line {line_number}: texture coordinate requires two values")
                texcoords.append((
                    _finite_float(values[0], "texture coordinate", line_number),
                    _finite_float(values[1], "texture coordinate", line_number),
                ))
                elements += 1
            elif kind == "f":
                if not 3 <= len(values) <= MAX_FACE_CORNERS:
                    raise ObjFormatError(f"OBJ line {line_number}: face must contain 3-{MAX_FACE_CORNERS} corners")
                corners: list[tuple[int, int | None]] = []
                for value in values:
                    parts = value.split("/")
                    if len(parts) > 3 or not parts[0]:
                        raise ObjFormatError(f"OBJ line {line_number}: malformed face corner")
                    vertex_index = _resolve_index(parts[0], len(vertices), "vertex", line_number)
                    texture_index = None
                    if len(parts) >= 2 and parts[1]:
                        texture_index = _resolve_index(parts[1], len(texcoords), "texture", line_number)
                    if len(parts) == 3 and parts[2]:
                        _resolve_index(parts[2], normal_count, "normal", line_number)
                        warn("OBJ normal data is not preserved; surfaces will use recalculated normals")
                    corners.append((vertex_index, texture_index))
                current_faces.append(tuple(corners))
                elements += len(corners)
            elif kind in {"o", "g"}:
                name = " ".join(values).strip() or "Object"
                if current_faces:
                    objects.append((current_name, current_faces))
                    current_faces = []
                    current_name = name
                else:
                    current_name = name
            elif kind in {"mtllib", "usemtl"}:
                warn("OBJ material libraries are not imported yet; geometry and UVs were kept")
            elif kind == "vn":
                # Normals are recalculated by the renderer; smoothing metadata is not modeled yet.
                if len(values) < 3:
                    raise ObjFormatError(f"OBJ line {line_number}: normal requires three coordinates")
                for value in values[:3]:
                    _finite_float(value, "normal coordinate", line_number)
                normal_count += 1
                elements += 1
            elif kind == "s":
                continue
            elif kind in {"l", "p"}:
                warn("OBJ line and point primitives are skipped; only polygon meshes are imported")
            else:
                warn(f"Unsupported OBJ record {kind[:128]!r} was skipped")
        except SceneError as exc:
            raise ObjFormatError(f"OBJ line {line_number}: {exc}") from exc
        if elements > MAX_OBJ_ELEMENTS:
            raise ObjFormatError("OBJ contains too many mesh elements")

    if current_faces:
        objects.append((current_name, current_faces))
    if not vertices or not objects:
        raise ObjFormatError("OBJ file contains no polygon mesh")
    return vertices, texcoords, objects, warnings


def import_obj(path: str | os.PathLike[str], scene: Scene) -> ObjImportResult:
    """Parse OBJ geometry first, then add all valid objects to the scene."""
    source = Path(path).expanduser()
    try:
        if source.stat().st_size > MAX_OBJ_BYTES:
            raise ObjFormatError("OBJ file exceeds the 256 MiB import limit")
        with source.open("rb") as stream:
            bytes_read = 0

            def bounded_lines():
                nonlocal bytes_read
                while raw_line := stream.readline(MAX_OBJ_BYTES + 1):
                    bytes_read += len(raw_line)
                    if bytes_read > MAX_OBJ_BYTES:
                        raise ObjFormatError("OBJ file exceeds the 256 MiB import limit")
                    if len(raw_line) > MAX_OBJ_LINE_BYTES:
                        raise ObjFormatError("OBJ contains a line longer than the 1 MiB safety limit")
                    try:
                        yield raw_line.decode("utf-8-sig" if bytes_read == len(raw_line) else "utf-8")
                    except UnicodeError as exc:
                        raise ObjFormatError(f"OBJ near byte {bytes_read}: text is not valid UTF-8") from exc

            vertices, texcoords, records, warnings = _read_records(bounded_lines())
    except ObjFormatError:
        raise
    except (OSError, UnicodeError) as exc:
        raise ObjFormatError(f"Could not read OBJ file: {exc}") from exc

    prepared: list[tuple[str, MeshData]] = []
    for object_name, source_faces in records:
        local_vertices: list[tuple[float, float, float]] = []
        global_to_local: dict[int, int] = {}
        local_faces: list[tuple[int, ...]] = []
        local_uv_faces: list[list[tuple[float, float]]] = []
        has_any_uv = any(texture_index is not None for face in source_faces for _, texture_index in face)
        for face in source_faces:
            local_face: list[int] = []
            local_uv_face: list[tuple[float, float]] = []
            for vertex_index, texture_index in face:
                if vertex_index not in global_to_local:
                    global_to_local[vertex_index] = len(local_vertices)
                    local_vertices.append(vertices[vertex_index])
                local_face.append(global_to_local[vertex_index])
                local_uv_face.append((0.0, 0.0) if texture_index is None else texcoords[texture_index])
            local_faces.append(tuple(local_face))
            local_uv_faces.append(local_uv_face)
        mesh = MeshData(local_vertices, local_faces)
        if has_any_uv:
            mesh.uv_maps["UVMap"] = local_uv_faces
            mesh.active_uv_map = "UVMap"
        try:
            mesh.validate()
        except SceneError as exc:
            raise ObjFormatError(f"OBJ object {object_name!r} is invalid: {exc}") from exc
        prepared.append((object_name, mesh))

    existing_names = {obj.name for obj in scene.objects.values()}
    for object_name, mesh in prepared:
        if not object_name.strip() or len(object_name) > 512 or any(ord(char) < 32 for char in object_name):
            raise ObjFormatError("OBJ object name must contain 1-512 characters")
        if object_name in existing_names:
            warnings.append(f"Object {object_name!r} duplicates a scene name; it will be imported as-is")
        try:
            mesh.validate()
        except SceneError as exc:
            raise ObjFormatError(f"OBJ object {object_name!r} is invalid: {exc}") from exc
    created = tuple(scene.add_mesh(name, mesh).id for name, mesh in prepared)
    return ObjImportResult(created, tuple(dict.fromkeys(warnings)))


def _world_point(obj: SceneObject, point: tuple[float, float, float]) -> tuple[float, float, float]:
    x, y, z = (point[index] * obj.scale[index] for index in range(3))
    rx, ry, rz = (math.radians(value) for value in obj.rotation_degrees)
    y, z = y * math.cos(rx) - z * math.sin(rx), y * math.sin(rx) + z * math.cos(rx)
    x, z = x * math.cos(ry) + z * math.sin(ry), -x * math.sin(ry) + z * math.cos(ry)
    x, y = x * math.cos(rz) - y * math.sin(rz), x * math.sin(rz) + y * math.cos(rz)
    return (x + obj.position[0], y + obj.position[1], z + obj.position[2])


def export_obj(path: str | os.PathLike[str], scene: Scene, object_ids: tuple[str, ...] | None = None) -> Path:
    """Write selected scene meshes atomically; no MTL or hierarchy is implied."""
    try:
        scene.validate()
    except SceneError as exc:
        raise ObjFormatError(f"Cannot export invalid scene: {exc}") from exc
    selected = tuple(scene.objects) if object_ids is None else object_ids
    if not isinstance(selected, tuple) or not selected or any(not isinstance(item, str) for item in selected):
        raise ObjFormatError("Select one or more scene object IDs to export")
    if len(set(selected)) != len(selected):
        raise ObjFormatError("Select at least one unique scene object to export")
    objects: list[SceneObject] = []
    for object_id in selected:
        if object_id not in scene.objects:
            raise ObjFormatError(f"Unknown scene object: {object_id}")
        obj = scene.objects[object_id]
        if obj.parent_id is not None:
            raise ObjFormatError("OBJ export of parented objects is not supported yet; unparent or export the hierarchy later")
        if any(ord(char) < 32 for char in obj.name):
            raise ObjFormatError(f"Object {object_id} has control characters in its name and cannot be written to OBJ")
        objects.append(obj)

    target = Path(path).expanduser().resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary: str | None = None
    vertex_offset = texture_offset = 0
    try:
        total_records = sum(
            len(obj.mesh.vertices) + len(obj.mesh.faces) + sum(len(face) for face in obj.mesh.faces)
            for obj in objects
        )
        estimated_bytes = sum(
            96 * len(obj.mesh.vertices)
            + 96 * sum(len(face) for face in obj.mesh.faces)
            + 128 * len(obj.mesh.faces)
            + len(obj.name.encode("utf-8"))
            for obj in objects
        )
        if total_records > MAX_OBJ_RECORDS or estimated_bytes > MAX_OBJ_BYTES:
            raise ObjFormatError("Selected scene geometry exceeds the safe OBJ export limits")
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="\n", prefix=f".{target.name}.", suffix=".tmp", dir=target.parent, delete=False) as stream:
            temporary = stream.name
            stream.write("# Aurora Nexus Wavefront OBJ export; materials and hierarchy are not included\n")
            for obj in objects:
                stream.write(f"o {obj.name.replace(chr(10), ' ').replace(chr(13), ' ')}\n")
                for point in obj.mesh.vertices:
                    stream.write("v {:.9g} {:.9g} {:.9g}\n".format(*_world_point(obj, point)))
                uv_faces = obj.mesh.uv_maps.get(obj.mesh.active_uv_map or "")
                if uv_faces is not None:
                    for face_uvs in uv_faces:
                        for u, v in face_uvs:
                            stream.write(f"vt {u:.9g} {v:.9g}\n")
                face_uv_offset = 0
                for face_index, face in enumerate(obj.mesh.faces):
                    if uv_faces is None:
                        indices = [str(vertex_offset + index + 1) for index in face]
                    else:
                        uv_start = texture_offset + face_uv_offset
                        indices = [
                            f"{vertex_offset + vertex_index + 1}/{uv_start + corner_index + 1}"
                            for corner_index, vertex_index in enumerate(face)
                        ]
                        face_uv_offset += len(face)
                    stream.write("f " + " ".join(indices) + "\n")
                vertex_offset += len(obj.mesh.vertices)
                if uv_faces is not None:
                    texture_offset += sum(len(face) for face in uv_faces)
            stream.flush()
            os.fsync(stream.fileno())
        if Path(temporary).stat().st_size > MAX_OBJ_BYTES:
            raise ObjFormatError("Exported OBJ exceeds the 256 MiB file limit")
        os.replace(temporary, target)
        temporary = None
    except ObjFormatError:
        raise
    except OSError as exc:
        raise ObjFormatError(f"Could not write OBJ file: {exc}") from exc
    finally:
        if temporary is not None:
            try:
                os.unlink(temporary)
            except OSError:
                pass
    return target
