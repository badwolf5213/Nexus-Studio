"""Source-formula neutral skinning for pinned Viewer reference meshes.

This module consumes only verified Viewer reference data and returns detached
positions. It does not read or modify scene bindings or imported meshes.
"""

from __future__ import annotations

from dataclasses import dataclass
import math

from .rigging import RiggingError
from .skeleton_compatibility import (
    _multiply,
    _reference_matrix,
    viewer_skeleton_reference,
    viewer_skeleton_skin_reference,
)
from .viewer_morphs import ViewerMesh, pinned_viewer_mesh

MAX_VIEWER_SKIN_PALETTE = 15
SKINNED_REFERENCE_MESHES = (
    "avatar_head.llm",
    "avatar_hair.llm",
    "avatar_eyelashes.llm",
    "avatar_upper_body.llm",
    "avatar_lower_body.llm",
    "avatar_skirt.llm",
)
SKINNED_REFERENCE_LOD_MESHES = (
    "avatar_head_1.llm", "avatar_hair_1.llm", "avatar_lower_body_1.llm",
    "avatar_skirt_1.llm", "avatar_upper_body_1.llm",
    "avatar_head_2.llm", "avatar_hair_2.llm", "avatar_lower_body_2.llm",
    "avatar_skirt_2.llm", "avatar_upper_body_2.llm",
    "avatar_head_3.llm", "avatar_hair_3.llm", "avatar_lower_body_3.llm",
    "avatar_skirt_3.llm", "avatar_upper_body_3.llm",
)
SKINNED_REFERENCE_PREVIEW_MESHES = (
    *SKINNED_REFERENCE_MESHES,
    *SKINNED_REFERENCE_LOD_MESHES,
)


@dataclass(frozen=True)
class ViewerSkinPaletteEntry:
    """Neutral avatar-local 3x4 transform used by the pinned skin shader."""

    joint_name: str
    rotation: tuple[tuple[float, float, float], ...]
    translation: tuple[float, float, float]


def _validate_vector(values, *, field: str) -> tuple[float, float, float]:
    if (not isinstance(values, (tuple, list)) or len(values) != 3
            or any(type(value) not in (int, float) or not math.isfinite(value)
                   for value in values)):
        raise RiggingError(f"Viewer skin {field} must be three finite numbers")
    return tuple(float(value) for value in values)


def _total_skin_offset(name: str, records: dict[str, dict]) -> tuple[float, float, float]:
    """Pinned Viewer totalSkinOffset: sum base-support pivots through parents."""
    total = [0.0, 0.0, 0.0]
    current = name
    while current is not None:
        record = records[current]
        if record["support"] == "base":
            pivot = record["pivot"]
            for axis in range(3):
                total[axis] += pivot[axis]
        current = record["parent"]
    return tuple(total)


def _base_skeleton_ancestor(name: str, records: dict[str, dict]) -> str:
    """Match pinned getBaseSkeletonAncestor for a named skin joint."""
    ancestor = records[name]["parent"]
    while (ancestor is not None and records[ancestor]["parent"] is not None
           and records[ancestor]["support"] != "base"):
        ancestor = records[ancestor]["parent"]
    if ancestor is None:
        raise RiggingError(f"Viewer skin joint {name!r} has no base skeleton ancestor")
    return ancestor


def _pinned_skin_mesh_name(mesh: ViewerMesh) -> str:
    for mesh_name in SKINNED_REFERENCE_MESHES:
        if mesh is pinned_viewer_mesh(mesh_name):
            return mesh_name
    raise RiggingError("Neutral Viewer skinning requires an exact pinned weighted LOD 0 mesh")


def _weight_palette_indices(weight: float, palette_size: int) -> tuple[int, int, float]:
    if type(weight) not in (int, float) or not math.isfinite(weight) or weight < 0:
        raise RiggingError("Viewer skin weight must be finite and nonnegative")
    lower = min(math.floor(weight), MAX_VIEWER_SKIN_PALETTE - 1)
    upper = min(lower + 1, MAX_VIEWER_SKIN_PALETTE - 1)
    fraction = float(weight) - math.floor(weight)
    if lower >= palette_size:
        raise RiggingError("Viewer skin weight selects a missing palette entry")
    if upper >= palette_size:
        if fraction:
            raise RiggingError("Viewer skin weight interpolation selects a missing palette entry")
        upper = lower
    return lower, upper, fraction


def build_viewer_neutral_skin_palette(mesh: ViewerMesh) -> tuple[ViewerSkinPaletteEntry, ...]:
    """Rebuild one verified weighted LOD 0 mesh's neutral Viewer palette."""
    mesh_name = _pinned_skin_mesh_name(mesh)
    if len(mesh.positions) != len(mesh.vertex_weights):
        raise RiggingError(f"Viewer skin metadata is incomplete for {mesh_name}")
    if mesh.has_weights is not True or not mesh.joint_names:
        raise RiggingError(f"Viewer mesh {mesh_name} has no complete skin data")
    if len(set(mesh.joint_names)) != len(mesh.joint_names):
        raise RiggingError(f"Viewer mesh {mesh_name} has duplicate joint names")

    skeleton = viewer_skeleton_reference()
    pivots = viewer_skeleton_skin_reference()
    if (skeleton["viewer_revision"] != pivots["viewer_revision"]
            or skeleton["viewer_revision"] != "6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7"):
        raise RiggingError("Viewer skin skeleton and pivot references do not match")
    skeleton_records = {item["name"]: item for item in skeleton["bones"]}
    pivot_records = {item["name"]: item for item in pivots["bones"]}
    if set(skeleton_records) != set(pivot_records):
        raise RiggingError("Viewer skin skeleton and pivot joint names do not match")
    records = {}
    for name, bone in skeleton_records.items():
        pivot = pivot_records[name]
        if (bone["parent"] != pivot["parent"] or bone["support"] != pivot["support"]):
            raise RiggingError("Viewer skin skeleton and pivot hierarchy do not match")
        records[name] = {
            "parent": bone["parent"], "support": bone["support"],
            "pivot": _validate_vector(pivot["pivot"], field="joint pivot"),
            "position": _validate_vector(bone["position"], field="joint position"),
            "rotation_degrees": _validate_vector(bone["rotation_degrees"], field="joint rotation"),
            "scale": _validate_vector(bone["scale"], field="joint scale"),
        }
    # LLAvatarAppearance::initInstance creates mRoot with LLJoint::init
    # defaults (identity transform, base support), then loadSkeletonNode adds
    # the XML mPelvis root below it. It is a real Viewer palette ancestor but
    # is intentionally absent from avatar_skeleton.xml's 133 named bones.
    records["mRoot"] = {
        "parent": None, "support": "base", "pivot": (0.0, 0.0, 0.0),
        "position": (0.0, 0.0, 0.0), "rotation_degrees": (0.0, 0.0, 0.0),
        "scale": (1.0, 1.0, 1.0),
    }
    records["mPelvis"]["parent"] = "mRoot"
    if any(name not in records for name in mesh.joint_names):
        raise RiggingError(f"Viewer mesh {mesh_name} refers to a missing skeleton joint")

    # The selected pinned mesh's full base-joint ancestry is rest-aligned and
    # unit scale. The path rejects any future data that needs unported rotation
    # conventions instead of silently approximating its matrix palette.
    relevant = set()
    for joint_name in mesh.joint_names:
        current = joint_name
        while current is not None:
            relevant.add(current)
            current = records[current]["parent"]
    if any(any(abs(value) > 1e-12 for value in records[name]["rotation_degrees"])
           or any(abs(value - 1.0) > 1e-12 for value in records[name]["scale"])
           for name in relevant):
        raise RiggingError(f"Viewer mesh {mesh_name} requires unsupported rest rotation or scale")

    world_matrices: dict[str, tuple[tuple[float, ...], ...]] = {}

    def world_matrix(name):
        if name in world_matrices:
            return world_matrices[name]
        item = records[name]
        local = _reference_matrix(item["position"], item["rotation_degrees"], item["scale"])
        parent = item["parent"]
        matrix = _multiply(world_matrix(parent), local) if parent else local
        world_matrices[name] = matrix
        return matrix

    mesh_joint_names = set(mesh.joint_names)
    render_entries: list[tuple[str, str | None]] = []
    last_render_joint: str | None = None
    for item in pivots["bones"]:  # exact XML order is Viewer depth-first traversal order
        name = item["name"]
        if name not in mesh_joint_names:
            continue
        ancestor = _base_skeleton_ancestor(name, records)
        if last_render_joint == ancestor:
            render_entries.append((name, name))
        else:
            render_entries.extend(((ancestor, None), (name, name)))
        last_render_joint = name
    if (not render_entries or len(render_entries) > MAX_VIEWER_SKIN_PALETTE
            or {skin_name for _, skin_name in render_entries if skin_name} != mesh_joint_names):
        raise RiggingError(f"Viewer mesh {mesh_name} joint names do not produce a valid palette")

    pivot_offsets: list[tuple[float, float, float]] = []
    last_pivot_uploaded = False
    for _world_name, skin_joint_name in render_entries:
        if skin_joint_name is None:
            last_pivot_uploaded = False
            continue
        if not last_pivot_uploaded:
            parent_ancestor = _base_skeleton_ancestor(skin_joint_name, records)
            pivot_offsets.append(tuple(-value for value in _total_skin_offset(parent_ancestor, records)))
        pivot_offsets.append(tuple(-value for value in _total_skin_offset(skin_joint_name, records)))
        last_pivot_uploaded = True

    palette = []
    for index, (world_name, _skin_joint_name) in enumerate(render_entries):
        matrix = world_matrix(world_name)
        translation = [matrix[row][3] for row in range(3)]
        if index < len(pivot_offsets):
            for axis in range(3):
                translation[axis] += pivot_offsets[index][axis]
        rotation = tuple(tuple(matrix[row][column] for column in range(3)) for row in range(3))
        palette.append(ViewerSkinPaletteEntry(
            world_name,
            rotation,
            tuple(translation),
        ))
    if any(not math.isfinite(value) for entry in palette
           for value in (*entry.translation, *(value for row in entry.rotation for value in row))):
        raise RiggingError(f"Viewer mesh {mesh_name} palette contains non-finite transforms")
    for weight in mesh.vertex_weights:
        _weight_palette_indices(weight, len(palette))
    return tuple(palette)


def apply_viewer_skin_palette(
    positions: tuple[tuple[float, float, float], ...],
    weights: tuple[float, ...],
    palette: tuple[ViewerSkinPaletteEntry, ...],
) -> tuple[tuple[float, float, float], ...]:
    """Apply avatarSkinV.glsl's scalar-index interpolation to copied positions."""
    if not palette or len(palette) > MAX_VIEWER_SKIN_PALETTE:
        raise RiggingError("Viewer skin palette size is outside the supported range")
    for entry in palette:
        if not isinstance(entry, ViewerSkinPaletteEntry):
            raise RiggingError("Viewer skin palette contains an invalid entry")
        _validate_vector(entry.translation, field="palette translation")
        if (not isinstance(entry.rotation, (tuple, list)) or len(entry.rotation) != 3
                or any(not isinstance(row, (tuple, list)) or len(row) != 3
                       or any(type(value) not in (int, float) or not math.isfinite(value)
                              for value in row) for row in entry.rotation)):
            raise RiggingError("Viewer skin palette rotation must be a finite 3x3 matrix")
    if len(positions) != len(weights):
        raise RiggingError("Viewer skin position and weight counts do not match")
    result = []
    for position, weight in zip(positions, weights):
        point = _validate_vector(position, field="position")
        lower, upper, fraction = _weight_palette_indices(weight, len(palette))
        low = palette[lower]
        high = palette[upper]
        transformed = []
        for row in range(3):
            low_value = sum(low.rotation[row][column] * point[column] for column in range(3))
            high_value = sum(high.rotation[row][column] * point[column] for column in range(3))
            low_value += low.translation[row]
            high_value += high.translation[row]
            transformed.append(low_value * (1.0 - fraction) + high_value * fraction)
        result.append(tuple(transformed))
    return tuple(result)


def skin_pinned_viewer_neutral(
    mesh: ViewerMesh,
    positions: tuple[tuple[float, float, float], ...],
) -> tuple[tuple[float, float, float], ...]:
    """Skin one exact supported LOD 0 reference mesh's copied positions."""
    mesh_name = _pinned_skin_mesh_name(mesh)
    if len(positions) != len(mesh.positions):
        raise RiggingError(f"Viewer skin positions do not match the verified {mesh_name} mesh")
    return apply_viewer_skin_palette(positions, mesh.vertex_weights,
                                     build_viewer_neutral_skin_palette(mesh))


def skin_pinned_viewer_head_neutral(
    mesh: ViewerMesh,
    positions: tuple[tuple[float, float, float], ...],
) -> tuple[tuple[float, float, float], ...]:
    """Compatibility wrapper for the original single-head implementation."""
    if _pinned_skin_mesh_name(mesh) != "avatar_head.llm":
        raise RiggingError("Viewer head skin wrapper accepts avatar_head.llm only")
    return skin_pinned_viewer_neutral(mesh, positions)
