# SPDX-License-Identifier: GPL-2.0-or-later
"""Pinned Second Life `.llm` reference parser and surface-morph preview data.

This reads pinned standard-mesh geometry, stored header/skin metadata, and
sparse morph channels. Preview application remains limited to copied vertex
attributes; neutral skinning consumes verified base-mesh weights and pivots
only in detached preview positions. Header transforms are not evaluated.
This does not alter imported meshes, skin binds, or skeleton metadata.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from functools import lru_cache
import hashlib
import json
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
MAX_JOINT_NAMES = 256
MAX_TOTAL_MORPH_VERTICES = 1_000_000
NORMAL_SOFTEN_FACTOR = 0.65
REFERENCE_MESH_CATALOG = "reference_mesh_catalog.json"


@dataclass(frozen=True)
class ViewerMorph:
    name: str
    vertex_indices: tuple[int, ...]
    position_deltas: tuple[tuple[float, float, float], ...]
    normal_deltas: tuple[tuple[float, float, float], ...]
    binormal_deltas: tuple[tuple[float, float, float], ...]
    uv_deltas: tuple[tuple[float, float], ...]


@dataclass(frozen=True)
class ViewerMeshTransform:
    """Transform values stored in one pinned Linden mesh header.

    `stored_rotation_order` is preserved verbatim. The pinned Viewer reader
    currently overrides that byte to order zero before creating its rotation.
    """

    position: tuple[float, float, float]
    rotation: tuple[float, float, float]
    stored_rotation_order: int
    scale: tuple[float, float, float]


@dataclass(frozen=True)
class ViewerMesh:
    transform: ViewerMeshTransform
    has_weights: bool
    has_detail_uvs: bool
    positions: tuple[tuple[float, float, float], ...]
    normals: tuple[tuple[float, float, float], ...]
    binormals: tuple[tuple[float, float, float], ...]
    uvs: tuple[tuple[float, float], ...]
    detail_uvs: tuple[tuple[float, float], ...]
    vertex_weights: tuple[float, ...]
    faces: tuple[tuple[int, int, int], ...]
    joint_names: tuple[str, ...]
    morphs: tuple[ViewerMorph, ...]
    source_sha256: str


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
    skin_mode: str = "raw"
    morph_parameters: tuple[tuple[str, str, float], ...] = ()
    driver_morph_parameters: tuple[tuple[str, str, float], ...] = ()
    driver_excluded_parameters: tuple[str, ...] = ()
    instance_name: str | None = None


@dataclass(frozen=True)
class ViewerReferenceAssemblyPreview:
    """Temporary collection of independently verified weighted mesh previews."""

    reference_id: str
    lod: int
    parts: tuple[ViewerReferencePreview, ...]

    @property
    def mesh_name(self) -> str:
        return f"assembled LOD {self.lod}"


@dataclass(frozen=True)
class ViewerReferenceMorphOption:
    parameter_id: str
    name: str
    minimum: float
    maximum: float
    default: float


@dataclass(frozen=True)
class ViewerDriverSourceOption:
    parameter_id: str
    name: str
    minimum: float
    maximum: float
    default: float


@dataclass(frozen=True)
class ViewerReferenceMeshOption:
    file_name: str
    mesh_types: tuple[str, ...]
    vertices: int
    faces: int
    lod: int = 0
    reference_mesh: str | None = None


@dataclass(frozen=True)
class ViewerLodMesh:
    file_name: str
    reference_mesh: str
    transform: ViewerMeshTransform
    has_weights: bool
    has_detail_uvs: bool
    faces: tuple[tuple[int, int, int], ...]
    source_sha256: str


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
    """Parse immutable geometry, stored transform/skin metadata, and morphs."""
    r = _Reader(data)
    if r.take(24).rstrip(b"\0") != HEADER:
        raise RiggingError("Viewer mesh is not Linden Binary Mesh 1.0")
    has_weights, has_detail_uvs = r.unpack("<BB")
    if has_weights not in (0, 1) or has_detail_uvs not in (0, 1):
        raise RiggingError("Viewer mesh header flags are invalid")
    transform = ViewerMeshTransform(
        r.unpack("<fff"), r.unpack("<fff"), r.unpack("<B")[0], r.unpack("<fff"),
    )
    vertex_count, = r.unpack("<H")
    if vertex_count == 0 or vertex_count > MAX_VERTICES:
        raise RiggingError("Viewer mesh vertex count is outside the supported bound")
    positions = r.vecs(vertex_count, 3)
    normals = r.vecs(vertex_count, 3)
    binormals = r.vecs(vertex_count, 3)
    uvs = r.vecs(vertex_count, 2)
    detail_uvs = r.vecs(vertex_count, 2) if has_detail_uvs else ()
    vertex_weights = tuple(r.unpack("<f")[0] for _ in range(vertex_count)) if has_weights else ()

    face_count, = r.unpack("<H")
    if face_count > MAX_FACES:
        raise RiggingError("Viewer mesh face count is outside the supported bound")
    faces = tuple(r.unpack("<HHH") for _ in range(face_count))
    if any(index >= vertex_count for face in faces for index in face):
        raise RiggingError("Viewer mesh face index is out of range")
    joint_names: list[str] = []
    if has_weights:
        joint_count, = r.unpack("<H")
        if joint_count > MAX_JOINT_NAMES:
            raise RiggingError("Viewer mesh joint count is outside the supported bound")
        for _ in range(joint_count):
            raw_name = r.take(64)
            try:
                name = raw_name.split(b"\0", 1)[0].decode("ascii", errors="strict")
            except UnicodeDecodeError as exc:
                raise RiggingError("Viewer mesh contains a non-ASCII joint name") from exc
            if not name:
                raise RiggingError("Viewer mesh contains an empty joint name")
            joint_names.append(name)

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
    return ViewerMesh(
        transform, bool(has_weights), bool(has_detail_uvs), positions, normals,
        binormals, uvs, detail_uvs, vertex_weights, faces, tuple(joint_names),
        tuple(morphs), hashlib.sha256(data).hexdigest(),
    )


def parse_viewer_lod_llm(
    data: bytes, *, file_name: str, reference_mesh: str, reference_vertex_count: int,
) -> ViewerLodMesh:
    """Parse a pinned face-only LOD mesh against its explicit Viewer reference."""
    if isinstance(reference_vertex_count, bool) or not isinstance(reference_vertex_count, int):
        raise RiggingError("Viewer LOD reference vertex count is invalid")
    if not 0 < reference_vertex_count <= MAX_VERTICES:
        raise RiggingError("Viewer LOD reference vertex count is outside the supported bound")
    r = _Reader(data)
    if r.take(24).rstrip(b"\0") != HEADER:
        raise RiggingError("Viewer LOD mesh is not Linden Binary Mesh 1.0")
    has_weights, has_detail_uvs = r.unpack("<BB")
    if has_detail_uvs not in (0, 1) or has_weights not in (0, 1):
        raise RiggingError("Viewer LOD mesh header flags are invalid")
    transform = ViewerMeshTransform(
        r.unpack("<fff"), r.unpack("<fff"), r.unpack("<B")[0], r.unpack("<fff"),
    )
    face_count, = r.unpack("<H")
    if face_count == 0 or face_count > MAX_FACES:
        raise RiggingError("Viewer LOD face count is outside the supported bound")
    faces = tuple(r.unpack("<HHH") for _ in range(face_count))
    if any(index >= reference_vertex_count for face in faces for index in face):
        raise RiggingError("Viewer LOD face index is outside its explicit reference mesh")
    if has_weights:
        joint_count, = r.unpack("<H")
        if joint_count != 0:
            raise RiggingError("Viewer face-only LOD unexpectedly contains joint names")
    if r.take(64).split(b"\0", 1)[0] != b"End Morphs":
        raise RiggingError("Viewer LOD mesh trailer is invalid")
    remap_count, = r.unpack("<i")
    if remap_count != 0 or r.at != len(data):
        raise RiggingError("Viewer LOD mesh contains unsupported trailing data")
    return ViewerLodMesh(
        file_name, reference_mesh, transform, bool(has_weights),
        bool(has_detail_uvs), faces, hashlib.sha256(data).hexdigest(),
    )


def apply_viewer_morphs(
    mesh: ViewerMesh,
    morph_targets: tuple[tuple[str, float], ...],
):
    """Apply uniquely named target deltas to detached copies of base arrays."""
    if not isinstance(morph_targets, (tuple, list)):
        raise RiggingError("Viewer morph targets must be a sequence")
    morphs = {item.name: item for item in mesh.morphs}
    seen_names = set()
    positions = [list(position) for position in mesh.positions]
    scaled_normals = [list(normal) for normal in mesh.normals]
    uvs = [list(uv) for uv in mesh.uvs]
    touched_normals = set()
    for target in morph_targets:
        if not isinstance(target, (tuple, list)) or len(target) != 2:
            raise RiggingError("Viewer morph target entries must contain a name and weight")
        morph_name, weight = target
        if (not isinstance(morph_name, str) or morph_name in seen_names
                or morph_name not in morphs):
            raise RiggingError(f"Viewer morph target is unknown or duplicated: {morph_name!r}")
        if (isinstance(weight, bool) or not isinstance(weight, (int, float))
                or not math.isfinite(weight)):
            raise RiggingError("Viewer morph weight must be finite")
        seen_names.add(morph_name)
        if weight == 0:
            continue
        morph = morphs[morph_name]
        for index, dp, dn, duv in zip(morph.vertex_indices, morph.position_deltas,
                                      morph.normal_deltas, morph.uv_deltas):
            for axis in range(3):
                positions[index][axis] += dp[axis] * weight
                scaled_normals[index][axis] += dn[axis] * weight * NORMAL_SOFTEN_FACTOR
            for axis in range(2):
                uvs[index][axis] += duv[axis] * weight
            touched_normals.add(index)
    normals = [list(normal) for normal in mesh.normals]
    for index in touched_normals:
        normal = scaled_normals[index]
        length = math.sqrt(sum(component * component for component in normal))
        normals[index] = (tuple(component / length for component in normal)
                          if length > 1e-30 else (0.0, 0.0, 1.0))
    return (tuple(tuple(value) for value in positions),
            tuple(tuple(value) for value in normals),
            tuple(tuple(value) for value in uvs))


def apply_viewer_morph(mesh: ViewerMesh, morph_name: str, weight: float):
    """Compatibility wrapper for one source-backed target application."""
    return apply_viewer_morphs(mesh, ((morph_name, weight),))


@lru_cache(maxsize=1)
def _reference_mesh_catalog() -> dict:
    path = Path(__file__).with_name("data") / "viewer" / REFERENCE_MESH_CATALOG
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise RiggingError(f"Pinned Viewer reference mesh catalog is unavailable: {exc}") from exc
    if document.get("viewer_revision") != REFERENCE_ID.removeprefix("secondlife-avatar_lad-"):
        raise RiggingError("Pinned Viewer reference mesh catalog has an unexpected source revision")
    if not isinstance(document.get("meshes"), list):
        raise RiggingError("Pinned Viewer reference mesh catalog is malformed")
    return document


def pinned_viewer_reference_meshes() -> tuple[ViewerReferenceMeshOption, ...]:
    """List individually previewable, hash-verified pinned Viewer meshes."""
    records = {item.get("file_name"): item for item in _reference_mesh_catalog()["meshes"]
               if isinstance(item, dict)}
    order = (
        "avatar_head.llm", "avatar_hair.llm", "avatar_eyelashes.llm",
        "avatar_upper_body.llm", "avatar_lower_body.llm", "avatar_eye.llm", "avatar_skirt.llm",
    )
    result = []
    for file_name in order:
        record = records.get(file_name)
        if record is None:
            continue
        mesh = pinned_viewer_mesh(file_name)
        if (len(mesh.positions) != record.get("vertices")
                or len(mesh.faces) != record.get("faces")):
            raise RiggingError(f"Pinned Viewer mesh catalog geometry mismatch: {file_name}")
        result.append(ViewerReferenceMeshOption(
            file_name, tuple(record.get("mesh_types", ())),
            len(mesh.positions), len(mesh.faces),
        ))
    if not result or result[0].file_name != "avatar_head.llm":
        raise RiggingError("Pinned Viewer reference mesh catalog has no verified avatar head")
    return tuple(result)


def pinned_viewer_reference_lod_meshes(lod: int = 1) -> tuple[ViewerReferenceMeshOption, ...]:
    """List exact face sets for one LOD with explicit pinned Viewer base references."""
    if isinstance(lod, bool) or not isinstance(lod, int) or lod < 1:
        raise RiggingError("Viewer LOD number is invalid")
    lod_number = lod
    result = []
    for record in _reference_mesh_catalog().get("lod_meshes", []):
        if not isinstance(record, dict):
            raise RiggingError("Pinned Viewer LOD catalog is malformed")
        if record.get("lod") != lod_number:
            continue
        if not isinstance(record.get("reference_mesh"), str):
            raise RiggingError("Pinned Viewer LOD catalog is malformed")
        lod_mesh = pinned_viewer_lod_mesh(record["file_name"])
        reference = pinned_viewer_mesh(lod_mesh.reference_mesh)
        result.append(ViewerReferenceMeshOption(
            lod_mesh.file_name, tuple(record.get("mesh_types", ())),
            len(reference.positions), len(lod_mesh.faces), lod_number, lod_mesh.reference_mesh,
        ))
    return tuple(result)


def pinned_viewer_reference_lod_number(mesh_name: str) -> int:
    """Return the catalog LOD for a verified standard or face-only mesh."""
    if any(item.get("file_name") == mesh_name for item in _reference_mesh_catalog()["meshes"]):
        return 0
    record = next((item for item in _reference_mesh_catalog().get("lod_meshes", [])
                   if isinstance(item, dict) and item.get("file_name") == mesh_name), None)
    if record is None or type(record.get("lod")) is not int or record["lod"] not in {1, 2, 3}:
        raise RiggingError(f"Viewer reference mesh is not an available pinned LOD: {mesh_name!r}")
    pinned_viewer_lod_mesh(mesh_name)
    return record["lod"]


def pinned_viewer_reference_assembly_meshes(lod: int) -> tuple[ViewerReferenceMeshOption, ...]:
    """List hash-verified weighted mesh references available for one LOD."""
    if isinstance(lod, bool) or not isinstance(lod, int) or lod not in {0, 1, 2, 3}:
        raise RiggingError("Viewer assembled reference LOD must be between zero and three")
    from .viewer_skinning import SKINNED_REFERENCE_MESHES

    base_options = {item.file_name: item for item in pinned_viewer_reference_meshes()}
    if lod == 0:
        return tuple(base_options[name] for name in SKINNED_REFERENCE_MESHES
                     if name in base_options)
    options = pinned_viewer_reference_lod_meshes(lod)
    by_reference = {item.reference_mesh: item for item in options}
    return tuple(by_reference[name] for name in SKINNED_REFERENCE_MESHES
                 if name in by_reference)


def pinned_viewer_eye_attachment_transforms() -> dict[str, tuple[float, float, float]]:
    """Return pinned neutral avatar-local translations for both LOD 0 eyes.

    Viewer attaches the unweighted left and right eye meshes to their named
    skeleton joints. The verified LOD 0 eye mesh header is identity, so the
    mesh-joint world translation is the skeleton joint world translation.
    This intentionally rejects changed/non-neutral transforms rather than
    guessing at a rotation or scale convention.
    """
    from .skeleton_compatibility import viewer_skeleton_reference, _multiply, _reference_matrix

    mesh = pinned_viewer_mesh("avatar_eye.llm")
    if (mesh.has_weights or mesh.transform.position != (0.0, 0.0, 0.0)
            or mesh.transform.rotation != (0.0, 0.0, 0.0)
            or mesh.transform.scale != (1.0, 1.0, 1.0)):
        raise RiggingError("Pinned eye mesh header is not the verified identity transform")
    skeleton = viewer_skeleton_reference()
    if skeleton.get("viewer_revision") != "6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7":
        raise RiggingError("Pinned Viewer eye skeleton revision does not match")
    records = {item.get("name"): item for item in skeleton.get("bones", ())
               if isinstance(item, dict)}
    if not {"mPelvis", "mHead", "mEyeLeft", "mEyeRight"} <= records.keys():
        raise RiggingError("Pinned Viewer eye attachment joints are incomplete")
    if records["mHead"].get("parent") != "mNeck" or any(
            records[side].get("parent") != "mHead" for side in ("mEyeLeft", "mEyeRight")):
        raise RiggingError("Pinned Viewer eye attachment hierarchy is ambiguous")
    records["mPelvis"] = dict(records["mPelvis"], parent="mRoot")
    records["mRoot"] = {
        "name": "mRoot", "parent": None, "position": (0.0, 0.0, 0.0),
        "rotation_degrees": (0.0, 0.0, 0.0), "scale": (1.0, 1.0, 1.0),
    }
    world: dict[str, tuple[tuple[float, ...], ...]] = {}

    def joint_world(name: str):
        if name in world:
            return world[name]
        record = records.get(name)
        if record is None:
            raise RiggingError(f"Pinned Viewer eye transform is missing joint {name!r}")
        position = _eye_vector(record.get("position"), "eye joint position")
        rotation = _eye_vector(record.get("rotation_degrees"), "eye joint rotation")
        scale = _eye_vector(record.get("scale"), "eye joint scale")
        if (any(abs(value) > 1e-12 for value in rotation)
                or any(abs(value - 1.0) > 1e-12 for value in scale)):
            raise RiggingError("Pinned Viewer eye transform requires unsupported neutral rotation or scale")
        local = _reference_matrix(position, rotation, scale)
        parent = record.get("parent")
        result = _multiply(joint_world(parent), local) if parent else local
        world[name] = result
        return result

    return {
        "left": tuple(joint_world("mEyeLeft")[axis][3] for axis in range(3)),
        "right": tuple(joint_world("mEyeRight")[axis][3] for axis in range(3)),
    }


def _eye_vector(values, field: str) -> tuple[float, float, float]:
    if (not isinstance(values, (tuple, list)) or len(values) != 3
            or any(type(value) not in (int, float) or not math.isfinite(value)
                   for value in values)):
        raise RiggingError(f"Pinned Viewer {field} must contain three finite numbers")
    return tuple(float(value) for value in values)


def _pinned_eye_morph_targets(
    side: str, morph_targets: tuple[tuple[str, float], ...], generated_weights: dict[str, float],
):
    mesh_record = next((item for item in _reference_mesh_catalog()["meshes"]
                        if item.get("file_name") == "avatar_eye.llm"), None)
    expected_type = {"left": "eyeBallLeftMesh", "right": "eyeBallRightMesh"}.get(side)
    if mesh_record is None or expected_type is None:
        raise RiggingError("Pinned Viewer eye side is unsupported")
    ids = {str(item.get("parameter_id")) for item in mesh_record.get("morphs", ())
           if item.get("mesh_type") == expected_type}
    if not ids:
        raise RiggingError(f"Pinned Viewer {side} eye morph mapping is unavailable")
    default_id = min(ids, key=int)
    manual = tuple((str(parameter_id), weight) for parameter_id, weight in morph_targets
                   if str(parameter_id) in ids)
    if len(manual) > 1:
        raise RiggingError(f"Pinned Viewer {side} eye has multiple controls for one payload")
    generated = tuple(
        (str(parameter_id), weight) for parameter_id, weight in generated_weights.items()
        if str(parameter_id) in ids
    )
    if manual:
        return manual, (), (), default_id
    options_by_id = {item.parameter_id: item for item in pinned_viewer_morph_options("avatar_eye.llm")}
    valid_generated = tuple((parameter_id, weight) for parameter_id, weight in generated
                            if (type(weight) in (int, float) and math.isfinite(weight)
                                and parameter_id in options_by_id
                                and options_by_id[parameter_id].minimum <= weight
                                <= options_by_id[parameter_id].maximum))
    invalid_generated = tuple(parameter_id for parameter_id, _weight in generated
                              if parameter_id not in {item[0] for item in valid_generated})
    if len(valid_generated) == 1:
        return (), valid_generated, invalid_generated, default_id
    excluded = tuple(parameter_id for parameter_id, _weight in generated)
    return (), (), excluded, default_id


def pinned_viewer_reference_base_name(mesh_name: str) -> str:
    """Return only an LOD base explicitly named by the pinned catalog/XML."""
    lod_record = next((item for item in _reference_mesh_catalog().get("lod_meshes", [])
                       if isinstance(item, dict) and item.get("file_name") == mesh_name), None)
    if lod_record is not None:
        reference = lod_record.get("reference_mesh")
        if not isinstance(reference, str):
            raise RiggingError(f"Pinned Viewer LOD has no explicit base reference: {mesh_name}")
        return reference
    if any(item.get("file_name") == mesh_name for item in _reference_mesh_catalog()["meshes"]):
        return mesh_name
    raise RiggingError(f"Viewer reference mesh is not allowlisted: {mesh_name!r}")


@lru_cache(maxsize=8)
def pinned_viewer_lod_mesh(mesh_name: str) -> ViewerLodMesh:
    """Load a hash-verified face-only LOD and validate it against its declared base."""
    record = next((item for item in _reference_mesh_catalog().get("lod_meshes", [])
                   if isinstance(item, dict) and item.get("file_name") == mesh_name), None)
    if record is None:
        raise RiggingError(f"Viewer LOD mesh is not allowlisted: {mesh_name!r}")
    reference_name = record.get("reference_mesh")
    if not isinstance(reference_name, str):
        raise RiggingError(f"Pinned Viewer LOD has no explicit base reference: {mesh_name}")
    reference = pinned_viewer_mesh(reference_name)
    path = Path(__file__).with_name("data") / "viewer" / mesh_name
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise RiggingError(f"Pinned Viewer LOD mesh is unavailable ({mesh_name}): {exc}") from exc
    if (len(raw) != record.get("size_bytes")
            or hashlib.sha256(raw).hexdigest() != record.get("sha256")):
        raise RiggingError(f"Pinned Viewer LOD bytes do not match the reference catalog: {mesh_name}")
    lod = parse_viewer_lod_llm(
        raw, file_name=mesh_name, reference_mesh=reference_name,
        reference_vertex_count=len(reference.positions),
    )
    if len(lod.faces) != record.get("faces"):
        raise RiggingError(f"Pinned Viewer LOD catalog face count mismatch: {mesh_name}")
    return lod


def pinned_viewer_morph_options(mesh_name: str) -> tuple[ViewerReferenceMorphOption, ...]:
    """Return exact pinned param_morph IDs whose unmasked payload exists in a mesh."""
    mesh_name = pinned_viewer_reference_base_name(mesh_name)
    record = next((item for item in _reference_mesh_catalog()["meshes"]
                   if item.get("file_name") == mesh_name), None)
    if record is None:
        raise RiggingError(f"Viewer reference mesh is not allowlisted: {mesh_name!r}")
    mesh = pinned_viewer_mesh(mesh_name)
    payload_names = {morph.name for morph in mesh.morphs}
    options = []
    seen_ids = set()
    for item in record.get("morphs", []):
        try:
            parameter_id = str(item["parameter_id"])
            name = str(item["name"])
            minimum = float(item["minimum"])
            maximum = float(item["maximum"])
            default = float(item["default"])
        except (KeyError, TypeError, ValueError) as exc:
            raise RiggingError(f"Pinned Viewer morph catalog is malformed for {mesh_name}") from exc
        if (parameter_id in seen_ids or name not in payload_names
                or not all(math.isfinite(value) for value in (minimum, maximum, default))
                or not minimum <= default <= maximum):
            raise RiggingError(f"Pinned Viewer morph mapping is invalid for {mesh_name}: {name}")
        seen_ids.add(parameter_id)
        options.append(ViewerReferenceMorphOption(
            parameter_id, name, minimum, maximum, default,
        ))
    return tuple(options)


@lru_cache(maxsize=8)
def pinned_viewer_mesh(mesh_name: str) -> ViewerMesh:
    """Read one allowlisted reference mesh and verify its pinned Viewer bytes."""
    record = next((item for item in _reference_mesh_catalog()["meshes"]
                   if item.get("file_name") == mesh_name), None)
    if record is None:
        raise RiggingError(f"Viewer reference mesh is not allowlisted: {mesh_name!r}")
    path = Path(__file__).with_name("data") / "viewer" / mesh_name
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise RiggingError(f"Pinned Viewer mesh is unavailable ({mesh_name}): {exc}") from exc
    if (len(raw) != record.get("size_bytes")
            or hashlib.sha256(raw).hexdigest() != record.get("sha256")):
        raise RiggingError(f"Pinned Viewer mesh bytes do not match the reference catalog: {mesh_name}")
    mesh = parse_viewer_llm(raw)
    payload_names = {morph.name for morph in mesh.morphs}
    if not payload_names:
        raise RiggingError(f"Pinned Viewer mesh has no morph payloads: {mesh_name}")
    return mesh


def pinned_head_morph_options() -> tuple[ViewerReferenceMorphOption, ...]:
    """Compatibility helper for the pinned head morph selector."""
    return pinned_viewer_morph_options("avatar_head.llm")


def pinned_viewer_driver_source_options(
    mesh_name: str, sex: str,
) -> tuple[ViewerDriverSourceOption, ...]:
    """List source parameters whose sex-valid driver paths reach exact mesh payloads."""
    if sex not in {"female", "male"}:
        raise RiggingError("Viewer driver source sex must be female or male")
    from .avatar_shape import _driver_graph, driver_edges, parameter_catalog

    options = pinned_viewer_morph_options(mesh_name)
    payload_counts: dict[str, int] = {}
    for option in options:
        payload_counts[option.name] = payload_counts.get(option.name, 0) + 1
    catalog = parameter_catalog()

    def unique_variant(parameter_id: str):
        variants = [item for item in catalog.get(parameter_id, [])
                    if item.get("sex", "both") in {"both", sex}]
        signatures = {(item.get("minimum"), item.get("maximum"), item.get("default"))
                      for item in variants}
        return variants[0] if len(signatures) == 1 and variants else None

    payload_ids = {
        option.parameter_id for option in options
        if payload_counts.get(option.name) == 1 and unique_variant(option.parameter_id) is not None
    }
    graph, conflicts, _ordered = _driver_graph(driver_edges())
    reverse: dict[str, set[str]] = {}
    for source, outgoing in graph.items():
        for edge in outgoing:
            if edge.get("source_sex", "both") not in {"both", sex}:
                continue
            target = edge.get("target")
            if target not in conflicts:
                reverse.setdefault(target, set()).add(source)
    pending = [parameter_id for parameter_id in payload_ids if parameter_id not in conflicts]
    reaching_sources: set[str] = set()
    while pending:
        target = pending.pop()
        for source in reverse.get(target, ()):
            if (source not in conflicts and unique_variant(source) is not None
                    and source not in reaching_sources):
                reaching_sources.add(source)
                pending.append(source)
    result = []
    for parameter_id in sorted(reaching_sources, key=int):
        definition = unique_variant(parameter_id)
        if definition is None:
            continue
        minimum, maximum, default = (definition.get("minimum"), definition.get("maximum"),
                                     definition.get("default"))
        if (any(isinstance(value, bool) or not isinstance(value, (int, float))
                or not math.isfinite(value) for value in (minimum, maximum, default))
                or minimum > maximum):
            continue
        result.append(ViewerDriverSourceOption(
            parameter_id, str(definition.get("label") or definition.get("name") or parameter_id),
            float(minimum), float(maximum), float(default),
        ))
    return tuple(result)


def resolve_viewer_driver_morph_targets(
    mesh_name: str,
    generated_weights: dict[str, float],
    manual_targets: tuple[tuple[str, float], ...] = (),
) -> tuple[tuple[str, float], ...]:
    """Select exact, unique mesh payloads for outputs from the pinned driver evaluator.

    Manual selections own their parameter IDs and payload names. Driver outputs
    with missing payloads, duplicate payload aliases, or invalid weights fail
    closed and are omitted; this function does not evaluate or clamp drivers.
    """
    if not isinstance(generated_weights, dict):
        raise RiggingError("Viewer driver outputs must be a parameter mapping")
    options = pinned_viewer_morph_options(mesh_name)
    by_id = {item.parameter_id: item for item in options}
    name_counts: dict[str, int] = {}
    for item in options:
        name_counts[item.name] = name_counts.get(item.name, 0) + 1
    manual_ids: set[str] = set()
    manual_names: set[str] = set()
    for target in manual_targets:
        if not isinstance(target, (tuple, list)) or len(target) != 2:
            raise RiggingError("Viewer manual morph entries must contain an ID and weight")
        option = by_id.get(str(target[0]))
        if option is not None:
            manual_ids.add(option.parameter_id)
            manual_names.add(option.name)
    selected: list[tuple[str, float]] = []
    seen_names: set[str] = set()
    for parameter_id, weight in generated_weights.items():
        option = by_id.get(str(parameter_id))
        if (option is None or name_counts.get(option.name) != 1
                or option.parameter_id in manual_ids or option.name in manual_names
                or option.name in seen_names):
            continue
        if (isinstance(weight, bool) or not isinstance(weight, (int, float))
                or not math.isfinite(weight)
                or not option.minimum <= weight <= option.maximum):
            continue
        selected.append((option.parameter_id, float(weight)))
        seen_names.add(option.name)
    return tuple(selected)


def build_viewer_reference_preview(
    parameter_id: str, weight: float, *, mesh_name: str = "avatar_head.llm",
    skin_neutral: bool = False,
    morph_targets: tuple[tuple[str, float], ...] | None = None,
    driver_morph_targets: tuple[tuple[str, float], ...] = (),
    driver_excluded_parameters: tuple[str, ...] = (),
) -> ViewerReferencePreview:
    """Build an immutable preview for one exact mesh, catalog ID, and payload."""
    options = pinned_viewer_morph_options(mesh_name)
    options_by_id = {item.parameter_id: item for item in options}
    requested = ((parameter_id, weight),) if morph_targets is None else morph_targets
    if not isinstance(requested, (tuple, list)):
        raise RiggingError("Viewer preview morph targets must be a sequence")
    selected_options = []
    seen_ids = set()
    seen_names = set()
    for target in requested:
        if not isinstance(target, (tuple, list)) or len(target) != 2:
            raise RiggingError("Viewer preview morph entries must contain an ID and weight")
        selected_id, selected_weight = target
        option = options_by_id.get(str(selected_id))
        if option is None:
            raise RiggingError(
                f"Viewer mesh {mesh_name!r} has no unambiguous morph parameter {selected_id!r}"
            )
        if option.parameter_id in seen_ids:
            raise RiggingError(f"Viewer morph parameter {option.parameter_id} is duplicated")
        if option.name in seen_names:
            raise RiggingError(
                f"Viewer payload {option.name!r} has multiple selected parameter IDs"
            )
        if (isinstance(selected_weight, bool) or not isinstance(selected_weight, (int, float))
                or not math.isfinite(selected_weight)):
            raise RiggingError("Viewer morph weight must be finite")
        if not option.minimum <= selected_weight <= option.maximum:
            raise RiggingError(
                f"Viewer morph weight is outside {option.name} range "
                f"[{option.minimum:g}, {option.maximum:g}]"
            )
        seen_ids.add(option.parameter_id)
        seen_names.add(option.name)
        selected_options.append((option, float(selected_weight)))
    source_mesh_name = pinned_viewer_reference_base_name(mesh_name)
    mesh = pinned_viewer_mesh(source_mesh_name)
    driver_options = []
    for driver_id, driver_weight in driver_morph_targets:
        option = options_by_id.get(str(driver_id))
        if (option is None or option.name in seen_names or option.parameter_id in seen_ids
                or (isinstance(driver_weight, bool)
                    or not isinstance(driver_weight, (int, float))
                    or not math.isfinite(driver_weight))
                or not option.minimum <= driver_weight <= option.maximum):
            raise RiggingError(f"Viewer driver target {driver_id!r} is invalid for {mesh_name!r}")
        if sum(item.name == option.name for item in options) != 1:
            raise RiggingError(f"Viewer driver payload {option.name!r} is ambiguous")
        seen_ids.add(option.parameter_id)
        seen_names.add(option.name)
        driver_options.append((option, float(driver_weight)))
    selected_targets = tuple((option.parameter_id, option.name, selected_weight)
                             for option, selected_weight in selected_options)
    selected_driver_targets = tuple((option.parameter_id, option.name, selected_weight)
                                    for option, selected_weight in driver_options)
    all_targets = selected_targets + selected_driver_targets
    positions, _normals, _uvs = apply_viewer_morphs(
        mesh, tuple((name, selected_weight)
                    for _parameter_id, name, selected_weight in all_targets),
    )
    skin_mode = "raw"
    if skin_neutral:
        from .viewer_skinning import (
            SKINNED_REFERENCE_MESHES,
            SKINNED_REFERENCE_PREVIEW_MESHES,
            skin_pinned_viewer_neutral,
        )

        if mesh_name not in SKINNED_REFERENCE_PREVIEW_MESHES:
            raise RiggingError(f"Neutral Viewer skinning is unavailable for {mesh_name}")
        if mesh_name in SKINNED_REFERENCE_MESHES:
            if source_mesh_name != mesh_name:
                raise RiggingError(f"Viewer skin source mapping is ambiguous for {mesh_name}")
        else:
            # The pinned LOD is face-only. Its exact catalog reference selects
            # the weighted LOD 0 vertex data; no LOD correspondence is inferred.
            lod_mesh = pinned_viewer_lod_mesh(mesh_name)
            if lod_mesh.reference_mesh != source_mesh_name:
                raise RiggingError(f"Viewer LOD skin source mapping is ambiguous for {mesh_name}")
        positions = skin_pinned_viewer_neutral(mesh, positions)
        skin_mode = "viewer_neutral_palette"
    lod_record = next((item for item in _reference_mesh_catalog().get("lod_meshes", [])
                       if isinstance(item, dict) and item.get("file_name") == mesh_name), None)
    faces = pinned_viewer_lod_mesh(mesh_name).faces if lod_record else mesh.faces
    parameter_ids = ",".join(parameter_id for parameter_id, _name, _value in all_targets)
    parameter_names = ", ".join(name for _parameter_id, name, _value in all_targets)
    first_weight = all_targets[0][2] if all_targets else 0.0
    return ViewerReferencePreview(
        REFERENCE_ID, mesh_name, parameter_ids, parameter_names or "No morph targets",
        first_weight, positions, faces, skin_mode, all_targets, selected_driver_targets,
        tuple(driver_excluded_parameters),
    )


def build_viewer_reference_assembly_preview(
    lod: int, *, mesh_names: tuple[str, ...] | None = None,
    morph_targets: tuple[tuple[str, float], ...] = (),
    driver_generated_weights: dict[str, float] | None = None,
    driver_excluded_parameters: tuple[str, ...] = (),
    skin_neutral: bool = False,
    eye_sides: tuple[str, ...] | None = None,
) -> ViewerReferenceAssemblyPreview:
    """Build an isolated assembly from only exact weighted meshes at one LOD.

    Direct/manual targets use their exact pinned parameter IDs and weights on
    each selected mesh where that ID has a verified payload and valid range.
    Driver targets are independently resolved against each mesh's catalog.
    """
    available = pinned_viewer_reference_assembly_meshes(lod)
    available_by_name = {item.file_name: item for item in available}
    selected_names = tuple(item.file_name for item in available) if mesh_names is None else tuple(mesh_names)
    if not selected_names or len(set(selected_names)) != len(selected_names):
        raise RiggingError("Viewer assembly must select one or more unique weighted meshes")
    if any(name not in available_by_name for name in selected_names):
        raise RiggingError("Viewer assembly contains a mesh that is unavailable or unweighted at this LOD")
    if not isinstance(morph_targets, (tuple, list)):
        raise RiggingError("Viewer assembly morph targets must be a sequence")
    generated = {} if driver_generated_weights is None else driver_generated_weights
    if not isinstance(generated, dict):
        raise RiggingError("Viewer assembly driver outputs must be a parameter mapping")

    from .viewer_skinning import SKINNED_REFERENCE_PREVIEW_MESHES
    parts = []
    for mesh_name in selected_names:
        if mesh_name not in SKINNED_REFERENCE_PREVIEW_MESHES:
            raise RiggingError(f"Viewer assembly mesh is not supported for skinning: {mesh_name}")
        options = pinned_viewer_morph_options(mesh_name)
        options_by_id = {item.parameter_id: item for item in options}
        valid_manual = []
        manual_ids = set()
        manual_names = set()
        for item in morph_targets:
            if not isinstance(item, (tuple, list)) or len(item) != 2:
                raise RiggingError("Viewer assembly morph entries must contain an ID and weight")
            parameter_id, weight = str(item[0]), item[1]
            option = options_by_id.get(parameter_id)
            if option is None:
                continue
            if (isinstance(weight, bool) or not isinstance(weight, (int, float))
                    or not math.isfinite(weight)):
                raise RiggingError("Viewer assembly morph weight must be finite")
            if not option.minimum <= weight <= option.maximum:
                continue
            valid_manual.append((parameter_id, float(weight)))
            manual_ids.add(parameter_id)
            manual_names.add(option.name)

        resolved_drivers = resolve_viewer_driver_morph_targets(
            mesh_name, generated, tuple(valid_manual),
        )
        accepted_ids = {parameter_id for parameter_id, _weight in resolved_drivers}
        excluded = set(str(item) for item in driver_excluded_parameters)
        for parameter_id in generated:
            option = options_by_id.get(str(parameter_id))
            if (str(parameter_id) not in accepted_ids and str(parameter_id) not in manual_ids
                    and (option is None or option.name not in manual_names)):
                excluded.add(str(parameter_id))
        first_option = options[0]
        parts.append(build_viewer_reference_preview(
            first_option.parameter_id, first_option.default, mesh_name=mesh_name,
            skin_neutral=skin_neutral, morph_targets=tuple(valid_manual),
            driver_morph_targets=resolved_drivers,
            driver_excluded_parameters=tuple(sorted(excluded)),
        ))
    selected_eye_sides = (
        ("left", "right") if lod == 0 else ()
    ) if eye_sides is None else tuple(eye_sides)
    if (len(set(selected_eye_sides)) != len(selected_eye_sides)
            or any(side not in {'left', 'right'} for side in selected_eye_sides)
            or (lod != 0 and selected_eye_sides)):
        raise RiggingError("Pinned Viewer eyes are available only as unique LOD 0 instances")
    if selected_eye_sides:
        transforms = pinned_viewer_eye_attachment_transforms()
        for side in selected_eye_sides:
            side_targets, side_drivers, side_excluded, default_id = _pinned_eye_morph_targets(
                side, tuple(morph_targets), generated,
            )
            driver_targets = tuple((parameter_id, weight) for parameter_id, weight in side_drivers)
            effective_targets = side_targets or driver_targets
            eye = build_viewer_reference_preview(
                default_id, 0.0, mesh_name="avatar_eye.llm", morph_targets=effective_targets,
            )
            if side_drivers:
                driver_parameters = tuple((parameter_id, "Eyeball_Size", float(weight))
                                          for parameter_id, weight in side_drivers)
                eye = replace(
                    eye, morph_parameters=(), driver_morph_parameters=driver_parameters,
                    parameter_id=driver_parameters[0][0], parameter_name="Eyeball_Size",
                    weight=driver_parameters[0][2],
                )
            if side_excluded:
                eye = replace(eye, driver_excluded_parameters=tuple(sorted(set(
                    eye.driver_excluded_parameters + side_excluded
                ))))
            translation = transforms[side]
            positioned = tuple(tuple(vertex[axis] + translation[axis] for axis in range(3))
                               for vertex in eye.positions)
            parts.append(replace(eye, positions=positioned, instance_name=f"eye_{side}"))
    return ViewerReferenceAssemblyPreview(REFERENCE_ID, lod, tuple(parts))


def build_big_brow_reference_preview(weight: float) -> ViewerReferencePreview:
    """Compatibility wrapper for the original ID 20001 reference target."""
    return build_viewer_reference_preview("20001", weight)


@lru_cache(maxsize=1)
def pinned_head_mesh() -> ViewerMesh:
    """Compatibility helper for the pinned Viewer head base mesh."""
    return pinned_viewer_mesh("avatar_head.llm")
