# SPDX-License-Identifier: GPL-2.0-or-later
"""Small, pinned Second Life `.llm` surface-morph reference slice.

This reads sparse morph channels from the pinned head mesh and applies one
named target to copies of its vertex attributes. It is reference-data tooling;
it does not alter imported meshes, skin binds, or skeleton metadata.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import math
from pathlib import Path
import struct

from .rigging import RiggingError

REFERENCE_ID = "secondlife-avatar_lad-6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7"
HEADER = b"Linden Binary Mesh 1.0"
MAX_FILE_BYTES = 4 * 1024 * 1024
MAX_VERTICES = 100_000
MAX_FACES = 100_000
MAX_MORPHS = 2_000
MAX_TOTAL_MORPH_VERTICES = 1_000_000
NORMAL_SOFTEN_FACTOR = 0.65


@dataclass(frozen=True)
class ViewerMorph:
    name: str
    vertex_indices: tuple[int, ...]
    position_deltas: tuple[tuple[float, float, float], ...]
    normal_deltas: tuple[tuple[float, float, float], ...]
    binormal_deltas: tuple[tuple[float, float, float], ...]
    uv_deltas: tuple[tuple[float, float], ...]


@dataclass(frozen=True)
class ViewerMesh:
    positions: tuple[tuple[float, float, float], ...]
    normals: tuple[tuple[float, float, float], ...]
    binormals: tuple[tuple[float, float, float], ...]
    uvs: tuple[tuple[float, float], ...]
    faces: tuple[tuple[int, int, int], ...]
    morphs: tuple[ViewerMorph, ...]


@dataclass(frozen=True)
class ViewerReferencePreview:
    """Ephemeral render payload; intentionally has no Scene or project fields."""

    reference_id: str
    mesh_name: str
    parameter_id: str
    parameter_name: str
    weight: float
    positions: tuple[tuple[float, float, float], ...]
    faces: tuple[tuple[int, int, int], ...]


class _Reader:
    def __init__(self, data: bytes):
        if not isinstance(data, bytes) or len(data) > MAX_FILE_BYTES:
            raise RiggingError("Viewer mesh data exceeds the supported size")
        self.data = data
        self.at = 0

    def take(self, count: int) -> bytes:
        if count < 0 or self.at + count > len(self.data):
            raise RiggingError("Viewer mesh data is truncated")
        value = self.data[self.at:self.at + count]
        self.at += count
        return value

    def unpack(self, fmt: str):
        size = struct.calcsize(fmt)
        try:
            result = struct.unpack(fmt, self.take(size))
        except struct.error as exc:
            raise RiggingError("Viewer mesh data is malformed") from exc
        if any(isinstance(value, float) and not math.isfinite(value) for value in result):
            raise RiggingError("Viewer mesh contains a nonfinite value")
        return result

    def vecs(self, count: int, dimensions: int):
        fmt = "<" + "f" * dimensions
        return tuple(self.unpack(fmt) for _ in range(count))


def parse_viewer_llm(data: bytes) -> ViewerMesh:
    """Parse the base geometry and sparse morph channels from a Linden mesh."""
    r = _Reader(data)
    if r.take(24).rstrip(b"\0") != HEADER:
        raise RiggingError("Viewer mesh is not Linden Binary Mesh 1.0")
    has_weights, has_detail_uvs = r.unpack("<BB")
    r.take(12 + 12 + 1 + 12)  # mesh position, rotation, order, scale
    vertex_count, = r.unpack("<H")
    if vertex_count == 0 or vertex_count > MAX_VERTICES:
        raise RiggingError("Viewer mesh vertex count is outside the supported bound")
    positions = r.vecs(vertex_count, 3)
    normals = r.vecs(vertex_count, 3)
    binormals = r.vecs(vertex_count, 3)
    uvs = r.vecs(vertex_count, 2)
    if has_detail_uvs:
        r.take(vertex_count * 8)
    if has_weights:
        r.take(vertex_count * 4)

    face_count, = r.unpack("<H")
    if face_count > MAX_FACES:
        raise RiggingError("Viewer mesh face count is outside the supported bound")
    faces = tuple(r.unpack("<HHH") for _ in range(face_count))
    if any(index >= vertex_count for face in faces for index in face):
        raise RiggingError("Viewer mesh face index is out of range")
    if has_weights:
        joint_count, = r.unpack("<H")
        if joint_count > 256:
            raise RiggingError("Viewer mesh joint count is outside the supported bound")
        r.take(joint_count * 64)

    morphs: list[ViewerMorph] = []
    total_morph_vertices = 0
    while len(morphs) < MAX_MORPHS and len(data) - r.at >= 64:
        raw_name = r.take(64)
        try:
            name = raw_name.split(b"\0", 1)[0].decode("ascii", errors="strict")
        except UnicodeDecodeError as exc:
            raise RiggingError("Viewer mesh contains a non-ASCII morph name") from exc
        if name == "End Morphs":
            break
        if not name:
            raise RiggingError("Viewer mesh contains an empty morph name")
        count, = r.unpack("<i")
        if count < 0 or count > vertex_count:
            raise RiggingError(f"Viewer morph {name!r} has an invalid sparse vertex count")
        total_morph_vertices += count
        if total_morph_vertices > MAX_TOTAL_MORPH_VERTICES:
            raise RiggingError("Viewer morph data exceeds the supported aggregate bound")
        indices: list[int] = []
        delta_positions = []
        delta_normals = []
        delta_binormals = []
        delta_uvs = []
        for _ in range(count):
            index, = r.unpack("<I")
            if index >= vertex_count:
                raise RiggingError(f"Viewer morph {name!r} has an out-of-range vertex index")
            indices.append(index)
            delta_positions.append(r.unpack("<fff"))
            delta_normals.append(r.unpack("<fff"))
            delta_binormals.append(r.unpack("<fff"))
            delta_uvs.append(r.unpack("<ff"))
        morphs.append(ViewerMorph(name, tuple(indices), tuple(delta_positions),
                                  tuple(delta_normals), tuple(delta_binormals), tuple(delta_uvs)))
    else:
        raise RiggingError("Viewer mesh morph count exceeds the supported bound")
    if len({morph.name for morph in morphs}) != len(morphs):
        raise RiggingError("Viewer mesh contains duplicate morph names")
    return ViewerMesh(positions, normals, binormals, uvs, faces, tuple(morphs))


def apply_viewer_morph(mesh: ViewerMesh, morph_name: str, weight: float):
    """Return morphed positions, softened normalized normals, and UVs.

    The source mesh and morph records are immutable. Binormal deltas are
    preserved by the parser but are outside this first application slice.
    """
    if isinstance(weight, bool) or not isinstance(weight, (int, float)) or not math.isfinite(weight):
        raise RiggingError("Viewer morph weight must be finite")
    morph = next((item for item in mesh.morphs if item.name == morph_name), None)
    if morph is None:
        raise RiggingError(f"Viewer mesh has no morph named {morph_name!r}")
    positions = [list(position) for position in mesh.positions]
    normals = [list(normal) for normal in mesh.normals]
    uvs = [list(uv) for uv in mesh.uvs]
    for index, dp, dn, duv in zip(morph.vertex_indices, morph.position_deltas,
                                  morph.normal_deltas, morph.uv_deltas):
        for axis in range(3):
            positions[index][axis] += dp[axis] * weight
            normals[index][axis] += dn[axis] * weight * NORMAL_SOFTEN_FACTOR
        for axis in range(2):
            uvs[index][axis] += duv[axis] * weight
    normalized_normals = []
    for normal in normals:
        length = math.sqrt(sum(component * component for component in normal))
        normalized_normals.append(tuple(component / length for component in normal)
                                  if length > 1e-30 else (0.0, 0.0, 1.0))
    return tuple(tuple(value) for value in positions), tuple(normalized_normals), tuple(tuple(value) for value in uvs)


def build_big_brow_reference_preview(weight: float) -> ViewerReferencePreview:
    """Build an immutable Big_Brow preview from the pinned head only."""
    from .avatar_shape import validate_shape_values

    validate_shape_values({"20001": weight}, "female")
    mesh = pinned_head_mesh()
    positions, _normals, _uvs = apply_viewer_morph(mesh, "Big_Brow", weight)
    return ViewerReferencePreview(
        REFERENCE_ID, "avatar_head.llm", "20001", "Big_Brow", float(weight),
        positions, mesh.faces,
    )


@lru_cache(maxsize=1)
def pinned_head_mesh() -> ViewerMesh:
    path = Path(__file__).with_name("data") / "viewer" / "avatar_head.llm"
    try:
        return parse_viewer_llm(path.read_bytes())
    except OSError as exc:
        raise RiggingError(f"Pinned Viewer head morph data is unavailable: {exc}") from exc
