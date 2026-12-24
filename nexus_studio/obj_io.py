# SPDX-License-Identifier: GPL-2.0-or-later
"""Bounded Wavefront OBJ mesh import/export independent of Blender."""

from __future__ import annotations

from dataclasses import dataclass
import math
import hashlib
import mimetypes
import os
from pathlib import Path
import shutil
import tempfile
import shlex
from collections.abc import Iterable
from typing import Mapping

from .scene import Material, MeshData, Scene, SceneError, SceneObject
from .smoothing import groups_from_normals, mesh_corner_normals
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
_OBJ_MAP_DIRECTIVES = {
    "diffuse": "map_Kd", "bump": "map_Bump", "normal": "norm",
    "specular": "map_Ks", "alpha": "map_d",
}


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
    normals: list[tuple[float, float, float]] = []
    current_smoothing: int | None = None
    objects: list[tuple[str, str | None, list[tuple[tuple[tuple[int, int | None], ...], str | None]]]] = []
    material_libraries: list[str] = []
    warnings: list[str] = []
    warning_set: set[str] = set()
    current_name = "Object"
    current_material: str | None = None
    current_faces: list[tuple[tuple[tuple[int, int | None], ...], str | None]] = []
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
            objects.append((current_name, None, current_faces.copy()))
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
                corners: list[tuple[int, int | None, int | None]] = []
                for value in values:
                    parts = value.split("/")
                    if len(parts) > 3 or not parts[0]:
                        raise ObjFormatError(f"OBJ line {line_number}: malformed face corner")
                    vertex_index = _resolve_index(parts[0], len(vertices), "vertex", line_number)
                    texture_index = None
                    if len(parts) >= 2 and parts[1]:
                        texture_index = _resolve_index(parts[1], len(texcoords), "texture", line_number)
                    normal_index = None
                    if len(parts) == 3 and parts[2]:
                        normal_index = _resolve_index(parts[2], len(normals), "normal", line_number)
                    corners.append((vertex_index, texture_index, normal_index))
                current_faces.append((tuple(corners), current_material, current_smoothing))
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
                current_material = " ".join(values).strip() or None
            elif kind == "vn":
                if len(values) < 3:
                    raise ObjFormatError(f"OBJ line {line_number}: normal requires three coordinates")
                normals.append(tuple(_finite_float(value, "normal coordinate", line_number)
                                     for value in values[:3]))
                elements += 1
            elif kind == "s":
                group = values[0] if values else "off"
                if group.isascii() and group.isdigit():  # 0 means off; numbers past 32 start over
                    current_smoothing = 1 << ((int(group[-9:]) - 1) % 32) if int(group[-9:]) else 0
                else:
                    current_smoothing = 0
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
    return vertices, texcoords, normals, objects, material_libraries, warnings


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
                warn(f"MTL {kind} material property is not represented by Nexus's classic material model")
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

            vertices, texcoords, normals, records, material_libraries, warnings = _read_records(
                bounded_lines(), cancel_event=cancel_event, progress=progress, total_bytes=total_bytes,
            )
    except ObjFormatError:
        raise
    except (OSError, UnicodeError) as exc:
        raise ObjFormatError(f"Could not read OBJ file: {exc}") from exc

    prepared: list[tuple[str, list[str | None], MeshData]] = []
    for object_index, (object_name, _unused_material, source_faces) in enumerate(records):
        check_cancelled(cancel_event)
        local_vertices: list[tuple[float, float, float]] = []
        global_to_local: dict[int, int] = {}
        local_faces: list[tuple[int, ...]] = []
        local_uv_faces: list[list[tuple[float, float]]] = []
        face_material_names = []
        has_any_uv = any(texture_index is not None for face, _material, _smoothing in source_faces
                         for _, texture_index, _normal in face)
        for face_index, (face, material_name, _smoothing) in enumerate(source_faces):
            if face_index % 1024 == 0:
                check_cancelled(cancel_event)
                report_progress(progress, object_index, max(1, len(records)), "Building OBJ meshes")
            local_face: list[int] = []
            local_uv_face: list[tuple[float, float]] = []
            for vertex_index, texture_index, _normal in face:
                if vertex_index not in global_to_local:
                    global_to_local[vertex_index] = len(local_vertices)
                    local_vertices.append(vertices[vertex_index])
                local_face.append(global_to_local[vertex_index])
                local_uv_face.append((0.0, 0.0) if texture_index is None else texcoords[texture_index])
            local_faces.append(tuple(local_face))
            local_uv_faces.append(local_uv_face)
            face_material_names.append(material_name)
        mesh = MeshData(local_vertices, local_faces)
        if has_any_uv:
            mesh.uv_maps["UVMap"] = local_uv_faces
            mesh.active_uv_map = "UVMap"
        try:
            mesh.validate()
        except SceneError as exc:
            raise ObjFormatError(f"OBJ object {object_name!r} is invalid: {exc}") from exc
        shading = [normal for face, _material, _smoothing in source_faces for _, _, normal in face]
        if None not in shading:
            mesh.face_smoothing = groups_from_normals(
                mesh.vertices, mesh.faces, [normals[index] for index in shading])
        elif any(smoothing is not None for _face, _material, smoothing in source_faces):
            mesh.face_smoothing = [smoothing or 0 for _face, _material, smoothing in source_faces]
        prepared.append((object_name, face_material_names, mesh))

    if type(max_asset_bytes) is not int or max_asset_bytes < 0:
        raise ObjFormatError("Maximum imported asset size must be a nonnegative integer")
    materials, assets, media_types, material_warnings = _read_material_libraries(
        source, material_libraries, min(max_asset_bytes, MAX_OBJ_TEXTURE_BYTES),
        cancel_event=cancel_event, progress=progress,
    )
    warnings.extend(material_warnings)

    existing_names = {obj.name for obj in scene.objects.values()}
    for object_name, _material_names, mesh in prepared:
        check_cancelled(cancel_event)
        if not object_name.strip() or len(object_name) > 512 or any(ord(char) < 32 for char in object_name):
            raise ObjFormatError("OBJ object name must contain 1-512 characters")
        if object_name in existing_names:
            warnings.append(f"Object {object_name!r} duplicates a scene name; it will be imported as-is")
        try:
            mesh.validate()
        except SceneError as exc:
            raise ObjFormatError(f"OBJ object {object_name!r} is invalid: {exc}") from exc
    candidate = Scene.from_dict(scene.to_dict())
    for material in materials.values():
        candidate.add_material(material)
    created = []
    for name, material_names, mesh in prepared:
        check_cancelled(cancel_event)
        assignments: list[str | None] = []
        for material_name in material_names:
            material = materials.get(material_name) if material_name else None
            if material_name and material is None:
                warnings.append(f"OBJ material {material_name!r} was not found; its faces use the default material")
            assignments.append(material.id if material else None)
        if any(assignments):
            mesh.face_material_ids = assignments
        obj = candidate.add_mesh(name, mesh)
        created.append(obj.id)
    candidate.validate()
    for material in materials.values():
        scene.materials[material.id] = candidate.materials[material.id]
    for object_id in created:
        scene.objects[object_id] = candidate.objects[object_id]
    if normals:
        warnings.append("OBJ normals were turned into smoothing groups; hand-edited normals are not kept.")
    return ObjImportResult(tuple(created), tuple(dict.fromkeys(warnings)), assets, media_types)


def _world_point(obj: SceneObject, point: tuple[float, float, float]) -> tuple[float, float, float]:
    x, y, z = (point[index] * obj.scale[index] for index in range(3))
    rx, ry, rz = (math.radians(value) for value in obj.rotation_degrees)
    y, z = y * math.cos(rx) - z * math.sin(rx), y * math.sin(rx) + z * math.cos(rx)
    x, z = x * math.cos(ry) + z * math.sin(ry), -x * math.sin(ry) + z * math.cos(ry)
    x, y = x * math.cos(rz) - y * math.sin(rz), x * math.sin(rz) + y * math.cos(rz)
    return (x + obj.position[0], y + obj.position[1], z + obj.position[2])


def _obj_texture_extension(payload: bytes, media_type: str | None) -> str:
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
    declared = {
        "image/png": "png", "image/jpeg": "jpg", "image/bmp": "bmp",
        "image/tga": "tga", "image/x-tga": "tga", "image/jp2": "jp2",
        "image/j2k": "j2k", "image/j2c": "j2c",
    }.get((media_type or "").casefold())
    if detected and declared and detected != declared and {detected, declared} != {"j2c", "j2k"}:
        raise ObjFormatError(f"Texture bytes do not match the declared image type ({media_type})")
    extension = detected or declared
    if extension is None:
        raise ObjFormatError("OBJ material texture has an unsupported or unknown image format")
    return extension


def _publish_obj_outputs(staging: Path, target: Path, cancel_event=None) -> None:
    outputs = sorted((item for item in staging.iterdir() if item.is_file()), key=lambda item: item.name)
    if not outputs or not (staging / target.name).is_file():
        raise ObjFormatError("OBJ export staging is incomplete")
    backup_dir = Path(tempfile.mkdtemp(prefix=".nexus-obj-backup-", dir=target.parent))
    backups: list[tuple[Path, Path]] = []
    installed: list[Path] = []
    try:
        for source in outputs:
            check_cancelled(cancel_event)
            destination = target.parent / source.name
            if destination.exists():
                if destination.is_symlink() or not destination.is_file():
                    raise ObjFormatError(f"Refusing to replace a non-file OBJ export destination: {destination.name}")
                backup = backup_dir / source.name
                os.replace(destination, backup)
                backups.append((backup, destination))
            os.replace(source, destination)
            installed.append(destination)
        check_cancelled(cancel_event)
    except (OSError, ObjFormatError, TaskCancelled) as original:
        rollback_errors = []
        for destination in reversed(installed):
            try:
                destination.unlink(missing_ok=True)
            except OSError as exc:
                rollback_errors.append(str(exc))
        for backup, destination in reversed(backups):
            try:
                os.replace(backup, destination)
            except OSError as exc:
                rollback_errors.append(str(exc))
        if rollback_errors:
            raise ObjFormatError(
                f"OBJ output failed ({original}); rollback was incomplete. Previous files remain in "
                f"{backup_dir}: {'; '.join(rollback_errors)}"
            ) from original
        shutil.rmtree(backup_dir, ignore_errors=True)
        if isinstance(original, TaskCancelled):
            raise
        raise
    shutil.rmtree(backup_dir, ignore_errors=True)


def export_obj(path: str | os.PathLike[str], scene: Scene, object_ids: tuple[str, ...] | None = None,
               *, assets: Mapping[str, bytes] | None = None,
               media_types: Mapping[str, str] | None = None,
               cancel_event=None, progress: ProgressCallback | None = None) -> Path:
    """Write selected meshes with Wavefront MTL, UVs, face materials and map sidecars."""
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

    asset_payloads = assets or {}
    asset_types = media_types or {}
    assigned_material_ids = []
    seen_material_ids = set()
    for obj in objects:
        for face_index in range(len(obj.mesh.faces)):
            check_cancelled(cancel_event)
            material_id = (obj.mesh.face_material_ids[face_index] if obj.mesh.face_material_ids else None) or obj.material_id
            if material_id is not None and material_id not in seen_material_ids:
                seen_material_ids.add(material_id)
                assigned_material_ids.append(material_id)
    ordered_material_ids = assigned_material_ids
    if any(material_id not in scene.materials for material_id in ordered_material_ids):
        raise ObjFormatError("Selected geometry references a missing material")
    material_names: dict[str, str] = {}
    used_names: set[str] = set()
    texture_sidecars: dict[str, bytes] = {}
    material_lines: list[str] = []
    texture_bytes = 0
    for ordinal, material_id in enumerate(ordered_material_ids, 1):
        check_cancelled(cancel_event)
        material = scene.materials[material_id]
        base_name = " ".join(part for part in material.name.replace("\r", " ").replace("\n", " ").split()) or f"Material {ordinal}"
        safe_name = base_name[:480]
        unique_name = safe_name
        suffix = 2
        while unique_name.casefold() in used_names:
            unique_name = f"{safe_name[:470]}_{suffix}"
            suffix += 1
        used_names.add(unique_name.casefold())
        material_names[material_id] = unique_name
        rgba = material.diffuse_color
        material_lines.extend((f"newmtl {unique_name}", f"Kd {rgba[0]:.9g} {rgba[1]:.9g} {rgba[2]:.9g}",
                               f"d {rgba[3]:.9g}"))
        for role, directive in _OBJ_MAP_DIRECTIVES.items():
            asset_id = material.texture_maps.get(role)
            if not asset_id:
                continue
            payload = asset_payloads.get(asset_id)
            if not isinstance(payload, bytes) or not payload:
                raise ObjFormatError(f"Material {material.name!r} references a missing {role} image asset")
            extension = _obj_texture_extension(payload, asset_types.get(asset_id))
            digest = hashlib.sha256(payload).hexdigest()
            filename = f"NexusTexture_{digest}.{extension}"
            if filename not in texture_sidecars:
                texture_bytes += len(payload)
                if texture_bytes > MAX_OBJ_TEXTURE_BYTES:
                    raise ObjFormatError("Selected material images exceed the 256 MiB OBJ texture export limit")
                texture_sidecars[filename] = payload
            material_lines.append(f"{directive} {filename}")
        material_lines.append("")

    needs_default = False
    for obj in objects:
        for index in range(len(obj.mesh.faces)):
            if index % 2048 == 0:
                check_cancelled(cancel_event)
            if ((obj.mesh.face_material_ids[index] if obj.mesh.face_material_ids else None) or obj.material_id) is None:
                needs_default = bool(ordered_material_ids)
                if needs_default:
                    break
        if needs_default:
            break
    if needs_default:
        material_names[""] = "Nexus_Default"
        material_lines.extend(("newmtl Nexus_Default", "Kd 0.8 0.8 0.8", "d 1", ""))

    target = Path(path).expanduser().resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".nexus-obj-stage-", dir=target.parent))
    staged_target = staging / target.name
    temporary: str | None = None
    vertex_offset = texture_offset = normal_offset = 0
    active_smoothing: str | None = None
    try:
        total_records = sum(
            len(obj.mesh.vertices) + len(obj.mesh.faces) + sum(len(face) for face in obj.mesh.faces)
            + (sum(len(face) for face in obj.mesh.uv_maps.get(obj.mesh.active_uv_map or "", ()))
               if obj.mesh.uv_maps.get(obj.mesh.active_uv_map or "") is not None else 0)
            for obj in objects
        )
        estimated_bytes = sum(
            96 * len(obj.mesh.vertices)
            + 96 * sum(len(face) for face in obj.mesh.faces)
            + 128 * len(obj.mesh.faces)
            + (64 * sum(len(face) for face in obj.mesh.faces) if obj.mesh.face_smoothing else 0)
            + (64 * sum(len(face) for face in obj.mesh.uv_maps.get(obj.mesh.active_uv_map or "", ()))
               if obj.mesh.uv_maps.get(obj.mesh.active_uv_map or "") is not None else 0)
            + len(obj.name.encode("utf-8"))
            for obj in objects
        )
        if total_records > MAX_OBJ_RECORDS or estimated_bytes > MAX_OBJ_BYTES:
            raise ObjFormatError("Selected scene geometry exceeds the safe OBJ export limits")
        completed_records = 0
        if ordered_material_ids:
            mtl_path = staged_target.with_suffix(".mtl")
            mtl_temp = None
            try:
                with tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="\n", prefix=f".{mtl_path.name}.",
                                                 suffix=".tmp", dir=staging, delete=False) as mtl_stream:
                    mtl_temp = mtl_stream.name
                    mtl_stream.write("# Nexus Studio Wavefront material library\n\n")
                    mtl_stream.write("\n".join(material_lines))
                    mtl_stream.flush()
                    os.fsync(mtl_stream.fileno())
                check_cancelled(cancel_event)
                os.replace(mtl_temp, mtl_path)
                mtl_temp = None
            finally:
                if mtl_temp is not None:
                    Path(mtl_temp).unlink(missing_ok=True)
            texture_bytes_written = 0
            for filename, payload in texture_sidecars.items():
                check_cancelled(cancel_event)
                sidecar = staging / filename
                with tempfile.NamedTemporaryFile("wb", prefix=f".{sidecar.name}.", suffix=".tmp", dir=staging, delete=False) as image_stream:
                    image_temp = image_stream.name
                    for offset in range(0, len(payload), 1024 * 1024):
                        check_cancelled(cancel_event)
                        image_stream.write(payload[offset:offset + 1024 * 1024])
                        texture_bytes_written += min(1024 * 1024, len(payload) - offset)
                        report_progress(progress, texture_bytes_written, max(1, texture_bytes), "Writing OBJ texture sidecars")
                    image_stream.flush()
                    os.fsync(image_stream.fileno())
                try:
                    check_cancelled(cancel_event)
                    os.replace(image_temp, sidecar)
                finally:
                    Path(image_temp).unlink(missing_ok=True)
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="\n", prefix=f".{target.name}.", suffix=".tmp", dir=staging, delete=False) as stream:
            temporary = stream.name
            stream.write("# Nexus Studio Wavefront OBJ export; hierarchy is not included\n")
            if ordered_material_ids:
                stream.write(f"mtllib {shlex.quote(staged_target.with_suffix('.mtl').name)}\n")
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
                mirrored = obj.mirrored  # written with the corners reversed, so the outside stays outside
                side = -1.0 if mirrored else 1.0
                normal_lines: dict[str, int] = {}
                corner_shading: list[int] = []
                if obj.mesh.face_smoothing:
                    world = [_world_point(obj, point) for point in obj.mesh.vertices]
                    for corner_index, normal in enumerate(mesh_corner_normals(obj.mesh, world).tolist()):
                        if corner_index % 8192 == 0:
                            check_cancelled(cancel_event)
                        line = "vn {:.6g} {:.6g} {:.6g}\n".format(*(round(side * value, 6) + 0.0 for value in normal))
                        number = normal_lines.setdefault(line, len(normal_lines))
                        corner_shading.append(normal_offset + number + 1)
                    stream.writelines(normal_lines)
                    normal_offset += len(normal_lines)
                face_uv_offset = corner_offset = 0
                active_material = object()
                if not obj.mesh.face_smoothing and active_smoothing not in (None, "off"):
                    active_smoothing = "off"
                    stream.write("s off\n")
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
                    if corner_shading:
                        separator = "//" if uv_faces is None else "/"
                        indices = [f"{text}{separator}{corner_shading[corner_offset + corner_index]}"
                                   for corner_index, text in enumerate(indices)]
                        corner_offset += len(face)
                        # OBJ knows one group per polygon; the normals above carry the exact shading.
                        mask = obj.mesh.face_smoothing[face_index]
                        smoothing = str((mask & -mask).bit_length()) if mask else "off"
                        if smoothing != active_smoothing:
                            active_smoothing = smoothing
                            stream.write(f"s {smoothing}\n")
                    face_material_id = (obj.mesh.face_material_ids[face_index]
                                        if obj.mesh.face_material_ids else None) or obj.material_id
                    if ordered_material_ids and face_material_id != active_material:
                        active_material = face_material_id
                        stream.write(f"usemtl {material_names[face_material_id or '']}\n")
                    if mirrored:
                        indices.reverse()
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
        os.replace(temporary, staged_target)
        temporary = None
        _publish_obj_outputs(staging, target, cancel_event)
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
        shutil.rmtree(staging, ignore_errors=True)
    return target
