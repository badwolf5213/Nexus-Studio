# SPDX-License-Identifier: GPL-2.0-or-later
"""Bounded Wavefront OBJ mesh import/export independent of Blender."""

from __future__ import annotations

from dataclasses import dataclass
import math
import hashlib
import mimetypes
import os
from pathlib import Path
import tempfile
import shlex
from collections.abc import Iterable

from .scene import Material, MeshData, Scene, SceneError, SceneObject
from .task_control import ProgressCallback, TaskCancelled, check_cancelled, report_progress


MAX_OBJ_BYTES = 256 * 1024 * 1024
MAX_OBJ_RECORDS = 2_000_000
MAX_OBJ_ELEMENTS = 1_000_000
MAX_FACE_CORNERS = 4096
MAX_OBJ_LINE_BYTES = 1024 * 1024
MAX_MTL_BYTES = 16 * 1024 * 1024
MAX_MTL_MATERIALS = 10_000
MAX_OBJ_TEXTURE_BYTES = 256 * 1024 * 1024
MAX_MTL_LIBRARIES = 32


class ObjFormatError(ValueError):
    """An OBJ file is malformed, unsupported, or outside safe limits."""


@dataclass(frozen=True)
class ObjImportResult:
    object_ids: tuple[str, ...]
    warnings: tuple[str, ...]
    assets: dict[str, bytes] | None = None
    media_types: dict[str, str] | None = None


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


def _read_records(lines: Iterable[str], *, cancel_event=None, progress: ProgressCallback | None = None, total_bytes: int = 0):
    vertices: list[tuple[float, float, float]] = []
    texcoords: list[tuple[float, float]] = []
    normal_count = 0
    objects: list[tuple[str, str | None, list[tuple[tuple[int, int | None], ...]]]] = []
    material_libraries: list[str] = []
    warnings: list[str] = []
    warning_set: set[str] = set()
    current_name = "Object"
    current_material: str | None = None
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

    def flush_faces() -> None:
        if current_faces:
            objects.append((current_name, current_material, current_faces.copy()))
            current_faces.clear()

    for line_number, raw_line in enumerate(lines, 1):
        if line_number % 1024 == 0:
            check_cancelled(cancel_event)
            report_progress(progress, line_number, 0, "Reading OBJ records")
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
                flush_faces()
                current_name = name
            elif kind == "mtllib":
                try:
                    names = shlex.split(line, comments=True, posix=True)[1:]
                except ValueError:
                    names = []
                if not names:
                    warn(f"OBJ line {line_number}: invalid or empty material library record")
                else:
                    remaining_libraries = MAX_MTL_LIBRARIES - len(material_libraries)
                    material_libraries.extend(names[:remaining_libraries])
                    if len(names) > remaining_libraries:
                        warn("OBJ material library limit reached; additional libraries were skipped")
            elif kind == "usemtl":
                flush_faces()
                current_material = " ".join(values).strip() or None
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

    flush_faces()
    if not vertices or not objects:
        raise ObjFormatError("OBJ file contains no polygon mesh")
    return vertices, texcoords, objects, material_libraries, warnings


def _map_filename(value: str) -> str:
    """Strip common MTL map options and return the remaining filename."""
    try:
        parts = shlex.split(value, comments=True, posix=True)
    except ValueError as exc:
        raise ObjFormatError("MTL texture path has invalid quoting") from exc
    one_value = {"-blendu", "-blendv", "-cc", "-clamp", "-texres", "-bm", "-boost",
                 "-imfchan", "-type", "-colorspace", "-mip", "-mm"}
    while parts and parts[0].startswith("-"):
        option = parts.pop(0)
        if option in {"-o", "-s", "-t"}:
            consumed = 0
            while parts and consumed < 3:
                try:
                    float(parts[0])
                except ValueError:
                    break
                parts.pop(0)
                consumed += 1
        elif option in one_value:
            required = 2 if option == "-mm" else 1
            if len(parts) < required:
                raise ObjFormatError(f"MTL map option {option} is missing its argument")
            del parts[:required]
        else:
            raise ObjFormatError(f"Unsupported MTL texture-map option: {option}")
    if not parts:
        raise ObjFormatError("MTL texture map is missing its filename")
    return " ".join(parts)


def _read_material_libraries(source: Path, library_names: list[str], max_asset_bytes: int, *, cancel_event=None,
                             progress: ProgressCallback | None = None):
    materials: dict[str, Material] = {}
    assets: dict[str, bytes] = {}
    media_types: dict[str, str] = {}
    warnings: list[str] = []
    root = source.parent.resolve()
    total_texture_bytes = 0

    def warn(message: str) -> None:
        if message not in warnings and len(warnings) < 256:
            warnings.append(message)

    for library_name in dict.fromkeys(library_names):
        check_cancelled(cancel_event)
        relative = Path(library_name)
        if relative.is_absolute() or any(part in {"", ".", ".."} for part in relative.parts):
            warn(f"Unsafe OBJ material-library path was skipped: {library_name!r}")
            continue
        try:
            library = (root / relative).resolve(strict=True)
            if not library.is_relative_to(root) or not library.is_file():
                warn(f"OBJ material library is outside the selected folder or is not a file: {library_name!r}")
                continue
            if library.stat().st_size > MAX_MTL_BYTES:
                warn(f"OBJ material library exceeds the 16 MiB limit: {library_name!r}")
                continue
            with library.open("rb") as stream:
                raw_material_data = stream.read(MAX_MTL_BYTES + 1)
            if len(raw_material_data) > MAX_MTL_BYTES:
                warn(f"OBJ material library exceeds the 16 MiB limit: {library_name!r}")
                continue
            text = raw_material_data.decode("utf-8-sig")
        except (OSError, UnicodeError, RuntimeError) as exc:
            warn(f"Could not read OBJ material library {library_name!r}: {exc}")
            continue

        current: Material | None = None
        for line_number, raw in enumerate(text.splitlines(), 1):
            if line_number % 512 == 0:
                check_cancelled(cancel_event)
            if len(raw.encode("utf-8")) > MAX_OBJ_LINE_BYTES:
                warn(f"MTL line {line_number} exceeds the 1 MiB limit and was skipped")
                continue
            line = raw.partition("#")[0].strip()
            if not line:
                continue
            fields = line.split(None, 1)
            kind = fields[0]
            value = fields[1].strip() if len(fields) > 1 else ""
            if kind == "newmtl":
                name = value
                if not name or len(name) > 512 or any(ord(char) < 32 for char in name):
                    current = None
                    warn(f"MTL line {line_number}: invalid material name")
                elif name in materials:
                    current = materials[name]
                    warn(f"MTL material {name!r} is defined more than once; later properties are used")
                elif len(materials) >= MAX_MTL_MATERIALS:
                    current = None
                    warn("MTL material count limit reached; additional material definitions were skipped")
                else:
                    current = Material(name=name)
                    materials[name] = current
            elif current is None:
                warn(f"MTL line {line_number}: property before a valid newmtl record was skipped")
            elif kind in {"Kd", "d", "Tr"}:
                try:
                    values = [float(part) for part in value.split()]
                    if kind == "Kd" and len(values) >= 3 and all(math.isfinite(item) for item in values[:3]):
                        current.diffuse_color = tuple(max(0.0, min(1.0, item)) for item in values[:3]) + (current.diffuse_color[3],)
                    elif kind in {"d", "Tr"} and values and math.isfinite(values[0]):
                        alpha = max(0.0, min(1.0, 1.0 - values[0] if kind == "Tr" else values[0]))
                        current.diffuse_color = current.diffuse_color[:3] + (alpha,)
                    else:
                        raise ValueError("wrong component count")
                except ValueError:
                    warn(f"MTL line {line_number}: invalid {kind} value was ignored")
            elif kind in {"map_Kd", "map_Bump", "bump", "norm", "map_Ks", "map_Ns", "map_d"}:
                role = {"map_Kd": "diffuse", "map_Bump": "bump", "bump": "bump",
                        "norm": "normal", "map_Ks": "specular", "map_Ns": "specular", "map_d": "alpha"}[kind]
                try:
                    texture_name = _map_filename(value)
                    texture_path = (library.parent / texture_name).resolve(strict=True)
                    if not texture_path.is_relative_to(root) or not texture_path.is_file():
                        raise ObjFormatError("texture path resolves outside the selected OBJ folder")
                    size = texture_path.stat().st_size
                    remaining_asset_bytes = max_asset_bytes - total_texture_bytes
                    if size > min(MAX_OBJ_TEXTURE_BYTES, remaining_asset_bytes):
                        raise ObjFormatError("texture assets exceed the current safe import size limit")
                    with texture_path.open("rb") as stream:
                        chunks = []
                        read_bytes = 0
                        while chunk := stream.read(1024 * 1024):
                            check_cancelled(cancel_event)
                            read_bytes += len(chunk)
                            if read_bytes > size:
                                raise ObjFormatError("texture changed while it was being read")
                            chunks.append(chunk)
                            report_progress(progress, read_bytes, size, "Reading OBJ texture")
                        payload = b"".join(chunks)
                    if len(payload) != size:
                        raise ObjFormatError("texture changed while it was being read")
                    digest = hashlib.sha256(payload).hexdigest()
                    asset_id = f"sha256:{digest}"
                    assets[asset_id] = payload
                    media_types[asset_id] = mimetypes.guess_type(texture_path.name)[0] or "application/octet-stream"
                    current.texture_maps[role] = asset_id
                    total_texture_bytes += size
                except TaskCancelled:
                    raise
                except (OSError, ValueError, RuntimeError) as exc:
                    warn(f"MTL line {line_number}: texture map was skipped: {exc}")
            elif kind in {"Ka", "Ks", "Ke", "Ns", "Ni", "illum", "Tf", "Pr", "Pm"}:
                continue
            else:
                warn(f"Unsupported MTL record {kind[:64]!r} was skipped")

    return materials, assets, media_types, warnings


def import_obj(path: str | os.PathLike[str], scene: Scene, *, max_asset_bytes: int = MAX_OBJ_TEXTURE_BYTES,
               cancel_event=None, progress: ProgressCallback | None = None) -> ObjImportResult:
    """Parse OBJ geometry first, then add all valid objects to the scene."""
    source = Path(path).expanduser()
    try:
        if source.stat().st_size > MAX_OBJ_BYTES:
            raise ObjFormatError("OBJ file exceeds the 256 MiB import limit")
        total_bytes = source.stat().st_size
        with source.open("rb") as stream:
            bytes_read = 0

            def bounded_lines():
                nonlocal bytes_read
                while raw_line := stream.readline(MAX_OBJ_BYTES + 1):
                    bytes_read += len(raw_line)
                    if bytes_read % (1024 * 1024) < len(raw_line):
                        check_cancelled(cancel_event)
                        report_progress(progress, bytes_read, total_bytes, "Reading OBJ records")
                    if bytes_read > MAX_OBJ_BYTES:
                        raise ObjFormatError("OBJ file exceeds the 256 MiB import limit")
                    if len(raw_line) > MAX_OBJ_LINE_BYTES:
                        raise ObjFormatError("OBJ contains a line longer than the 1 MiB safety limit")
                    try:
                        yield raw_line.decode("utf-8-sig" if bytes_read == len(raw_line) else "utf-8")
                    except UnicodeError as exc:
                        raise ObjFormatError(f"OBJ near byte {bytes_read}: text is not valid UTF-8") from exc

            vertices, texcoords, records, material_libraries, warnings = _read_records(
                bounded_lines(), cancel_event=cancel_event, progress=progress, total_bytes=total_bytes,
            )
    except ObjFormatError:
        raise
    except (OSError, UnicodeError) as exc:
        raise ObjFormatError(f"Could not read OBJ file: {exc}") from exc

    prepared: list[tuple[str, MeshData]] = []
    for object_index, (object_name, material_name, source_faces) in enumerate(records):
        check_cancelled(cancel_event)
        local_vertices: list[tuple[float, float, float]] = []
        global_to_local: dict[int, int] = {}
        local_faces: list[tuple[int, ...]] = []
        local_uv_faces: list[list[tuple[float, float]]] = []
        has_any_uv = any(texture_index is not None for face in source_faces for _, texture_index in face)
        for face_index, face in enumerate(source_faces):
            if face_index % 1024 == 0:
                check_cancelled(cancel_event)
                report_progress(progress, object_index, max(1, len(records)), "Building OBJ meshes")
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
        import_name = f"{object_name} [{material_name}]" if material_name else object_name
        prepared.append((import_name, material_name, mesh))

    if type(max_asset_bytes) is not int or max_asset_bytes < 0:
        raise ObjFormatError("Maximum imported asset size must be a nonnegative integer")
    materials, assets, media_types, material_warnings = _read_material_libraries(
        source, material_libraries, min(max_asset_bytes, MAX_OBJ_TEXTURE_BYTES),
        cancel_event=cancel_event, progress=progress,
    )
    warnings.extend(material_warnings)

    existing_names = {obj.name for obj in scene.objects.values()}
    for object_name, _, mesh in prepared:
        check_cancelled(cancel_event)
        if not object_name.strip() or len(object_name) > 512 or any(ord(char) < 32 for char in object_name):
            raise ObjFormatError("OBJ object name must contain 1-512 characters")
        if object_name in existing_names:
            warnings.append(f"Object {object_name!r} duplicates a scene name; it will be imported as-is")
        try:
            mesh.validate()
        except SceneError as exc:
            raise ObjFormatError(f"OBJ object {object_name!r} is invalid: {exc}") from exc
    for material in materials.values():
        scene.add_material(material)
    created = []
    for name, material_name, mesh in prepared:
        check_cancelled(cancel_event)
        obj = scene.add_mesh(name, mesh)
        if material_name:
            material = materials.get(material_name)
            if material is None:
                warnings.append(f"OBJ material {material_name!r} was not found; object uses the default material")
            else:
                obj.material_id = material.id
        created.append(obj.id)
    return ObjImportResult(tuple(created), tuple(dict.fromkeys(warnings)), assets, media_types)


def _world_point(obj: SceneObject, point: tuple[float, float, float]) -> tuple[float, float, float]:
    x, y, z = (point[index] * obj.scale[index] for index in range(3))
    rx, ry, rz = (math.radians(value) for value in obj.rotation_degrees)
    y, z = y * math.cos(rx) - z * math.sin(rx), y * math.sin(rx) + z * math.cos(rx)
    x, z = x * math.cos(ry) + z * math.sin(ry), -x * math.sin(ry) + z * math.cos(ry)
    x, y = x * math.cos(rz) - y * math.sin(rz), x * math.sin(rz) + y * math.cos(rz)
    return (x + obj.position[0], y + obj.position[1], z + obj.position[2])


def export_obj(path: str | os.PathLike[str], scene: Scene, object_ids: tuple[str, ...] | None = None,
               *, cancel_event=None, progress: ProgressCallback | None = None) -> Path:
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
        source_obj = scene.objects[object_id]
        obj = SceneObject.from_dict(source_obj.to_dict())
        if obj.modifiers:
            obj.mesh = obj.mesh.evaluated(obj.modifiers)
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
        completed_records = 0
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="\n", prefix=f".{target.name}.", suffix=".tmp", dir=target.parent, delete=False) as stream:
            temporary = stream.name
            stream.write("# Aurora Nexus Wavefront OBJ export; materials and hierarchy are not included\n")
            for obj in objects:
                check_cancelled(cancel_event)
                stream.write(f"o {obj.name.replace(chr(10), ' ').replace(chr(13), ' ')}\n")
                for point_index, point in enumerate(obj.mesh.vertices):
                    if point_index % 2048 == 0:
                        check_cancelled(cancel_event)
                        report_progress(progress, completed_records, total_records, "Writing OBJ geometry")
                    stream.write("v {:.9g} {:.9g} {:.9g}\n".format(*_world_point(obj, point)))
                    completed_records += 1
                uv_faces = obj.mesh.uv_maps.get(obj.mesh.active_uv_map or "")
                if uv_faces is not None:
                    for uv_index, face_uvs in enumerate(uv_faces):
                        if uv_index % 2048 == 0:
                            check_cancelled(cancel_event)
                        for u, v in face_uvs:
                            stream.write(f"vt {u:.9g} {v:.9g}\n")
                            completed_records += 1
                face_uv_offset = 0
                for face_index, face in enumerate(obj.mesh.faces):
                    if face_index % 2048 == 0:
                        check_cancelled(cancel_event)
                        report_progress(progress, completed_records, total_records, "Writing OBJ geometry")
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
                    completed_records += 1 + len(face)
                vertex_offset += len(obj.mesh.vertices)
                if uv_faces is not None:
                    texture_offset += sum(len(face) for face in uv_faces)
            stream.flush()
            os.fsync(stream.fileno())
        check_cancelled(cancel_event)
        report_progress(progress, total_records, total_records, "Finalizing OBJ")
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
