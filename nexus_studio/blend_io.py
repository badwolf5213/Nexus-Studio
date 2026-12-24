# SPDX-License-Identifier: GPL-2.0-or-later
"""Bounded, read-only polygon mesh import from Blender project files.

This imports stored mesh datablocks and object transforms. It does not run
Blender, evaluate modifiers, load external libraries, or execute embedded
scripts. See ``_vendor`` for the upstream SDNA reader attribution.
"""

from __future__ import annotations

from dataclasses import dataclass
import gzip
import hashlib
import math
import mimetypes
import os
from pathlib import Path
import re
import struct
import tempfile
from typing import BinaryIO

from .scene import Material, MeshData, Scene, SceneError
from .smoothing import groups_from_edges
from ._vendor import blendfile


MAX_BLEND_FILE_BYTES = 1024 * 1024 * 1024
MAX_BLEND_BLOCKS = 2_000_000
MAX_BLEND_OBJECTS = 100_000
MAX_BLEND_VERTICES = 2_000_000
MAX_BLEND_FACES = 2_000_000
MAX_BLEND_LOOPS = 12_000_000
MAX_NAME_BYTES = 512
MAX_BLEND_IMAGE_BYTES = 128 * 1024 * 1024
MAX_BLEND_TOTAL_IMAGE_BYTES = 256 * 1024 * 1024
ZSTD_MAGIC = b"\x28\xb5\x2f\xfd"
GZIP_MAGIC = b"\x1f\x8b"


class BlendImportError(ValueError):
    """A .blend file is malformed, exceeds limits, or has unsupported geometry."""


@dataclass(frozen=True)
class BlendImportResult:
    object_ids: tuple[str, ...]
    warnings: tuple[str, ...]
    assets: dict[str, bytes] | None = None
    media_types: dict[str, str] | None = None


def _bounded_payload(path: Path, limit: int) -> tuple[BinaryIO, bool]:
    """Return a seekable file handle, spooling compressed data under a hard cap."""
    source = path.open("rb")
    magic = source.read(4)
    source.seek(0)
    if not (magic.startswith(GZIP_MAGIC) or magic == ZSTD_MAGIC):
        if source.seek(0, os.SEEK_END) > limit:
            source.close()
            raise BlendImportError(".blend file exceeds the 1 GiB input limit")
        source.seek(0)
        return source, False

    source.close()
    if path.stat().st_size > limit:
        raise BlendImportError("Compressed .blend file exceeds the 1 GiB input limit")
    compressed = None
    if magic.startswith(GZIP_MAGIC):
        decompressor = gzip.open(path, "rb")
    else:
        try:
            import zstandard
        except ImportError as exc:
            raise BlendImportError(
                "This .blend file uses Zstandard compression, which needs the optional zstandard decoder. "
                "Install the pinned standalone "
                "dependencies from requirements-standalone-ui.txt to import it; Blender is "
                "never launched as a fallback."
            ) from exc
        compressed = path.open("rb")
        decompressor = zstandard.ZstdDecompressor().stream_reader(compressed)

    temporary = tempfile.TemporaryFile(mode="w+b")
    total = 0
    try:
        while chunk := decompressor.read(1024 * 1024):
            total += len(chunk)
            if total > limit:
                raise BlendImportError("Decompressed .blend file exceeds the 1 GiB safety limit")
            temporary.write(chunk)
        temporary.seek(0)
        return temporary, True
    except Exception:
        temporary.close()
        raise
    finally:
        decompressor.close()
        if compressed is not None:
            compressed.close()


def _validate_blocks(handle: BinaryIO) -> None:
    """Preflight block boundaries and count before the vendored SDNA parser runs."""
    handle.seek(0, os.SEEK_END)
    file_size = handle.tell()
    handle.seek(0)
    header = handle.read(12)
    if len(header) != 12 or not header.startswith(b"BLENDER"):
        raise BlendImportError("Unsupported .blend header; expected a classic Blender file")
    pointer_tag, endian_tag = header[7:8], header[8:9]
    if pointer_tag not in (b"-", b"_") or endian_tag not in (b"v", b"V"):
        raise BlendImportError("This .blend header version is not supported by the standalone mesh reader")
    endian = "<" if endian_tag == b"v" else ">"
    block_header = struct.Struct(endian + ("4sIQII" if pointer_tag == b"-" else "4sIIII"))
    offset = 12
    has_dna = False
    dna_location = None
    count = 0
    found_end = False
    while offset + block_header.size <= file_size:
        handle.seek(offset)
        raw = handle.read(block_header.size)
        code, size, _address, _sdna, block_count = block_header.unpack(raw)
        code = code.partition(b"\0")[0]
        offset += block_header.size
        count += 1
        if count > MAX_BLEND_BLOCKS:
            raise BlendImportError(".blend file exceeds the 2,000,000 data-block limit")
        if size > file_size - offset:
            raise BlendImportError(".blend block extends beyond the file boundary")
        if code == b"DNA1":
            has_dna = True
            if size > 64 * 1024 * 1024:
                raise BlendImportError(".blend SDNA schema exceeds the 64 MiB safety limit")
            dna_location = (offset, size)
        if code == b"ENDB":
            if size:
                raise BlendImportError("Invalid non-empty .blend ENDB block")
            found_end = True
            break
        if block_count > MAX_BLEND_VERTICES + MAX_BLEND_FACES + MAX_BLEND_OBJECTS:
            raise BlendImportError(".blend block declares an excessive element count")
        offset += size
    if not found_end or not has_dna:
        raise BlendImportError(".blend file is truncated or missing its DNA schema/end marker")
    assert dna_location is not None
    _validate_dna(handle, *dna_location, pointer_size=8 if pointer_tag == b"-" else 4, endian=endian)
    handle.seek(0)


def _validate_dna(handle: BinaryIO, offset: int, size: int, *, pointer_size: int, endian: str) -> None:
    """Bound SDNA counts and indices before passing the schema to the upstream reader."""
    handle.seek(offset)
    data = handle.read(size)
    cursor = 0

    def take(count: int) -> bytes:
        nonlocal cursor
        if count < 0 or cursor + count > len(data):
            raise BlendImportError("Truncated or malformed .blend SDNA schema")
        result = data[cursor:cursor + count]
        cursor += count
        return result

    def expect(marker: bytes) -> None:
        if take(len(marker)) != marker:
            raise BlendImportError(f".blend SDNA schema is missing {marker.decode('ascii')} marker")

    def uint() -> int:
        return struct.unpack(endian + "I", take(4))[0]

    def ushort() -> int:
        return struct.unpack(endian + "H", take(2))[0]

    def align4() -> None:
        take((-cursor) & 3)

    def strings(count: int) -> list[bytes]:
        if count < 1 or count > 100_000:
            raise BlendImportError(".blend SDNA declares an unsafe string count")
        result = []
        for _ in range(count):
            end = data.find(b"\0", cursor)
            if end < cursor or end - cursor > 4096:
                raise BlendImportError(".blend SDNA contains a missing or oversized name")
            result.append(take(end - cursor + 1)[:-1])
        return result

    expect(b"SDNA")
    expect(b"NAME")
    names = strings(uint())
    align4()
    expect(b"TYPE")
    types = strings(uint())
    align4()
    expect(b"TLEN")
    type_sizes = [ushort() for _ in types]
    align4()
    expect(b"STRC")
    struct_count = uint()
    if struct_count < 1 or struct_count > 100_000:
        raise BlendImportError(".blend SDNA declares an unsafe structure count")
    field_total = 0
    for _ in range(struct_count):
        type_index, fields = struct.unpack(endian + "HH", take(4))
        if type_index >= len(types):
            raise BlendImportError(".blend SDNA structure references an invalid type")
        field_total += fields
        if field_total > 1_000_000:
            raise BlendImportError(".blend SDNA declares too many structure fields")
        for _field in range(fields):
            field_type, field_name = struct.unpack(endian + "HH", take(4))
            if field_type >= len(types) or field_name >= len(names):
                raise BlendImportError(".blend SDNA field references an invalid type or name")
            # Reject impossible offsets before the vendored reader calculates them.
            field_label = names[field_name]
            arrays = [int(value) for value in re.findall(rb"\[([0-9]+)\]", field_label)]
            multiplier = math.prod(arrays) if arrays else 1
            is_pointer = field_label.startswith((b"*", b"(*"))
            field_bytes = (pointer_size if is_pointer else type_sizes[field_type]) * multiplier
            if field_bytes > type_sizes[type_index]:
                raise BlendImportError(".blend SDNA field exceeds its declared structure size")
    if cursor > len(data):
        raise BlendImportError(".blend SDNA schema is truncated")


def _pointer(block, path: tuple[bytes, ...]) -> int:
    try:
        result = block.get(path, default=0)
    except (KeyError, ValueError, AssertionError, IndexError) as exc:
        raise BlendImportError(f"Missing or invalid .blend field {path!r}") from exc
    if not isinstance(result, int) or result < 0:
        raise BlendImportError(f"Invalid .blend pointer in field {path!r}")
    return result


def _data_block(file, address: int, label: str):
    if not address:
        return None
    data = file.find_block_from_offset(address)
    if data is None or data.size < 0 or data.size > MAX_BLEND_FILE_BYTES:
        raise BlendImportError(f"Invalid .blend data pointer for {label}")
    return data


def _array(block, name: bytes, count: int) -> list[float]:
    try:
        values = block.get(name)
    except (KeyError, ValueError, AssertionError, IndexError, struct.error) as exc:
        raise BlendImportError(f"Malformed .blend array {name.decode('ascii', 'replace')}") from exc
    if not isinstance(values, (list, tuple)) or len(values) != count:
        raise BlendImportError(f"Unexpected .blend array size for {name.decode('ascii', 'replace')}")
    if any(not isinstance(value, (int, float)) or not math.isfinite(value) for value in values):
        raise BlendImportError(".blend geometry contains a non-finite value")
    return [float(value) for value in values]


def _custom_layer(file, mesh, custom_data_name: bytes, layer_name: str):
    pointer = _pointer(mesh, (custom_data_name, b"layers"))
    layers = _data_block(file, pointer, custom_data_name.decode("ascii"))
    if layers is None:
        return None
    if layers.count < 0 or layers.count > 4096:
        raise BlendImportError(".blend mesh has an unsafe custom-data layer count")
    for index in range(layers.count):
        try:
            name = layers.get((b"name",), base_index=index)
            data_pointer = layers.get((b"data",), base_index=index)
        except (KeyError, ValueError, AssertionError, IndexError) as exc:
            raise BlendImportError("Malformed .blend custom-data layer") from exc
        if name == layer_name:
            return _data_block(file, data_pointer, layer_name)
    return None


def _read_mesh(file, mesh_block) -> MeshData:
    vertex_count = mesh_block.get((b"totvert",), default=0)
    loop_count = mesh_block.get((b"totloop",), default=0)
    face_count = mesh_block.get((b"totpoly",), default=0)
    if any(type(value) is not int or value < 0 for value in (vertex_count, loop_count, face_count)):
        raise BlendImportError(".blend mesh has invalid geometry counts")
    if vertex_count > MAX_BLEND_VERTICES or face_count > MAX_BLEND_FACES or loop_count > MAX_BLEND_LOOPS:
        raise BlendImportError(".blend mesh exceeds standalone import geometry limits")
    if not vertex_count or not face_count or loop_count < face_count * 3:
        raise BlendImportError(".blend mesh has no polygon geometry or invalid loop counts")

    # Blender 2.6–2.7 and early 2.8 files serialize these arrays directly.
    # Newer files keep the arrays in CustomData and use poly_offset_indices.
    legacy_fields = (b"mvert", b"mloop", b"mpoly")
    if all(field in mesh_block.dna_type.field_from_name for field in legacy_fields):
        legacy_addresses = [_pointer(mesh_block, (field,)) for field in legacy_fields]
        if all(legacy_addresses):
            return _read_legacy_mesh(file, mesh_block, vertex_count, loop_count, face_count, legacy_addresses)

    # Blender 3.x+ stores mesh elements in CustomData layers. The named
    # position, .corner_vert, and optional UV layers are stable serialized data.
    positions = _custom_layer(file, mesh_block, b"vdata", "position")
    corner_vertices = _custom_layer(file, mesh_block, b"ldata", ".corner_vert")
    offsets_address = _pointer(mesh_block, (b"poly_offset_indices",))
    offsets_block = _data_block(file, offsets_address, "polygon offsets")
    if positions is None or corner_vertices is None or offsets_block is None:
        raise BlendImportError(".blend mesh is missing required position, corner, or polygon data")
    if positions.count != vertex_count or corner_vertices.count != loop_count:
        raise BlendImportError(".blend custom-data layer sizes do not match mesh counts")
    if offsets_block.size != (face_count + 1) * 4:
        raise BlendImportError(".blend polygon-offset data has an unexpected size")

    # Read per-element fields directly; the reader's array path handles fixed
    # C arrays, while CustomData vec3f elements are separate structs.
    vertices = []
    for index in range(vertex_count):
        try:
            point = tuple(positions.get((axis,), base_index=index) for axis in (b"x", b"y", b"z"))
        except (KeyError, ValueError, AssertionError, IndexError) as exc:
            raise BlendImportError("Unsupported .blend position layer layout") from exc
        if any(not isinstance(value, (int, float)) or not math.isfinite(value) for value in point):
            raise BlendImportError(".blend geometry contains a non-finite vertex")
        vertices.append(tuple(float(value) for value in point))

    old_position = file.handle.tell()
    try:
        file.handle.seek(offsets_block.file_offset)
        offsets_bytes = file.handle.read(offsets_block.size)
    finally:
        file.handle.seek(old_position)
    offsets = struct.unpack(reader_endian(file) + "i" * (face_count + 1), offsets_bytes)
    if offsets[0] != 0 or offsets[-1] != loop_count or any(a > b for a, b in zip(offsets, offsets[1:])):
        raise BlendImportError(".blend polygon offsets are inconsistent")
    indices = [corner_vertices.get((b"i",), base_index=index) for index in range(loop_count)]
    faces = []
    for index in range(face_count):
        face = tuple(indices[offsets[index]:offsets[index + 1]])
        if len(face) < 3 or any(type(vertex) is not int or not 0 <= vertex < vertex_count for vertex in face):
            raise BlendImportError(f".blend polygon {index} has invalid vertex indices")
        faces.append(face)

    mesh = MeshData(vertices, faces)
    uv_layers = _uv_layers(file, mesh_block)
    for uv_data, uv_name in uv_layers:
        if uv_data.count != loop_count:
            raise BlendImportError(".blend UV layer size does not match mesh loops")
        loop_uvs = []
        for index in range(loop_count):
            try:
                if b"uv" in uv_data.dna_type.field_from_name:
                    uv = uv_data.get((b"uv",), base_index=index)
                else:
                    uv = (uv_data.get((b"x",), base_index=index), uv_data.get((b"y",), base_index=index))
            except (KeyError, ValueError, AssertionError, IndexError) as exc:
                raise BlendImportError("Unsupported .blend UV layer layout") from exc
            if (not isinstance(uv, (tuple, list)) or len(uv) < 2
                    or any(isinstance(value, bool) or not isinstance(value, (int, float))
                           or not math.isfinite(value) for value in uv[:2])):
                raise BlendImportError(".blend UV layer contains a non-finite coordinate")
            loop_uvs.append((float(uv[0]), float(uv[1])))
        mesh.uv_maps[uv_name] = [loop_uvs[offsets[i]:offsets[i + 1]] for i in range(face_count)]
    if uv_layers:
        mesh.active_uv_map = uv_layers[0][1]
    try:
        mesh.validate()
    except SceneError as exc:
        raise BlendImportError(f"Imported .blend mesh is invalid: {exc}") from exc
    return mesh


def _read_legacy_mesh(file, mesh_block, vertex_count: int, loop_count: int, face_count: int, addresses) -> MeshData:
    vertex_block, loop_block, polygon_block = (
        _data_block(file, address, label)
        for address, label in zip(addresses, ("legacy vertices", "legacy loops", "legacy polygons"))
    )
    if vertex_block is None or loop_block is None or polygon_block is None:
        raise BlendImportError("Legacy .blend mesh is missing a required geometry array")
    if vertex_block.count != vertex_count or loop_block.count != loop_count or polygon_block.count != face_count:
        raise BlendImportError("Legacy .blend mesh arrays do not match declared geometry counts")
    vertices = []
    for index in range(vertex_count):
        try:
            point = vertex_block.get((b"co",), base_index=index)
        except (KeyError, ValueError, AssertionError, IndexError) as exc:
            raise BlendImportError("Unsupported legacy .blend vertex layout") from exc
        if not isinstance(point, (tuple, list)) or len(point) != 3 or any(
            not isinstance(value, (int, float)) or not math.isfinite(value) for value in point
        ):
            raise BlendImportError("Legacy .blend mesh contains an invalid vertex")
        vertices.append(tuple(float(value) for value in point))

    loop_vertices = []
    for index in range(loop_count):
        try:
            vertex_index = loop_block.get((b"v",), base_index=index)
        except (KeyError, ValueError, AssertionError, IndexError) as exc:
            raise BlendImportError("Unsupported legacy .blend loop layout") from exc
        if type(vertex_index) is not int or not 0 <= vertex_index < vertex_count:
            raise BlendImportError("Legacy .blend loop references an invalid vertex")
        loop_vertices.append(vertex_index)

    faces = []
    loop_ranges = []
    expected_start = 0
    for index in range(face_count):
        try:
            start = polygon_block.get((b"loopstart",), base_index=index)
            count = polygon_block.get((b"totloop",), base_index=index)
        except (KeyError, ValueError, AssertionError, IndexError) as exc:
            raise BlendImportError("Unsupported legacy .blend polygon layout") from exc
        if type(start) is not int or type(count) is not int or start != expected_start or count < 3 or start + count > loop_count:
            raise BlendImportError(f"Legacy .blend polygon {index} has invalid loop offsets")
        faces.append(tuple(loop_vertices[start:start + count]))
        loop_ranges.append((start, count))
        expected_start += count
    if expected_start != loop_count:
        raise BlendImportError("Legacy .blend polygons do not cover the declared loop array")

    mesh = MeshData(vertices, faces)
    uv_pointer = _pointer(mesh_block, (b"mloopuv",)) if b"mloopuv" in mesh_block.dna_type.field_from_name else 0
    uv_block = _data_block(file, uv_pointer, "legacy loop UVs")
    if uv_block is not None:
        if uv_block.count != loop_count:
            raise BlendImportError("Legacy .blend UV array does not match the loop count")
        loop_uvs = []
        for index in range(loop_count):
            try:
                uv = uv_block.get((b"uv",), base_index=index)
            except (KeyError, ValueError, AssertionError, IndexError) as exc:
                raise BlendImportError("Unsupported legacy .blend UV layout") from exc
            if not isinstance(uv, (tuple, list)) or len(uv) < 2 or any(
                not isinstance(value, (int, float)) or not math.isfinite(value) for value in uv[:2]
            ):
                raise BlendImportError("Legacy .blend UV layer contains an invalid coordinate")
            loop_uvs.append((float(uv[0]), float(uv[1])))
        mesh.uv_maps["UVMap"] = [loop_uvs[start:start + count] for start, count in loop_ranges]
        mesh.active_uv_map = "UVMap"
    # Blender 2.8-era files can keep legacy geometry arrays while storing UVs
    # in CustomData. Prefer those named layers and retain every supported map.
    custom_uv_layers = _uv_layers(file, mesh_block)
    for layer, name in custom_uv_layers:
        if layer.count != loop_count:
            raise BlendImportError(".blend UV layer size does not match legacy mesh loops")
        loop_uvs = []
        for index in range(loop_count):
            try:
                uv = (layer.get((b"uv",), base_index=index) if b"uv" in layer.dna_type.field_from_name
                      else (layer.get((b"x",), base_index=index), layer.get((b"y",), base_index=index)))
            except (KeyError, ValueError, AssertionError, IndexError) as exc:
                raise BlendImportError("Unsupported legacy .blend UV layer layout") from exc
            if (not isinstance(uv, (tuple, list)) or len(uv) < 2
                    or any(isinstance(value, bool) or not isinstance(value, (int, float))
                           or not math.isfinite(value) for value in uv[:2])):
                raise BlendImportError("Legacy .blend UV layer contains a non-finite coordinate")
            loop_uvs.append((float(uv[0]), float(uv[1])))
        mesh.uv_maps[name] = [loop_uvs[start:start + count] for start, count in loop_ranges]
    if custom_uv_layers and not mesh.uv_maps:
        mesh.active_uv_map = custom_uv_layers[0][1]
    try:
        mesh.validate()
    except SceneError as exc:
        raise BlendImportError(f"Imported legacy .blend mesh is invalid: {exc}") from exc
    return mesh


def reader_endian(file) -> str:
    return file.header.endian_str.decode("ascii")


def _uv_layers(file, mesh):
    pointer = _pointer(mesh, (b"ldata", b"layers"))
    layers = _data_block(file, pointer, "loop custom data")
    if layers is None:
        return []
    if layers.count < 0 or layers.count > 4096:
        raise BlendImportError(".blend mesh has an unsafe custom-data layer count")
    result = []
    names = set()
    for index in range(layers.count):
        try:
            layer_type = layers.get((b"type",), base_index=index)
            name = layers.get((b"name",), base_index=index)
            data_pointer = layers.get((b"data",), base_index=index)
        except (KeyError, ValueError, AssertionError, IndexError) as exc:
            raise BlendImportError("Malformed .blend UV layer metadata") from exc
        # Blender's legacy MLoopUV custom-data layer used type 16; newer
        # versions serialize UVs as generic float2 layers (type 49).
        if layer_type in (16, 49):
            if not isinstance(name, str) or not name or len(name) > MAX_NAME_BYTES:
                raise BlendImportError(".blend UV layer has an invalid name")
            if name in names:
                raise BlendImportError(".blend mesh has duplicate UV layer names")
            data = _data_block(file, data_pointer, name)
            if data is None:
                raise BlendImportError(f".blend UV layer {name!r} has no coordinate data")
            result.append((data, name))
            names.add(name)
    return result


def _material_pointer_array(file, address: int, count: int, label: str) -> list[int]:
    """Read a bounded Blender ID-pointer array (the SDNA type is not reliable here)."""
    if count < 0 or count > 4096:
        raise BlendImportError(f".blend {label} count exceeds the safe limit")
    if not count:
        return []
    block = _data_block(file, address, label)
    pointer_size = file.header.pointer_size
    expected = count * pointer_size
    if block is None or block.size != expected:
        raise BlendImportError(f".blend {label} array has an invalid size")
    old_position = file.handle.tell()
    try:
        file.handle.seek(block.file_offset)
        payload = file.handle.read(expected)
    finally:
        file.handle.seek(old_position)
    if len(payload) != expected:
        raise BlendImportError(f".blend {label} array is truncated")
    byte_order = "<" if file.header.is_little_endian else ">"
    return list(struct.unpack(byte_order + ("I" if pointer_size == 4 else "Q") * count, payload))


def _iter_blend_list(file, first: int, label: str, *, limit: int = 100_000):
    pointer = first
    visited = set()
    while pointer:
        if pointer in visited or len(visited) >= limit:
            raise BlendImportError(f".blend {label} list contains a cycle or exceeds its safety limit")
        visited.add(pointer)
        block = _data_block(file, pointer, label)
        if block is None:
            raise BlendImportError(f".blend {label} list references missing data")
        yield block
        pointer = _pointer(block, (b"next",))


def _blend_image_payload(file, source: Path, image) -> tuple[bytes, str]:
    """Read one packed image or a safe image path beside the selected .blend."""
    packed_pointer = _pointer(image, (b"packedfile",))
    image_name = image.get((b"name",), default="")
    if not isinstance(image_name, str):
        image_name = ""
    if packed_pointer:
        packed = _data_block(file, packed_pointer, "packed image")
        if packed is None:
            raise BlendImportError(".blend image references missing packed data")
        size = packed.get((b"size",), default=0)
        data_pointer = _pointer(packed, (b"data",))
        data = _data_block(file, data_pointer, "packed image bytes")
        if type(size) is not int or size <= 0 or size > MAX_BLEND_IMAGE_BYTES or data is None or data.size < size:
            raise BlendImportError(".blend packed image is empty, truncated, or exceeds the 128 MiB limit")
        old_position = file.handle.tell()
        try:
            file.handle.seek(data.file_offset)
            payload = file.handle.read(size)
        finally:
            file.handle.seek(old_position)
        if len(payload) != size:
            raise BlendImportError(".blend packed image data is truncated")
        candidate_name = image_name
    else:
        normalized = image_name.replace("\\", "/")
        if normalized.startswith("//"):
            normalized = normalized[2:]
        relative = Path(normalized)
        if (not normalized or relative.is_absolute()
                or any(part in {"", ".", ".."} for part in relative.parts)):
            raise BlendImportError(".blend image is external and its path is not safely relative to the selected file")
        root = source.parent.resolve()
        image_path = (root / relative).resolve(strict=True)
        try:
            image_path.relative_to(root)
        except ValueError as exc:
            raise BlendImportError(".blend image path resolves outside the selected file folder") from exc
        size = image_path.stat().st_size
        if size <= 0 or size > MAX_BLEND_IMAGE_BYTES:
            raise BlendImportError(".blend external image is empty or exceeds the 128 MiB limit")
        with image_path.open("rb") as stream:
            payload = stream.read(MAX_BLEND_IMAGE_BYTES + 1)
        if len(payload) != size:
            raise BlendImportError(".blend external image changed while it was being read")
        candidate_name = image_path.name
    if payload.startswith(b"\x89PNG\r\n\x1a\n"):
        media_type = "image/png"
    elif payload.startswith(b"\xff\xd8\xff"):
        media_type = "image/jpeg"
    elif payload.startswith(b"BM"):
        media_type = "image/bmp"
    else:
        media_type = mimetypes.guess_type(candidate_name)[0]
    if media_type == "image/x-tga":
        media_type = "image/tga"
    if media_type not in {"image/png", "image/jpeg", "image/bmp", "image/tiff", "image/tga"}:
        raise BlendImportError(".blend image format is unsupported or could not be identified")
    return payload, media_type


def _read_blend_node_maps(file, source: Path, material_block, warnings: list[str],
                          image_cache: dict[int, tuple[str, str]], assets: dict[str, bytes],
                          media_types: dict[str, str], total_image_bytes: list[int]) -> dict[str, str]:
    tree_pointer = _pointer(material_block, (b"nodetree",))
    if not tree_pointer:
        return {}
    tree = _data_block(file, tree_pointer, "material node tree")
    if tree is None:
        raise BlendImportError(".blend material references a missing shader node tree")
    node_first = _pointer(tree, (b"nodes", b"first"))
    nodes = {node.addr_old: node for node in _iter_blend_list(file, node_first, "shader node", limit=4096)}
    links = list(_iter_blend_list(file, _pointer(tree, (b"links", b"first")), "shader link", limit=16384))
    node_kind = {address: node.get((b"idname",), default="") for address, node in nodes.items()}

    def sock_name(address):
        sock = _data_block(file, address, "shader socket")
        name = sock.get((b"name",), default="") if sock is not None else ""
        return name if isinstance(name, str) else ""

    routes: dict[int, set[str]] = {}
    for link in links:
        source_node = _pointer(link, (b"fromnode",))
        target_node = _pointer(link, (b"tonode",))
        if source_node not in nodes or target_node not in nodes:
            raise BlendImportError(".blend shader link references a node outside its material tree")
        source_socket = sock_name(_pointer(link, (b"fromsock",)))
        target_socket = sock_name(_pointer(link, (b"tosock",)))
        target_kind = node_kind[target_node]
        if target_kind == "ShaderNodeBsdfPrincipled":
            normalized = target_socket.casefold()
            role = ("diffuse" if normalized == "base color" else
                    "alpha" if normalized == "alpha" else
                    "specular" if normalized in {"specular", "specular ior level"} else None)
            if role:
                routes.setdefault(source_node, set()).add(role)
            elif normalized in {"roughness", "metallic", "emission", "emission color", "coat weight", "transmission"}:
                warnings.append(f"Blender shader input {target_socket!r} is not represented by Nexus's classic material maps")
        elif target_kind in {"ShaderNodeNormalMap", "ShaderNodeBump"}:
            route_role = "normal" if target_kind == "ShaderNodeNormalMap" else "bump"
            for downstream in links:
                if (_pointer(downstream, (b"fromnode",)) == target_node
                        and _pointer(downstream, (b"tonode",)) in nodes
                        and node_kind[_pointer(downstream, (b"tonode",))] == "ShaderNodeBsdfPrincipled"
                        and sock_name(_pointer(downstream, (b"tosock",))).casefold() == "normal"):
                    routes.setdefault(source_node, set()).add(route_role)
        # Image Alpha connected to an alpha input is handled above by role.
        if (node_kind.get(source_node) == "ShaderNodeTexImage"
                and source_socket not in {"Color", "Alpha", "Normal", ""}):
            warnings.append(f"Blender shader output {source_socket!r} is not translated by the classic material importer")

    maps = {}
    for address, node in nodes.items():
        if node_kind[address] != "ShaderNodeTexImage":
            continue
        roles = routes.get(address, set())
        if not roles:
            continue
        image_pointer = _pointer(node, (b"id",))
        image = _data_block(file, image_pointer, "shader image")
        if image is None or image.dna_type_name != "Image":
            warnings.append("A linked Blender image-texture node has no readable Image datablock")
            continue
        if image_pointer not in image_cache:
            try:
                payload, media_type = _blend_image_payload(file, source, image)
            except (OSError, BlendImportError) as exc:
                image_name = image.get((b"id", b"name"), default="linked image")
                warnings.append(f"Blender image {image_name!r} was not imported: {exc}")
                continue
            if total_image_bytes[0] + len(payload) > MAX_BLEND_TOTAL_IMAGE_BYTES:
                raise BlendImportError(".blend referenced images exceed the 256 MiB combined limit")
            total_image_bytes[0] += len(payload)
            asset_id = f"sha256:{hashlib.sha256(payload).hexdigest()}"
            image_cache[image_pointer] = (asset_id, media_type)
            assets[asset_id] = payload
            media_types[asset_id] = media_type
        asset_id, _media_type = image_cache[image_pointer]
        for role in roles:
            if role in maps and maps[role] != asset_id:
                warnings.append(f"Blender material has multiple connected images for {role}; only the first is imported")
                continue
            maps[role] = asset_id
    return maps


def _read_blend_materials(file, source: Path) -> tuple[dict[int, Material], list[str], dict[str, bytes], dict[str, str]]:
    """Read classic base material data and directly connected, supported image maps."""
    materials: dict[int, Material] = {}
    warnings: list[str] = []
    assets: dict[str, bytes] = {}
    media_types: dict[str, str] = {}
    image_cache: dict[int, tuple[str, str]] = {}
    total_image_bytes = [0]
    blocks = file.find_blocks_from_code(b"MA")
    if len(blocks) > 100_000:
        raise BlendImportError(".blend file contains too many material datablocks")
    for block in blocks:
        if block.dna_type_name != "Material":
            continue
        try:
            name = _name(block)
            if all(field in block.dna_type.field_from_name for field in (b"r", b"g", b"b")):
                rgb = tuple(block.get((field,)) for field in (b"r", b"g", b"b"))
                alpha_field = b"a" if b"a" in block.dna_type.field_from_name else b"alpha"
                alpha = block.get((alpha_field,), default=1.0)
                color = (*rgb, alpha)
            elif b"diffuse_color" in block.dna_type.field_from_name:
                color = block.get((b"diffuse_color",))
            else:
                color = (0.8, 0.8, 0.8, 1.0)
            if (not isinstance(color, (tuple, list)) or len(color) != 4
                    or any(isinstance(value, bool) or not isinstance(value, (int, float))
                           or not math.isfinite(value) for value in color)):
                raise BlendImportError(f"Material {name!r} has invalid diffuse color data")
            diffuse = tuple(max(0.0, min(1.0, float(value))) for value in color)
            material = Material(name=name, diffuse_color=diffuse)
            try:
                material.texture_maps.update(_read_blend_node_maps(
                    file, source, block, warnings, image_cache, assets, media_types, total_image_bytes,
                ))
            except BlendImportError as exc:
                # Unsupported or damaged material graphs must not prevent the
                # readable meshes from importing; the specific lost graph data
                # remains visible in the import report.
                warnings.append(f"Blender material {name!r} image maps were not fully imported: {exc}")
            material.validate()
            materials[block.addr_old] = material
        except BlendImportError:
            raise
        except (KeyError, ValueError, TypeError, OverflowError, AssertionError) as exc:
            raise BlendImportError(f"Could not read Blender material data: {exc}") from exc
    return materials, list(dict.fromkeys(warnings)), assets, media_types


def _mesh_material_slots(file, obj, mesh, imported_materials: dict[int, Material]) -> list[Material | None]:
    """Resolve the supported object override or mesh-level material slots."""
    object_count = obj.get((b"totcol",), default=0)
    mesh_count = mesh.get((b"totcol",), default=0)
    if any(type(count) is not int or count < 0 or count > 4096 for count in (object_count, mesh_count)):
        raise BlendImportError(".blend object or mesh has an invalid material-slot count")
    object_pointers = (_material_pointer_array(file, _pointer(obj, (b"mat",)), object_count,
                                               "object material slots") if object_count else [])
    mesh_pointers = (_material_pointer_array(file, _pointer(mesh, (b"mat",)), mesh_count,
                                             "mesh material slots") if mesh_count else [])
    if not object_pointers and not mesh_pointers:
        return []
    # Empty Object.mat entries mean “inherit this slot from the Mesh”, as in Blender.
    pointers = [
        (object_pointers[index] if index < len(object_pointers) and object_pointers[index]
         else mesh_pointers[index] if index < len(mesh_pointers) else 0)
        for index in range(max(len(object_pointers), len(mesh_pointers)))
    ]
    slots: list[Material | None] = []
    for address in pointers:
        material = imported_materials.get(address)
        slots.append(material)
    return slots


def _face_material_indexes(file, mesh, face_count: int) -> list[int]:
    """Read stored polygon slot indices from legacy MPoly or modern custom data."""
    if b"mpoly" in mesh.dna_type.field_from_name:
        pointer = _pointer(mesh, (b"mpoly",))
        # In modern files the legacy compatibility pointer can be non-zero but
        # have no serialized block; the named polygon custom-data layer below is
        # authoritative for those versions.
        polygons = file.find_block_from_offset(pointer) if pointer else None
        if polygons is not None:
            if polygons.count == face_count and b"mat_nr" in polygons.dna_type.field_from_name:
                indexes = [polygons.get((b"mat_nr",), base_index=index) for index in range(face_count)]
                if any(type(index) is not int or index < 0 for index in indexes):
                    raise BlendImportError(".blend polygon references an invalid material slot")
                return indexes
    pointer = _pointer(mesh, (b"pdata", b"layers")) if b"pdata" in mesh.dna_type.field_from_name else 0
    layers = _data_block(file, pointer, "polygon custom data")
    if layers is not None:
        if layers.count > 4096:
            raise BlendImportError(".blend polygon custom data has too many layers")
        for layer_index in range(layers.count):
            layer_type = layers.get((b"type",), base_index=layer_index)
            name = layers.get((b"name",), base_index=layer_index)
            data_pointer = layers.get((b"data",), base_index=layer_index)
            if name in (".material_index", "material_index"):
                data = _data_block(file, data_pointer, "polygon material indices")
                if data is None or data.count != face_count:
                    raise BlendImportError(".blend polygon material index layer is truncated")
                value_field = next((field for field in (b"value", b"i")
                                    if field in data.dna_type.field_from_name), None)
                if value_field is None:
                    raise BlendImportError(".blend polygon material index layer has an unsupported layout")
                values = [data.get((value_field,), base_index=index) for index in range(face_count)]
                if any(type(index) is not int or index < 0 for index in values):
                    raise BlendImportError(".blend polygon references an invalid material slot")
                return values
    return [0] * face_count


def _block_bytes(file, block, size: int) -> bytes | None:
    """Read a data block whose layout is known, or None when it is not that size."""
    if block is None or block.size < size:
        return None
    old_position = file.handle.tell()
    try:
        file.handle.seek(block.file_offset)
        return file.handle.read(size)
    finally:
        file.handle.seek(old_position)


def _face_smoothing(file, source_mesh, mesh: MeshData) -> list[int]:
    """Turn Blender's smooth polygons and sharp edges into smoothing groups."""
    fields = source_mesh.dna_type.field_from_name
    face_count = len(mesh.faces)
    try:
        smooth = None
        if b"mpoly" in fields and (address := _pointer(source_mesh, (b"mpoly",))):
            polygons = file.find_block_from_offset(address)
            if polygons is not None and polygons.count == face_count and b"flag" in polygons.dna_type.field_from_name:
                smooth = [bool(polygons.get((b"flag",), base_index=index) & 1) for index in range(face_count)]
        if smooth is None:  # newer files list only the flat polygons, and nothing when all are smooth
            flat = _block_bytes(file, _custom_layer(file, source_mesh, b"pdata", "sharp_face"), face_count)
            smooth = [not value for value in flat] if flat else [True] * face_count

        # Until Blender 4.1, sharp edges and the angle only counted with Auto Smooth on.
        angle = 180.0
        version = int(file.header.version)
        if version < 401:
            if not (b"flag" in fields and source_mesh.get((b"flag",)) & 32):
                return groups_from_edges(mesh.vertices, mesh.faces, smooth)
            if b"smoothresh" in fields:
                angle = float(source_mesh.get((b"smoothresh",)))
                angle = angle if version < 270 else math.degrees(angle)
                angle = min(180.0, max(0.0, angle)) if math.isfinite(angle) else 180.0
        hard: list[tuple[int, int]] = []
        edge_count = source_mesh.get((b"totedge",), default=0)
        edges = (file.find_block_from_offset(address)
                 if b"medge" in fields and (address := _pointer(source_mesh, (b"medge",))) else None)
        if edges is not None and edges.count == edge_count:
            for index in range(edge_count):
                if edges.get((b"flag",), base_index=index) & 512:
                    hard.append((edges.get((b"v1",), base_index=index), edges.get((b"v2",), base_index=index)))
        elif edge_count:
            sharp = _block_bytes(file, _custom_layer(file, source_mesh, b"edata", "sharp_edge"), edge_count)
            ends = _block_bytes(file, _custom_layer(file, source_mesh, b"edata", ".edge_verts"), edge_count * 8)
            if sharp and ends:
                pairs = struct.unpack(f"{reader_endian(file)}{edge_count * 2}i", ends)
                hard = [(pairs[index * 2], pairs[index * 2 + 1]) for index in range(edge_count) if sharp[index]]
        return groups_from_edges(mesh.vertices, mesh.faces, smooth, hard, angle)
    except (KeyError, ValueError, AssertionError, IndexError, TypeError, struct.error):
        return []  # the shape is fine without it; Auto Smooth is one click away


def _assign_face_materials(file, obj, source_mesh, mesh: MeshData,
                           imported_materials: dict[int, Material]) -> list[Material]:
    slots = _mesh_material_slots(file, obj, source_mesh, imported_materials)
    if not slots:
        return []
    indexes = _face_material_indexes(file, source_mesh, len(mesh.faces))
    assignments: list[str | None] = []
    for index in indexes:
        if index >= len(slots):
            raise BlendImportError(".blend polygon refers to a missing material slot")
        material = slots[index]
        assignments.append(material.id if material is not None else None)
    mesh.face_material_ids = assignments
    return [material for material in slots if material is not None]


def _name(block) -> str:
    try:
        name = block.get((b"id", b"name"), default="Object")
    except (KeyError, ValueError, AssertionError, IndexError) as exc:
        raise BlendImportError(".blend object has an invalid name field") from exc
    if not isinstance(name, str):
        raise BlendImportError(".blend object name is not valid text")
    # Blender ID names contain a two-character datablock prefix (OB, ME, ...).
    name = name[2:] if len(name) >= 2 else name
    name = name.strip() or "Object"
    if len(name.encode("utf-8")) > MAX_NAME_BYTES or any(ord(char) < 32 for char in name):
        raise BlendImportError(".blend object name exceeds the safe name limit")
    return name


def _transform(block, field: bytes, *, euler_degrees: bool = False) -> tuple[float, float, float]:
    values = _array(block, field, 3)
    if euler_degrees:
        values = [math.degrees(value) for value in values]
    return tuple(values)  # type: ignore[return-value]


def _rotation_degrees(block) -> tuple[float, float, float]:
    mode = block.get((b"rotmode",), default=1)
    if type(mode) is not int:
        raise BlendImportError(".blend object has an invalid rotation mode")
    if mode not in (0, 6):
        return _transform(block, b"rot", euler_degrees=True)

    if mode == 0:  # Blender quaternion storage is [w, x, y, z].
        values = block.get(b"quat")
        if not isinstance(values, (tuple, list)) or len(values) != 4:
            raise BlendImportError(".blend quaternion rotation has an unsupported layout")
        w, x, y, z = values
    else:  # Blender axis-angle storage is a 3D axis plus a separate angle.
        axis = _array(block, b"rotAxis", 3)
        angle = block.get((b"rotAngle",), default=0.0)
        if not isinstance(angle, (int, float)) or not math.isfinite(angle):
            raise BlendImportError(".blend axis-angle rotation is invalid")
        length = math.sqrt(sum(value * value for value in axis))
        if length <= 1e-12:
            return (0.0, 0.0, 0.0)
        sine = math.sin(float(angle) * 0.5) / length
        w = math.cos(float(angle) * 0.5)
        x, y, z = (value * sine for value in axis)
    if any(not isinstance(value, (int, float)) or not math.isfinite(value) for value in (w, x, y, z)):
        raise BlendImportError(".blend quaternion contains a non-finite value")
    norm = math.sqrt(w * w + x * x + y * y + z * z)
    if norm <= 1e-12:
        raise BlendImportError(".blend quaternion has zero length")
    w, x, y, z = w / norm, x / norm, y / norm, z / norm
    sin_x_cos_y = 2.0 * (w * x + y * z)
    cos_x_cos_y = 1.0 - 2.0 * (x * x + y * y)
    sin_y = max(-1.0, min(1.0, 2.0 * (w * y - z * x)))
    sin_z_cos_y = 2.0 * (w * z + x * y)
    cos_z_cos_y = 1.0 - 2.0 * (y * y + z * z)
    return tuple(math.degrees(value) for value in (
        math.atan2(sin_x_cos_y, cos_x_cos_y), math.asin(sin_y), math.atan2(sin_z_cos_y, cos_z_cos_y)
    ))  # type: ignore[return-value]


def import_blend(path: str | os.PathLike[str], scene: Scene) -> BlendImportResult:
    """Import stored polygon mesh objects from a .blend file without Blender."""
    source = Path(path).expanduser()
    try:
        if not source.is_file():
            raise BlendImportError(".blend source file does not exist")
        handle, close_handle = _bounded_payload(source, MAX_BLEND_FILE_BYTES)
        try:
            _validate_blocks(handle)
            reader = blendfile.BlendFile(handle)
            reader.filepath_orig = str(source)
            reader.is_compressed = close_handle
        except Exception as exc:
            handle.close()
            if isinstance(exc, BlendImportError):
                raise
            raise BlendImportError(f"Could not read .blend project structure: {exc}") from exc
    except BlendImportError:
        raise
    except (OSError, EOFError, gzip.BadGzipFile) as exc:
        raise BlendImportError(f"Could not open .blend file: {exc}") from exc
    except Exception as exc:
        raise BlendImportError(f"Could not safely parse .blend file: {exc}") from exc

    prepared: list[tuple[object, MeshData, list[Material]]] = []
    warnings: list[str] = []
    assets: dict[str, bytes] = {}
    media_types: dict[str, str] = {}
    try:
        if len(reader.blocks) > MAX_BLEND_BLOCKS:
            raise BlendImportError(".blend file contains too many data blocks")
        mesh_blocks = {block.addr_old: block for block in reader.find_blocks_from_code(b"ME")}
        object_blocks = reader.find_blocks_from_code(b"OB")
        if len(object_blocks) > MAX_BLEND_OBJECTS:
            raise BlendImportError(".blend file contains too many objects")
        imported_materials, material_warnings, assets, media_types = _read_blend_materials(reader, source)
        warnings.extend(material_warnings)
        for obj in object_blocks:
            data_pointer = _pointer(obj, (b"data",))
            mesh_block = mesh_blocks.get(data_pointer)
            if mesh_block is None:
                continue
            mesh = _read_mesh(reader, mesh_block)
            mesh.face_smoothing = _face_smoothing(reader, mesh_block, mesh)
            used_materials = _assign_face_materials(reader, obj, mesh_block, mesh, imported_materials)
            prepared.append((obj, mesh, used_materials))
        if not prepared:
            raise BlendImportError(".blend file contains no supported polygon mesh objects")

        # Validate every imported transform before touching the destination.
        staged_objects = []
        for obj, mesh, _used_materials in prepared:
            position = _transform(obj, b"loc")
            rotation = _rotation_degrees(obj)
            scale = _transform(obj, b"size")
            if any(component == 0.0 for component in scale):
                raise BlendImportError(".blend object has a zero scale component")
            staged_objects.append((obj, mesh, _name(obj), position, rotation, scale))

        # Fully parse and validate before mutating the destination scene.
        candidate = Scene.from_dict(scene.to_dict())
        created = []
        object_ids_by_address: dict[int, str] = {}
        imported_ids = {material.id for _obj, _mesh, materials in prepared for material in materials}
        for material in imported_materials.values():
            if material.id in imported_ids:
                candidate.add_material(material)
        for obj, mesh, name, position, rotation, scale in staged_objects:
            target = candidate.add_mesh(name, mesh)
            target.position = position
            target.rotation_degrees = rotation
            target.scale = scale
            object_ids_by_address[obj.addr_old] = target.id
            created.append(target.id)
        unsupported_parent = False
        for obj, _mesh, _name_value, _position, _rotation, _scale in staged_objects:
            parent_pointer = _pointer(obj, (b"parent",))
            if parent_pointer and parent_pointer in object_ids_by_address:
                candidate.objects[object_ids_by_address[obj.addr_old]].parent_id = object_ids_by_address[parent_pointer]
            elif parent_pointer:
                unsupported_parent = True
        if any(len(uv_mesh.uv_maps) == 0 for _obj, uv_mesh, _materials in prepared):
            warnings.append("Some imported meshes have no UVMap")
        if any(mesh.face_material_ids and any(value is None for value in mesh.face_material_ids)
               for _obj, mesh, _materials in prepared):
            warnings.append("Some polygons use empty or externally linked material slots that are unavailable in the source file")
        warnings.extend((
            "Stored polygon mesh geometry, object transforms, mesh-object parent links, and all supported UV layers are imported; active UV defaults to the legacy UVMap when present, otherwise the first detected layer.",
            "Material names, classic diffuse colors, per-polygon assignments, and directly connected supported image maps are imported; shader-node processing, image color-space settings, and complex node graphs are not translated.",
            "Modifiers are not evaluated; curves, armatures, animation, linked libraries, and collection state are not imported by this static mesh path.",
        ))
        if unsupported_parent:
            warnings.append("Parent relationships to non-mesh or otherwise unimported objects are omitted")
        candidate.validate()
        for material_id in imported_ids:
            scene.materials[material_id] = candidate.materials[material_id]
        for object_id in created:
            scene.objects[object_id] = candidate.objects[object_id]
        # Imports do not change the user's active object or existing selection.
        return BlendImportResult(tuple(created), tuple(warnings), assets, media_types)
    except BlendImportError:
        raise
    except (KeyError, ValueError, TypeError, OverflowError, struct.error, AssertionError) as exc:
        raise BlendImportError(f"Invalid or unsupported .blend mesh data: {exc}") from exc
    finally:
        reader.close()
