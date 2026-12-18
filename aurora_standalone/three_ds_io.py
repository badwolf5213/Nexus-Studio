# SPDX-License-Identifier: GPL-2.0-or-later
"""Bounded geometry and UV import for Autodesk 3D Studio (3DS) chunk files."""

from __future__ import annotations

import math
import hashlib
import mimetypes
import os
from pathlib import Path
import struct
from dataclasses import dataclass, field

from .scene import Material, MeshData, Scene, SceneError


MAX_3DS_BYTES = 256 * 1024 * 1024
MAX_3DS_VERTICES_PER_MESH = 65_535
MAX_3DS_FACES_PER_MESH = 65_535
MAX_3DS_OBJECTS = 10_000
MAX_3DS_TOTAL_VERTICES = 1_000_000
MAX_3DS_TOTAL_FACES = 1_000_000
MAX_3DS_TEXTURE_BYTES = 256 * 1024 * 1024
MAX_CHUNK_DEPTH = 32
MAX_SIBLING_CHUNKS = 100_000
_CHUNK_HEADER = struct.Struct("<HI")


class ThreeDSFormatError(ValueError):
    """A 3DS chunk tree or mesh payload is malformed or out of bounds."""


@dataclass(frozen=True)
class ThreeDSImportResult:
    object_ids: tuple[str, ...]
    warnings: tuple[str, ...]
    assets: dict[str, bytes] = field(default_factory=dict)
    media_types: dict[str, str] = field(default_factory=dict)


def _finite_floats(data: memoryview, offset: int, count: int, label: str) -> tuple[float, ...]:
    values = struct.unpack_from(f"<{count}f", data, offset)
    if any(not math.isfinite(value) for value in values):
        raise ThreeDSFormatError(f"3DS {label} contains a non-finite value")
    return values


def _chunks(data: memoryview, start: int, end: int, depth: int):
    if depth > MAX_CHUNK_DEPTH:
        raise ThreeDSFormatError("3DS chunk nesting exceeds the safety limit")
    offset = start
    count = 0
    while offset < end:
        count += 1
        if count > MAX_SIBLING_CHUNKS:
            raise ThreeDSFormatError("3DS chunk list exceeds the safety limit")
        if end - offset < _CHUNK_HEADER.size:
            raise ThreeDSFormatError("3DS chunk header is truncated")
        chunk_id, length = _CHUNK_HEADER.unpack_from(data, offset)
        if length < _CHUNK_HEADER.size or length > end - offset:
            raise ThreeDSFormatError(f"3DS chunk 0x{chunk_id:04x} has an invalid length")
        chunk_start = offset + _CHUNK_HEADER.size
        chunk_end = offset + length
        yield chunk_id, chunk_start, chunk_end, depth
        offset = chunk_end
    if offset != end:
        raise ThreeDSFormatError("3DS chunks do not end at their parent boundary")


def _cstring(data: memoryview, start: int, end: int) -> tuple[str, int]:
    limit = min(end, start + 513)
    for offset in range(start, limit):
        if data[offset] == 0:
            raw_name = bytes(data[start:offset])
            name = raw_name.decode("cp1252", errors="replace").strip()
            if not name or len(name) > 512 or any(ord(char) < 32 for char in name):
                raise ThreeDSFormatError("3DS object name is empty or invalid")
            return name, offset + 1
    raise ThreeDSFormatError("3DS object name is not null-terminated within the size limit")


def _parse_vertices(data: memoryview, start: int, end: int) -> list[tuple[float, float, float]]:
    if end - start < 2:
        raise ThreeDSFormatError("3DS vertex list is truncated")
    count = struct.unpack_from("<H", data, start)[0]
    if count == 0 or count > MAX_3DS_VERTICES_PER_MESH or end - start != 2 + count * 12:
        raise ThreeDSFormatError("3DS vertex list has an invalid count or length")
    return [_finite_floats(data, start + 2 + index * 12, 3, "vertex") for index in range(count)]


def _parse_faces(data: memoryview, start: int, end: int, depth: int):
    if end - start < 2:
        raise ThreeDSFormatError("3DS face list is truncated")
    count = struct.unpack_from("<H", data, start)[0]
    if count == 0 or count > MAX_3DS_FACES_PER_MESH:
        raise ThreeDSFormatError("3DS face count is outside the supported range")
    face_data_end = start + 2 + count * 8
    if face_data_end > end:
        raise ThreeDSFormatError("3DS face records exceed their chunk")
    faces = []
    for index in range(count):
        a, b, c, _flags = struct.unpack_from("<4H", data, start + 2 + index * 8)
        if len({a, b, c}) != 3:
            raise ThreeDSFormatError("3DS face contains repeated vertex indices")
        faces.append((a, b, c))
    # Material groups and smoothing groups are nested chunks. Their metadata is
    # not yet represented in the standalone scene model, but bounds are checked.
    material_faces: dict[str, list[int]] = {}
    smoothing_groups = []
    other_ids = []
    for child_id, child_start, child_end, _child_depth in _chunks(data, face_data_end, end, depth + 1):
        if child_id == 0x4130:
            material_name, cursor = _cstring(data, child_start, child_end)
            if cursor + 2 > child_end:
                raise ThreeDSFormatError("3DS material face group is truncated")
            assigned_count = struct.unpack_from("<H", data, cursor)[0]
            cursor += 2
            if assigned_count > count or cursor + assigned_count * 2 != child_end:
                raise ThreeDSFormatError("3DS material face group has an invalid index count")
            indices = list(struct.unpack_from("<" + "H" * assigned_count, data, cursor)) if assigned_count else []
            if any(index >= count for index in indices) or len(set(indices)) != len(indices):
                raise ThreeDSFormatError("3DS material face group has duplicate or invalid face indices")
            material_faces[material_name] = indices
        elif child_id == 0x4150:
            if child_end - child_start != count * 4:
                raise ThreeDSFormatError("3DS smoothing-group data does not match the face count")
            smoothing_groups = list(struct.unpack_from("<" + "I" * count, data, child_start))
        else:
            other_ids.append(child_id)
    return faces, material_faces, smoothing_groups, other_ids


def _parse_material(data: memoryview, start: int, end: int, depth: int, warn) -> tuple[Material, str | None]:
    name = None
    color = (0.8, 0.8, 0.8, 1.0)
    diffuse_image = None
    for chunk_id, child_start, child_end, child_depth in _chunks(data, start, end, depth + 1):
        if chunk_id == 0xA000:
            name, _ = _cstring(data, child_start, child_end)
        elif chunk_id == 0xA020:
            for color_id, color_start, color_end, _ in _chunks(data, child_start, child_end, child_depth + 1):
                if color_id in (0x0010, 0x0013) and color_end - color_start == 12:
                    color = (*_finite_floats(data, color_start, 3, "diffuse material color"), 1.0)
                    break
                if color_id in (0x0011, 0x0012) and color_end - color_start == 3:
                    color = (*(value / 255.0 for value in data[color_start:color_end]), 1.0)
                    break
        elif chunk_id == 0xA050:
            # Material alpha semantics vary between 3DS implementations. Keep
            # the material opaque and report this unsupported property.
            warn("3DS material transparency is not represented by the current material model")
        elif chunk_id == 0xA200:
            for map_id, map_start, map_end, _ in _chunks(data, child_start, child_end, child_depth + 1):
                if map_id == 0xA300:
                    if diffuse_image is not None:
                        raise ThreeDSFormatError("3DS material has duplicate diffuse bitmap paths")
                    diffuse_image, _ = _cstring(data, map_start, map_end)
                else:
                    warn("3DS diffuse-map options beyond the bitmap path are not preserved")
        elif chunk_id in (0xA210, 0xA220, 0xA230, 0xA240, 0xA250, 0xA252):
            warn("3DS non-diffuse material texture maps are not imported")
    if name is None:
        raise ThreeDSFormatError("3DS material has no name")
    return Material(name=name, diffuse_color=color), diffuse_image


def _load_3ds_image(source: Path, relative_path: str, *, max_bytes: int):
    parsed = Path(relative_path)
    if parsed.is_absolute() or any(part in ("..", "") for part in parsed.parts):
        raise ThreeDSFormatError("3DS bitmap path is absolute or escapes the project folder")
    root = source.parent.resolve()
    image_path = (root / parsed).resolve()
    try:
        image_path.relative_to(root)
    except ValueError as exc:
        raise ThreeDSFormatError("3DS bitmap resolves outside the project folder") from exc
    if image_path.stat().st_size > max_bytes:
        raise ThreeDSFormatError("3DS bitmap exceeds the 256 MiB texture limit")
    with image_path.open("rb") as stream:
        payload = stream.read(max_bytes + 1)
    if not payload or len(payload) > max_bytes:
        raise ThreeDSFormatError("3DS bitmap is empty or exceeds the 256 MiB texture limit")
    media_type = mimetypes.guess_type(image_path.name)[0]
    if payload.startswith(b"\x89PNG\r\n\x1a\n"):
        media_type = "image/png"
    elif payload.startswith(b"\xff\xd8\xff"):
        media_type = "image/jpeg"
    elif payload.startswith(b"BM"):
        media_type = "image/bmp"
    if media_type not in {"image/png", "image/jpeg", "image/bmp", "image/tga", "image/x-tga"}:
        raise ThreeDSFormatError("3DS diffuse bitmap has an unsupported or unrecognized image type")
    return payload, "image/tga" if media_type == "image/x-tga" else media_type


def _parse_uvs(data: memoryview, start: int, end: int) -> list[tuple[float, float]]:
    if end - start < 2:
        raise ThreeDSFormatError("3DS UV list is truncated")
    count = struct.unpack_from("<H", data, start)[0]
    if count > MAX_3DS_VERTICES_PER_MESH or end - start != 2 + count * 8:
        raise ThreeDSFormatError("3DS UV list has an invalid count or length")
    return [_finite_floats(data, start + 2 + index * 8, 2, "UV coordinate") for index in range(count)]


def _parse_matrix(data: memoryview, start: int, end: int):
    if end - start != 48:
        raise ThreeDSFormatError("3DS local mesh matrix must contain twelve floats")
    return _finite_floats(data, start, 12, "local matrix")


def _build_mesh(vertices, faces, uvs, scale, matrix=None, material_face_names=None,
                materials_by_name=None, smoothing_groups=None):
    if not vertices or not faces:
        raise ThreeDSFormatError("3DS mesh must contain vertices and faces")
    transformed = []
    for point in vertices:
        if matrix is None:
            output = tuple(scale * value for value in point)
        else:
            x, y, z = point
            output = tuple(scale * value for value in (
                x * matrix[0] + y * matrix[3] + z * matrix[6] + matrix[9],
                x * matrix[1] + y * matrix[4] + z * matrix[7] + matrix[10],
                x * matrix[2] + y * matrix[5] + z * matrix[8] + matrix[11],
            ))
        transformed.append(output)
    for point in transformed:
        if any(not math.isfinite(value) for value in point):
            raise ThreeDSFormatError("3DS scale produced a non-finite vertex")
    if any(any(vertex >= len(transformed) for vertex in face) for face in faces):
        raise ThreeDSFormatError("3DS face refers to a missing vertex")
    uv_maps = {}
    active_uv = None
    if uvs:
        if len(uvs) == len(vertices):
            uv_maps["UVMap"] = [[uvs[index] for index in face] for face in faces]
            active_uv = "UVMap"
        else:
            raise ThreeDSFormatError("3DS UV count does not match the mesh vertex count")
    mesh = MeshData(transformed, faces, uv_maps, active_uv)
    if material_face_names:
        assignments: list[str | None] = [None] * len(faces)
        for material_name, face_indexes in material_face_names.items():
            material = (materials_by_name or {}).get(material_name)
            if material is None:
                continue
            for face_index in face_indexes:
                if assignments[face_index] is not None:
                    raise ThreeDSFormatError("3DS face is assigned to more than one material group")
                assignments[face_index] = material.id
        if any(value is not None for value in assignments):
            mesh.face_material_ids = assignments
    if smoothing_groups:
        # The current MeshData model has no smoothing-group field. Preserve the
        # fact in an explicit import warning rather than silently claiming it.
        pass
    try:
        mesh.validate()
    except SceneError as exc:
        raise ThreeDSFormatError(f"3DS mesh is invalid: {exc}") from exc
    return mesh


def import_3ds(path: str | os.PathLike[str], scene: Scene, *, scale: float = 1.0) -> ThreeDSImportResult:
    """Import 3DS triangle meshes, applying the file mesh matrix and requested scale."""
    if isinstance(scale, bool) or not isinstance(scale, (int, float)) or not math.isfinite(scale) or scale <= 0:
        raise ThreeDSFormatError("Import scale must be a positive finite number")
    source = Path(path).expanduser()
    try:
        size = source.stat().st_size
        if size > MAX_3DS_BYTES:
            raise ThreeDSFormatError("3DS file exceeds the 256 MiB import limit")
        raw = source.read_bytes()
    except ThreeDSFormatError:
        raise
    except OSError as exc:
        raise ThreeDSFormatError(f"Could not read 3DS file: {exc}") from exc
    if len(raw) < _CHUNK_HEADER.size or len(raw) != size:
        raise ThreeDSFormatError("3DS file is truncated or empty")
    data = memoryview(raw)
    root_id, root_length = _CHUNK_HEADER.unpack_from(data, 0)
    if root_id != 0x4D4D or root_length != len(data):
        raise ThreeDSFormatError("File does not contain one complete 3DS main chunk")

    prepared: list[tuple[str, MeshData]] = []
    warnings: set[str] = set()
    materials_by_name: dict[str, Material] = {}
    assets: dict[str, bytes] = {}
    media_types: dict[str, str] = {}
    total_texture_bytes = 0
    master_scale = 1.0
    total_vertices = 0
    total_faces = 0
    object_count = 0

    def warn(message: str) -> None:
        if len(warnings) < 256:
            warnings.add(message)

    def parse_mesh(name, chunk_start, chunk_end, depth):
        nonlocal total_vertices, total_faces
        vertices = faces = uvs = matrix = None
        material_face_names = {}
        smoothing_groups = []
        for chunk_id, start, end, child_depth in _chunks(data, chunk_start, chunk_end, depth + 1):
            if chunk_id == 0x4110:
                if vertices is not None:
                    raise ThreeDSFormatError(f"3DS object {name!r} has duplicate vertex lists")
                vertices = _parse_vertices(data, start, end)
            elif chunk_id == 0x4120:
                if faces is not None:
                    raise ThreeDSFormatError(f"3DS object {name!r} has duplicate face lists")
                faces, material_face_names, smoothing_groups, face_metadata = _parse_faces(data, start, end, child_depth)
                if smoothing_groups:
                    warn("3DS smoothing groups are read but not represented by Aurora's current mesh shading model")
                if face_metadata:
                    warn("Unrecognized 3DS face metadata is not imported")
            elif chunk_id == 0x4140:
                if uvs is not None:
                    raise ThreeDSFormatError(f"3DS object {name!r} has duplicate UV lists")
                uvs = _parse_uvs(data, start, end)
            elif chunk_id == 0x4160:
                if matrix is not None:
                    raise ThreeDSFormatError(f"3DS object {name!r} has duplicate local matrices")
                matrix = _parse_matrix(data, start, end)
            else:
                warn(f"3DS mesh subchunk 0x{chunk_id:04x} is not imported")
        if vertices is not None and faces is not None:
            total_vertices += len(vertices)
            total_faces += len(faces)
            if total_vertices > MAX_3DS_TOTAL_VERTICES or total_faces > MAX_3DS_TOTAL_FACES:
                raise ThreeDSFormatError("3DS aggregate mesh content exceeds the safety limit")
            if material_face_names:
                missing = sorted(set(material_face_names) - set(materials_by_name))
                if missing:
                    warn("Some 3DS face material groups reference missing material definitions")
            if matrix is not None:
                warn("3DS local mesh matrix was applied to vertices; its separate pivot representation is not retained")
            prepared.append((name, _build_mesh(vertices, faces, uvs or [], scale * master_scale,
                                                matrix, material_face_names, materials_by_name,
                                                smoothing_groups)))
        elif vertices is not None or faces is not None:
            raise ThreeDSFormatError(f"3DS object {name!r} has an incomplete triangle mesh")

    def parse_object(start, end, depth):
        nonlocal object_count
        object_count += 1
        if object_count > MAX_3DS_OBJECTS:
            raise ThreeDSFormatError("3DS file contains too many objects")
        name, children_start = _cstring(data, start, end)
        found_mesh = False
        for chunk_id, child_start, child_end, child_depth in _chunks(data, children_start, end, depth + 1):
            if chunk_id == 0x4100:
                parse_mesh(name, child_start, child_end, child_depth)
                found_mesh = True
            else:
                warn(f"3DS object {name!r} contains unsupported chunk 0x{chunk_id:04x}")
        if not found_mesh:
            warn(f"3DS non-mesh object {name!r} was skipped")

    def parse_editor(start, end, depth):
        nonlocal master_scale, total_texture_bytes
        editor_chunks = list(_chunks(data, start, end, depth + 1))
        for chunk_id, child_start, child_end, child_depth in editor_chunks:
            if chunk_id != 0x0100:
                if chunk_id == 0xAFFF:
                    material, image_path = _parse_material(data, child_start, child_end, child_depth, warn)
                    if material.name in materials_by_name:
                        raise ThreeDSFormatError(f"3DS file has duplicate material name {material.name!r}")
                    if image_path:
                        payload, media_type = _load_3ds_image(source, image_path,
                                                             max_bytes=MAX_3DS_TEXTURE_BYTES - total_texture_bytes)
                        total_texture_bytes += len(payload)
                        if total_texture_bytes > MAX_3DS_TEXTURE_BYTES:
                            raise ThreeDSFormatError("3DS diffuse images exceed the 256 MiB combined texture limit")
                        asset_id = f"sha256:{hashlib.sha256(payload).hexdigest()}"
                        assets.setdefault(asset_id, payload)
                        media_types[asset_id] = media_type
                        material.texture_maps["diffuse"] = asset_id
                    materials_by_name[material.name] = material
                continue
            if child_end - child_start != 4:
                raise ThreeDSFormatError("3DS master scale chunk is malformed")
            master_scale = _finite_floats(data, child_start, 1, "master scale")[0]
            if master_scale <= 0.0:
                raise ThreeDSFormatError("3DS master scale must be positive")
        for chunk_id, child_start, child_end, child_depth in editor_chunks:
            if chunk_id == 0x4000:
                parse_object(child_start, child_end, child_depth)
            elif chunk_id == 0x0100:
                continue
            elif chunk_id == 0xAFFF:
                continue
            else:
                warn(f"3DS editor chunk 0x{chunk_id:04x} is not imported")

    for chunk_id, start, end, depth in _chunks(data, _CHUNK_HEADER.size, len(data), 1):
        if chunk_id == 0x3D3D:
            parse_editor(start, end, depth)
        elif chunk_id == 0xB000:
            warn("3DS keyframer animation data is not imported")
        else:
            warn(f"3DS main chunk 0x{chunk_id:04x} is not imported")
    if not prepared:
        raise ThreeDSFormatError("3DS file contains no supported triangle meshes")
    try:
        candidate = Scene.from_dict(scene.to_dict())
        used_material_ids = {material_id for _, mesh in prepared for material_id in mesh.face_material_ids
                             if material_id is not None}
        for material in materials_by_name.values():
            if material.id in used_material_ids:
                candidate.add_material(material)
        ids = tuple(candidate.add_mesh(name, mesh).id for name, mesh in prepared)
        candidate.validate()
    except SceneError as exc:
        raise ThreeDSFormatError(f"Could not add imported 3DS geometry: {exc}") from exc
    for material_id in used_material_ids:
        scene.materials[material_id] = candidate.materials[material_id]
    for object_id in ids:
        scene.objects[object_id] = candidate.objects[object_id]
    warnings.add("3DS keyframe animation, separate pivots, smoothing-group shading, transparency, and non-diffuse maps are not represented.")
    return ThreeDSImportResult(ids, tuple(sorted(warnings)), assets, media_types)
