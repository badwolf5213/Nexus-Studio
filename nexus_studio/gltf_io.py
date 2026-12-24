# SPDX-License-Identifier: GPL-2.0-or-later
"""Bounded glTF 2.0 and GLB polygon mesh import without external libraries."""

from __future__ import annotations

from dataclasses import dataclass, field
import base64
import hashlib
import json
import math
import mimetypes
import os
from pathlib import Path
import re
import struct
from urllib.parse import unquote, urlsplit

from .scene import Material, MeshData, Scene, SceneError
from .smoothing import groups_from_normals


MAX_GLTF_FILE_BYTES = 512 * 1024 * 1024
MAX_GLTF_BUFFER_BYTES = 512 * 1024 * 1024
MAX_GLTF_TOTAL_BUFFER_BYTES = 1024 * 1024 * 1024
MAX_GLTF_ELEMENTS = 2_000_000
MAX_GLTF_VERTICES = 2_000_000
MAX_GLTF_FACES = 2_000_000
MAX_GLTF_DEPTH = 256
MAX_GLTF_IMAGE_BYTES = 128 * 1024 * 1024
MAX_GLTF_TOTAL_IMAGE_BYTES = 256 * 1024 * 1024


class GltfImportError(ValueError):
    """A glTF file is malformed, unsupported, or exceeds import safety limits."""


@dataclass(frozen=True)
class GltfImportResult:
    object_ids: tuple[str, ...]
    warnings: tuple[str, ...]
    assets: dict[str, bytes] = field(default_factory=dict)
    media_types: dict[str, str] = field(default_factory=dict)


_COMPONENTS = {
    5120: ("b", 1, True), 5121: ("B", 1, False),
    5122: ("h", 2, True), 5123: ("H", 2, False),
    5125: ("I", 4, False), 5126: ("f", 4, True),
}
_TYPE_WIDTH = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}
_IDENTITY = (
    (1.0, 0.0, 0.0, 0.0),
    (0.0, 1.0, 0.0, 0.0),
    (0.0, 0.0, 1.0, 0.0),
    (0.0, 0.0, 0.0, 1.0),
)


def _matrix_multiply(left, right):
    result = tuple(tuple(sum(left[r][k] * right[k][c] for k in range(4)) for c in range(4)) for r in range(4))
    if any(not math.isfinite(value) for row in result for value in row):
        raise GltfImportError("glTF node transform exceeds numeric range")
    return result


def _node_matrix(node):
    if "matrix" in node:
        values = node["matrix"]
        if not isinstance(values, list) or len(values) != 16 or any(not isinstance(v, (int, float)) or not math.isfinite(v) for v in values):
            raise GltfImportError("glTF node matrix is invalid")
        return tuple(tuple(float(values[c * 4 + r]) for c in range(4)) for r in range(4))
    translation = node.get("translation", (0.0, 0.0, 0.0))
    scale = node.get("scale", (1.0, 1.0, 1.0))
    rotation = node.get("rotation", (0.0, 0.0, 0.0, 1.0))
    if not isinstance(translation, (list, tuple)) or len(translation) != 3 or not isinstance(scale, (list, tuple)) or len(scale) != 3 or not isinstance(rotation, (list, tuple)) or len(rotation) != 4:
        raise GltfImportError("glTF node TRS values have invalid dimensions")
    if any(not isinstance(v, (int, float)) or not math.isfinite(v) for v in (*translation, *scale, *rotation)):
        raise GltfImportError("glTF node TRS values must be finite")
    tx, ty, tz = map(float, translation)
    sx, sy, sz = map(float, scale)
    x, y, z, w = map(float, rotation)
    norm = math.sqrt(x*x + y*y + z*z + w*w)
    if norm <= 1e-12:
        raise GltfImportError("glTF node quaternion has zero length")
    x, y, z, w = x/norm, y/norm, z/norm, w/norm
    rotation_matrix = (
        (1-2*(y*y+z*z), 2*(x*y-z*w), 2*(x*z+y*w), tx),
        (2*(x*y+z*w), 1-2*(x*x+z*z), 2*(y*z-x*w), ty),
        (2*(x*z-y*w), 2*(y*z+x*w), 1-2*(x*x+y*y), tz),
        (0.0, 0.0, 0.0, 1.0),
    )
    scale_matrix = (
        (sx, 0.0, 0.0, 0.0),
        (0.0, sy, 0.0, 0.0),
        (0.0, 0.0, sz, 0.0),
        (0.0, 0.0, 0.0, 1.0),
    )
    return _matrix_multiply(rotation_matrix, scale_matrix)


def _transform_point(matrix, point):
    x, y, z = point
    source = (x, y, z, 1.0)
    wx, wy, wz = (sum(matrix[r][c] * source[c] for c in range(4)) for r in range(3))
    # glTF is right-handed Y-up; Nexus's scene is right-handed Z-up.
    result = (wx, -wz, wy)
    if any(not math.isfinite(value) for value in result):
        raise GltfImportError("glTF transformed vertex exceeds numeric range")
    return result


def _load_glb(payload: bytes):
    if len(payload) < 12:
        raise GltfImportError("GLB header is truncated")
    magic, version, declared_length = struct.unpack_from("<4sII", payload)
    if magic != b"glTF" or version != 2 or declared_length != len(payload):
        raise GltfImportError("Only valid glTF 2.0 GLB containers are supported")
    offset = 12
    json_chunk = None
    binary_chunk = None
    chunk_number = 0
    while offset < len(payload):
        if offset + 8 > len(payload):
            raise GltfImportError("GLB chunk header is truncated")
        chunk_length, chunk_type = struct.unpack_from("<I4s", payload, offset)
        offset += 8
        if chunk_number == 0 and chunk_type != b"JSON":
            raise GltfImportError("GLB's first chunk must be JSON")
        chunk_number += 1
        if chunk_length % 4 or chunk_length > len(payload) - offset:
            raise GltfImportError("GLB chunk length is invalid")
        chunk = payload[offset:offset + chunk_length]
        offset += chunk_length
        if chunk_type == b"JSON":
            if json_chunk is not None:
                raise GltfImportError("GLB contains duplicate JSON chunks")
            json_chunk = chunk
        elif chunk_type == b"BIN\0":
            if binary_chunk is not None:
                raise GltfImportError("GLB contains duplicate binary chunks")
            binary_chunk = chunk
    if json_chunk is None:
        raise GltfImportError("GLB has no JSON chunk")
    try:
        document = json.loads(json_chunk.rstrip(b" \0\t\r\n").decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise GltfImportError(f"GLB JSON chunk is invalid: {exc}") from exc
    return document, binary_chunk


def _read_document(source: Path):
    if source.stat().st_size > MAX_GLTF_FILE_BYTES:
        raise GltfImportError("glTF file exceeds the 512 MiB input limit")
    with source.open("rb") as stream:
        payload = stream.read(MAX_GLTF_FILE_BYTES + 1)
    if len(payload) > MAX_GLTF_FILE_BYTES:
        raise GltfImportError("glTF file exceeds the 512 MiB input limit")
    if source.suffix.casefold() == ".glb":
        document, binary = _load_glb(payload)
    else:
        try:
            document = json.loads(payload.decode("utf-8-sig"))
        except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
            raise GltfImportError(f"glTF JSON is invalid: {exc}") from exc
        binary = None
    if not isinstance(document, dict) or not isinstance(document.get("asset"), dict) or document["asset"].get("version") != "2.0":
        raise GltfImportError("Only glTF 2.0 assets are supported")
    elements = 0
    stack = [(document, 1)]
    while stack:
        item, depth = stack.pop()
        elements += 1
        if depth > MAX_GLTF_DEPTH or elements > MAX_GLTF_ELEMENTS:
            raise GltfImportError("glTF JSON exceeds its nesting or element safety limit")
        if isinstance(item, dict):
            stack.extend((value, depth + 1) for value in item.values())
        elif isinstance(item, list):
            stack.extend((value, depth + 1) for value in item)
    return document, binary


def _load_buffers(source: Path, document, glb_binary):
    buffers = document.get("buffers", [])
    if not isinstance(buffers, list) or len(buffers) > 1000:
        raise GltfImportError("glTF buffer list is invalid or too large")
    loaded = []
    total = 0
    for index, buffer in enumerate(buffers):
        if not isinstance(buffer, dict):
            raise GltfImportError("glTF buffer entry is invalid")
        declared = buffer.get("byteLength")
        if type(declared) is not int or declared < 0 or declared > MAX_GLTF_BUFFER_BYTES:
            raise GltfImportError("glTF buffer declares an invalid or excessive size")
        uri = buffer.get("uri")
        if uri is None:
            if index != 0 or glb_binary is None:
                raise GltfImportError("glTF buffer has no URI and no matching GLB binary chunk")
            data = glb_binary
        elif not isinstance(uri, str):
            raise GltfImportError("glTF buffer URI must be text")
        elif uri.startswith("data:"):
            header, separator, body = uri.partition(",")
            if not separator or ";base64" not in header:
                raise GltfImportError("Only base64 data URIs are supported for glTF buffers")
            try:
                data = base64.b64decode(body, validate=True)
            except (ValueError, base64.binascii.Error) as exc:
                raise GltfImportError("glTF base64 buffer data is malformed") from exc
        else:
            parsed = urlsplit(uri)
            if parsed.scheme or parsed.netloc or parsed.query or parsed.fragment:
                raise GltfImportError("External glTF buffer URI must be a local relative path")
            relative = Path(unquote(parsed.path))
            if relative.is_absolute() or any(part == ".." for part in relative.parts):
                raise GltfImportError("External glTF buffer URI escapes its project directory")
            candidate = (source.parent / relative).resolve()
            try:
                candidate.relative_to(source.parent.resolve())
            except ValueError as exc:
                raise GltfImportError("External glTF buffer URI resolves outside its project directory") from exc
            if candidate.stat().st_size > MAX_GLTF_BUFFER_BYTES:
                raise GltfImportError("External glTF buffer exceeds the 512 MiB limit")
            with candidate.open("rb") as stream:
                data = stream.read(MAX_GLTF_BUFFER_BYTES + 1)
        if len(data) < declared or len(data) > MAX_GLTF_BUFFER_BYTES:
            raise GltfImportError(f"glTF buffer {index} length does not match its declaration")
        total += len(data)
        if total > MAX_GLTF_TOTAL_BUFFER_BYTES:
            raise GltfImportError("glTF buffers exceed the 1 GiB combined limit")
        loaded.append(data)
    return loaded


def _load_image_payload(source: Path, image: dict, buffers: list[bytes], buffer_views) -> tuple[bytes, str]:
    """Load one referenced glTF image with project-root and size bounds."""
    uri = image.get("uri")
    if isinstance(uri, str) and uri.startswith("data:"):
        header, separator, body = uri.partition(",")
        if not separator or ";base64" not in header:
            raise GltfImportError("Only base64 image data URIs are supported")
        try:
            payload = base64.b64decode(body, validate=True)
        except (ValueError, base64.binascii.Error) as exc:
            raise GltfImportError("glTF image data URI is malformed") from exc
        media_type = header[5:].split(";", 1)[0].casefold()
    elif isinstance(uri, str):
        parsed = urlsplit(uri)
        if parsed.scheme or parsed.netloc or parsed.query or parsed.fragment:
            raise GltfImportError("External glTF image URI must be a local relative path")
        relative = Path(unquote(parsed.path))
        if relative.is_absolute() or any(part == ".." for part in relative.parts):
            raise GltfImportError("External glTF image URI escapes its project directory")
        target = (source.parent / relative).resolve()
        try:
            target.relative_to(source.parent.resolve())
        except ValueError as exc:
            raise GltfImportError("External glTF image URI resolves outside its project directory") from exc
        image_size = target.stat().st_size
        if image_size <= 0 or image_size > MAX_GLTF_IMAGE_BYTES:
            raise GltfImportError("External glTF image exceeds the 128 MiB limit")
        with target.open("rb") as stream:
            payload = stream.read(MAX_GLTF_IMAGE_BYTES + 1)
        if len(payload) != image_size:
            raise GltfImportError("External glTF image changed while it was being read")
        media_type = image.get("mimeType") or mimetypes.guess_type(target.name)[0] or ""
    elif "bufferView" in image:
        view_index = image["bufferView"]
        if type(view_index) is not int or not isinstance(buffer_views, list) or not 0 <= view_index < len(buffer_views):
            raise GltfImportError("glTF image references an invalid buffer view")
        view = buffer_views[view_index]
        buffer_index = view.get("buffer")
        offset, length = view.get("byteOffset", 0), view.get("byteLength")
        if (type(buffer_index) is not int or not 0 <= buffer_index < len(buffers)
                or type(offset) is not int or offset < 0 or type(length) is not int or length < 0
                or offset + length > len(buffers[buffer_index])):
            raise GltfImportError("glTF image buffer view exceeds its buffer")
        payload = buffers[buffer_index][offset:offset + length]
        media_type = image.get("mimeType", "")
    else:
        raise GltfImportError("glTF image has neither a URI nor a bufferView")
    if not payload or len(payload) > MAX_GLTF_IMAGE_BYTES:
        raise GltfImportError("glTF image is empty or exceeds the 128 MiB limit")
    signatures = {
        "image/png": payload.startswith(b"\x89PNG\r\n\x1a\n"),
        "image/jpeg": payload.startswith(b"\xff\xd8\xff"),
        "image/bmp": payload.startswith(b"BM"),
    }
    if media_type not in signatures or not signatures[media_type]:
        raise GltfImportError(f"glTF image format is unsupported or its bytes do not match {media_type!r}")
    return payload, media_type


class _AccessorReader:
    def __init__(self, document, buffers):
        self.document = document
        self.buffers = buffers
        self.views = document.get("bufferViews", [])
        self.accessors = document.get("accessors", [])
        if not isinstance(self.views, list) or not isinstance(self.accessors, list):
            raise GltfImportError("glTF buffer views/accessors are invalid")

    def read(self, accessor_index, expected_type, *, semantic):
        if type(accessor_index) is not int or not 0 <= accessor_index < len(self.accessors):
            raise GltfImportError(f"glTF {semantic} references an invalid accessor")
        accessor = self.accessors[accessor_index]
        if not isinstance(accessor, dict) or accessor.get("type") != expected_type:
            raise GltfImportError(f"glTF {semantic} accessor must be {expected_type}")
        if accessor.get("sparse") is not None:
            raise GltfImportError(f"Sparse glTF {semantic} accessors are not supported")
        view_index = accessor.get("bufferView")
        count = accessor.get("count")
        component_type = accessor.get("componentType")
        if type(view_index) is not int or not 0 <= view_index < len(self.views) or type(count) is not int or count < 0 or count > MAX_GLTF_ELEMENTS:
            raise GltfImportError(f"glTF {semantic} accessor has invalid dimensions")
        if component_type not in _COMPONENTS:
            raise GltfImportError(f"glTF {semantic} uses an unsupported component type")
        view = self.views[view_index]
        if not isinstance(view, dict):
            raise GltfImportError("glTF buffer view entry is invalid")
        buffer_index = view.get("buffer")
        if type(buffer_index) is not int or not 0 <= buffer_index < len(self.buffers):
            raise GltfImportError("glTF buffer view references a missing buffer")
        try:
            buffer_offset = view.get("byteOffset", 0)
            view_length = view["byteLength"]
            accessor_offset = accessor.get("byteOffset", 0)
            view_stride = view.get("byteStride")
        except KeyError as exc:
            raise GltfImportError("glTF buffer view is missing byteLength") from exc
        if any(type(value) is not int or value < 0 for value in (buffer_offset, view_length, accessor_offset)):
            raise GltfImportError("glTF byte offsets and lengths must be nonnegative integers")
        buffer = self.buffers[buffer_index]
        if buffer_offset + view_length > len(buffer):
            raise GltfImportError("glTF buffer view extends beyond its buffer")
        fmt, component_size, signed = _COMPONENTS[component_type]
        width = _TYPE_WIDTH[expected_type]
        element_size = component_size * width
        stride = element_size if view_stride is None else view_stride
        if type(stride) is not int or stride < element_size or stride > 252 or stride % component_size or (view_stride is not None and stride % 4):
            raise GltfImportError("glTF byteStride is invalid")
        if buffer_offset % 4 or (buffer_offset + accessor_offset) % component_size:
            raise GltfImportError("glTF buffer/accessor byte alignment is invalid")
        required = 0 if count == 0 else accessor_offset + (count - 1) * stride + element_size
        if required > view_length:
            raise GltfImportError(f"glTF {semantic} accessor exceeds its buffer view")
        unpacker = struct.Struct("<" + fmt * width)
        start = buffer_offset + accessor_offset
        normalized = accessor.get("normalized", False)
        if type(normalized) is not bool:
            raise GltfImportError("glTF normalized flag must be boolean")
        if normalized and component_type == 5126:
            raise GltfImportError("glTF float accessors cannot use normalized=true")
        result = []
        for item in range(count):
            values = unpacker.unpack_from(buffer, start + item * stride)
            if normalized and component_type != 5126:
                if signed:
                    maximum = (1 << (component_size * 8 - 1)) - 1
                    values = tuple(max(-1.0, value / maximum) for value in values)
                else:
                    maximum = (1 << (component_size * 8)) - 1
                    values = tuple(value / maximum for value in values)
            if any(not math.isfinite(value) for value in values):
                raise GltfImportError(f"glTF {semantic} contains non-finite values")
            result.append(tuple(float(value) for value in values))
        return result


def _mesh_from_gltf(mesh_spec, reader, materials):
    primitives = mesh_spec.get("primitives") if isinstance(mesh_spec, dict) else None
    if not isinstance(primitives, list) or not primitives:
        raise GltfImportError("glTF mesh has no primitives")
    vertices = []
    faces = []
    uv_face_maps: dict[str, list[list[tuple[float, float]]]] = {}
    face_material_ids = []
    vertex_normals: list | None = []  # None once a part of the mesh has no normals
    warnings = []
    for primitive in primitives:
        if not isinstance(primitive, dict):
            raise GltfImportError("glTF primitive is invalid")
        mode = primitive.get("mode", 4)
        if mode not in (4, 5, 6):
            warnings.append(f"glTF primitive mode {mode!r} is not a triangle mesh and was skipped")
            continue
        material_index = primitive.get("material")
        if material_index is not None and (type(material_index) is not int or not 0 <= material_index < len(materials)):
            raise GltfImportError("glTF primitive references an invalid material")
        attributes = primitive.get("attributes")
        if not isinstance(attributes, dict) or "POSITION" not in attributes:
            raise GltfImportError("glTF triangle primitive has no POSITION attribute")
        points = reader.read(attributes["POSITION"], "VEC3", semantic="POSITION")
        if len(points) > MAX_GLTF_VERTICES or len(vertices) + len(points) > MAX_GLTF_VERTICES:
            raise GltfImportError("glTF mesh exceeds the 2,000,000-vertex limit")
        base = len(vertices)
        vertices.extend(points)
        if "NORMAL" not in attributes:
            vertex_normals = None
        elif vertex_normals is not None:
            normals = reader.read(attributes["NORMAL"], "VEC3", semantic="NORMAL")
            if len(normals) != len(points):
                raise GltfImportError("glTF NORMAL count differs from POSITION count")
            vertex_normals.extend(normals)
        uv_sets = {}
        for semantic, accessor_index in attributes.items():
            match = re.fullmatch(r"TEXCOORD_(\d+)", semantic)
            if not match:
                continue
            set_index = int(match.group(1))
            if set_index > 15:
                raise GltfImportError("glTF UV set index exceeds the supported 0-15 range")
            values = reader.read(accessor_index, "VEC2", semantic=semantic)
            if len(values) != len(points):
                raise GltfImportError(f"glTF {semantic} count differs from POSITION count")
            uv_name = "UVMap" if set_index == 0 else f"UVMap.{set_index:03d}"
            uv_sets[uv_name] = values
            uv_face_maps.setdefault(uv_name, [[(0.0, 0.0)] * len(face) for face in faces])
        index_accessor = primitive.get("indices")
        if index_accessor is None:
            indices = list(range(len(points)))
        else:
            index_rows = reader.read(index_accessor, "SCALAR", semantic="indices")
            index_component_type = reader.accessors[index_accessor].get("componentType")
            if index_component_type not in (5121, 5123, 5125) or reader.accessors[index_accessor].get("normalized", False):
                raise GltfImportError("glTF indices must use unsigned, non-normalized integer accessors")
            indices = [int(row[0]) for row in index_rows]
        if any(index < 0 or index >= len(points) for index in indices):
            raise GltfImportError("glTF primitive index references a missing vertex")
        if mode == 4:
            if len(indices) % 3:
                raise GltfImportError("glTF triangle primitive index count is not divisible by three")
            triangles = [indices[index:index + 3] for index in range(0, len(indices), 3)]
        elif mode == 5:
            triangles = [
                (indices[i], indices[i + 1], indices[i + 2]) if i % 2 == 0 else (indices[i + 1], indices[i], indices[i + 2])
                for i in range(max(0, len(indices) - 2))
            ]
        else:
            triangles = [(indices[0], indices[i], indices[i + 1]) for i in range(1, len(indices) - 1)] if len(indices) >= 3 else []
        if len(faces) + len(triangles) > MAX_GLTF_FACES:
            raise GltfImportError("glTF mesh exceeds the 2,000,000-face limit")
        for triangle in triangles:
            faces.append(tuple(base + index for index in triangle))
            for uv_name in uv_face_maps:
                uv_values = uv_sets.get(uv_name)
                uv_face_maps[uv_name].append([uv_values[index] for index in triangle]
                                              if uv_values is not None else [(0.0, 0.0)] * len(triangle))
            face_material_ids.append(materials[material_index].id if material_index is not None else None)
    if not faces:
        raise GltfImportError("glTF mesh has no supported triangle primitives")
    mesh = MeshData(vertices, faces)
    if uv_face_maps:
        mesh.uv_maps = uv_face_maps
        mesh.active_uv_map = "UVMap" if "UVMap" in uv_face_maps else next(iter(uv_face_maps))
    if any(face_material_ids):
        mesh.face_material_ids = face_material_ids
    mesh.validate()
    if vertex_normals:
        mesh.face_smoothing = groups_from_normals(
            vertices, faces, [vertex_normals[index] for face in faces for index in face])
    return mesh, warnings


def import_gltf(path: str | os.PathLike[str], scene: Scene) -> GltfImportResult:
    """Import glTF 2.0 or GLB triangle meshes; referenced buffers stay local and bounded."""
    source = Path(path).expanduser()
    try:
        if source.suffix.casefold() not in {".gltf", ".glb"}:
            raise GltfImportError("glTF import requires a .gltf or .glb file")
        document, glb_binary = _read_document(source)
        required_extensions = document.get("extensionsRequired", [])
        if not isinstance(required_extensions, list) or any(not isinstance(name, str) for name in required_extensions):
            raise GltfImportError("glTF required extensions list is invalid")
        if required_extensions:
            raise GltfImportError("Required glTF extensions are not supported: " + ", ".join(required_extensions))
        buffers = _load_buffers(source, document, glb_binary)
    except GltfImportError:
        raise
    except (OSError, ValueError, TypeError) as exc:
        raise GltfImportError(f"Could not read glTF file: {exc}") from exc

    for label in ("nodes", "meshes", "scenes"):
        value = document.get(label, [])
        if not isinstance(value, list) or len(value) > MAX_GLTF_ELEMENTS:
            raise GltfImportError(f"glTF {label} list is invalid or excessive")
    nodes = document.get("nodes", [])
    meshes = document.get("meshes", [])
    material_specs = document.get("materials", [])
    if not isinstance(material_specs, list) or len(material_specs) > MAX_GLTF_ELEMENTS:
        raise GltfImportError("glTF materials list is invalid or excessive")
    texture_specs = document.get("textures", [])
    image_specs = document.get("images", [])
    buffer_views = document.get("bufferViews", [])
    if (not isinstance(texture_specs, list) or not isinstance(image_specs, list)
            or not isinstance(buffer_views, list) or len(texture_specs) > MAX_GLTF_ELEMENTS
            or len(image_specs) > MAX_GLTF_ELEMENTS):
        raise GltfImportError("glTF texture, image, or buffer-view list is invalid")
    image_cache: dict[int, tuple[str, str]] = {}
    image_assets: dict[str, bytes] = {}
    image_types: dict[str, str] = {}
    image_total = 0

    def texture_asset(texture_info, label):
        nonlocal image_total
        if not isinstance(texture_info, dict):
            raise GltfImportError(f"glTF {label} texture reference is invalid")
        texture_index = texture_info.get("index")
        if type(texture_index) is not int or not 0 <= texture_index < len(texture_specs):
            raise GltfImportError(f"glTF {label} references a missing texture")
        texture_spec = texture_specs[texture_index]
        if not isinstance(texture_spec, dict):
            raise GltfImportError("glTF texture entry is invalid")
        image_index = texture_spec.get("source")
        if type(image_index) is not int or not 0 <= image_index < len(image_specs):
            raise GltfImportError(f"glTF {label} texture references a missing image")
        if image_index not in image_cache:
            image_spec = image_specs[image_index]
            if not isinstance(image_spec, dict):
                raise GltfImportError("glTF image entry is invalid")
            try:
                payload, media_type = _load_image_payload(source, image_spec, buffers, buffer_views)
            except OSError as exc:
                raise GltfImportError(f"Could not read referenced glTF image: {exc}") from exc
            image_total += len(payload)
            if image_total > MAX_GLTF_TOTAL_IMAGE_BYTES:
                raise GltfImportError("glTF referenced images exceed the 256 MiB combined limit")
            asset_id = f"sha256:{hashlib.sha256(payload).hexdigest()}"
            image_cache[image_index] = (asset_id, media_type)
            image_assets[asset_id] = payload
            image_types[asset_id] = media_type
        tex_coord = texture_info.get("texCoord", 0)
        if type(tex_coord) is not int or not 0 <= tex_coord <= 15:
            raise GltfImportError(f"glTF {label} texture coordinate set is invalid")
        if tex_coord:
            warnings.add(f"glTF {label} texture selects TEXCOORD_{tex_coord}; Nexus retains all UV sets but cannot bind map-specific UV selection yet")
        return image_cache[image_index][0]

    imported_materials = []
    warnings = set()
    for index, spec in enumerate(material_specs):
        if not isinstance(spec, dict):
            raise GltfImportError("glTF material entry is invalid")
        pbr = spec.get("pbrMetallicRoughness", {})
        if not isinstance(pbr, dict):
            raise GltfImportError("glTF PBR material data is invalid")
        factor = pbr.get("baseColorFactor", [1.0, 1.0, 1.0, 1.0])
        if (not isinstance(factor, list) or len(factor) != 4
                or any(isinstance(value, bool) or not isinstance(value, (int, float))
                       or not math.isfinite(value) or not 0.0 <= value <= 1.0 for value in factor)):
            raise GltfImportError("glTF baseColorFactor must contain four finite values from 0 to 1")
        name = spec.get("name") or f"glTF Material {index + 1}"
        if not isinstance(name, str) or not name or len(name.encode("utf-8")) > 512:
            raise GltfImportError("glTF material name is invalid")
        maps = {}
        if "baseColorTexture" in pbr:
            maps["diffuse"] = texture_asset(pbr["baseColorTexture"], "base-color")
        if "normalTexture" in spec:
            maps["normal"] = texture_asset(spec["normalTexture"], "normal")
        imported_materials.append(Material(name=name, diffuse_color=tuple(float(value) for value in factor),
                                            texture_maps=maps))
        if "metallicRoughnessTexture" in pbr or "metallicFactor" in pbr or "roughnessFactor" in pbr:
            warnings.add("glTF metallic/roughness properties are not represented by Nexus's classic material model")
        if spec.get("occlusionTexture") or spec.get("emissiveTexture"):
            warnings.add("glTF occlusion and emissive texture maps are not represented by the classic material model")
        if spec.get("alphaMode", "OPAQUE") != "OPAQUE":
            warnings.add("glTF MASK/BLEND alpha mode is not represented; base-color alpha is retained as a value only")
    reader = _AccessorReader(document, buffers)
    scene_specs = document.get("scenes", [])
    if scene_specs:
        scene_index = document.get("scene", 0)
        if type(scene_index) is not int or not 0 <= scene_index < len(scene_specs):
            raise GltfImportError("glTF default scene index is invalid")
        roots = scene_specs[scene_index].get("nodes", [])
    else:
        children = {child for node in nodes if isinstance(node, dict) for child in node.get("children", []) if type(child) is int}
        roots = [index for index in range(len(nodes)) if index not in children]

    prepared = []
    instance_count = 0
    total_vertices = 0
    total_faces = 0

    def visit(node_index, parent_matrix, depth, ancestors):
        nonlocal instance_count, total_vertices, total_faces
        if depth > MAX_GLTF_DEPTH:
            raise GltfImportError("glTF node hierarchy exceeds the 256-level safety limit")
        if type(node_index) is not int or not 0 <= node_index < len(nodes):
            raise GltfImportError("glTF scene references an invalid node")
        if node_index in ancestors:
            raise GltfImportError("glTF node hierarchy contains a cycle")
        node = nodes[node_index]
        if not isinstance(node, dict):
            raise GltfImportError("glTF node entry is invalid")
        world = _matrix_multiply(parent_matrix, _node_matrix(node))
        mesh_index = node.get("mesh")
        if mesh_index is not None:
            if type(mesh_index) is not int or not 0 <= mesh_index < len(meshes):
                raise GltfImportError("glTF node references an invalid mesh")
            mesh, mesh_warnings = _mesh_from_gltf(meshes[mesh_index], reader, imported_materials)
            total_vertices += len(mesh.vertices)
            total_faces += len(mesh.faces)
            if total_vertices > MAX_GLTF_VERTICES or total_faces > MAX_GLTF_FACES:
                raise GltfImportError("glTF scene exceeds standalone vertex or face limits")
            transformed = MeshData([_transform_point(world, point) for point in mesh.vertices], mesh.faces,
                                   mesh.uv_maps, mesh.active_uv_map, list(mesh.face_material_ids),
                                   list(mesh.face_smoothing))
            transformed.validate()
            name = node.get("name") or meshes[mesh_index].get("name") or f"Mesh {mesh_index + 1}"
            if not isinstance(name, str) or not name or len(name.encode("utf-8")) > 512:
                raise GltfImportError("glTF object name is invalid or exceeds 512 bytes")
            prepared.append((name, transformed))
            warnings.update(mesh_warnings)
            instance_count += 1
            if instance_count > 100_000:
                raise GltfImportError("glTF scene exceeds the 100,000-mesh-instance limit")
        children = node.get("children", [])
        if not isinstance(children, list):
            raise GltfImportError("glTF node children must be a list")
        for child in children:
            visit(child, world, depth + 1, ancestors | {node_index})

    for root in roots:
        visit(root, _IDENTITY, 1, set())
    if not prepared:
        raise GltfImportError("Selected glTF scene contains no supported triangle meshes")

    candidate = Scene.from_dict(scene.to_dict())
    used_material_ids = {material_id for _, mesh in prepared for material_id in mesh.face_material_ids
                         if material_id is not None}
    for material in imported_materials:
        if material.id in used_material_ids:
            candidate.add_material(material)
    created = tuple(candidate.add_mesh(name, mesh).id for name, mesh in prepared)
    candidate.validate()
    for object_id in created:
        scene.objects[object_id] = candidate.objects[object_id]
    for material_id in used_material_ids:
        scene.materials[material_id] = candidate.materials[material_id]
    warnings.update((
        "Node transforms are baked into vertices and hierarchy is flattened.",
        "Base-color factors, classic diffuse/normal image assets, primitive face assignments, and supported UV sets are imported. Metallic/roughness, occlusion/emissive, alpha modes, skins, animation, cameras, lights, morph targets, and sparse accessors are not represented.",
    ))
    return GltfImportResult(created, tuple(sorted(warnings)), image_assets, image_types)
