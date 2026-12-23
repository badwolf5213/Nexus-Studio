# SPDX-License-Identifier: GPL-2.0-or-later
"""Ready-made Ruth2 v4 and Roth2 v2 skin weights for clothing and creators' own avatars.

Every point of the target takes the weights of the closest place on the chosen
body. The reference data keeps its own license; see
licenses/RUTH2_ROTH2_ATTRIBUTION.md.
"""
from __future__ import annotations

import copy
import hashlib
import io
import json
import math
import re
import uuid
from dataclasses import dataclass
from functools import lru_cache
from importlib.resources import files
from typing import Any

from .garments import ANY, check_garment_choice, garment_details, garment_match, garment_weights
from .rigging import Bone, RiggingError, Skeleton, SkinBinding, _inverse_affine_matrix, deformed_vertices
from .scene import Scene, SceneError
from .task_control import check_cancelled, report_progress


@dataclass(frozen=True)
class ReferenceBody:
    label: str
    file: str
    sha256: str
    source_commit: str
    feet: tuple[str, ...]
    height: float
    arm_span: float

    @property
    def name(self) -> str:
        return self.label.split()[0]

    @property
    def skeleton_name(self) -> str:
        return f"{self.label} Skeleton"


BODIES = {
    "ruth2": ReferenceBody(
        "Ruth2 v4", "ruth2_v4_weights.npz",
        "a8b06405247fe56f5958046861eaf8fa233300d4f711736d154d1446ce30f203",
        "2d33007c41a097d30e39b2ee5504bdfe0acce693", ("flat", "medium", "high"), 1.87, 1.77),
    "roth2": ReferenceBody(
        "Roth2 v2", "roth2_v2_weights.npz", "ff507cafb7ee42c8c8518f35eaf948e24707d3d9fa64bc0a3f0cfeaac34b306b",
        "8dfb8b200dd6fdeb40358ac4753b01cc2de15bee", ("flat",), 1.95, 2.08),
}
MODES = ("clothing", "avatar")
MAX_TARGET_VERTICES = 250_000
_INFLUENCES = 4
_MINIMUM_WEIGHT = 0.004
# Beyond these distances a point is still weighted, but listed for the creator to check.
_CHECK_DISTANCE = {"clothing": 0.12, "avatar": 0.06}
# A typical distance beyond these means the mesh is not standing where the body stands.
_REFUSE_DISTANCE = {"clothing": 0.35, "avatar": 0.15}


def _numpy():
    try:
        import numpy
    except ImportError as exc:
        raise SceneError("NumPy is required for ready-made weights") from exc
    return numpy


def _body(body: str) -> ReferenceBody:
    if body not in BODIES:
        raise SceneError("Choose Ruth2 v4 or Roth2 v2")
    return BODIES[body]


@lru_cache(maxsize=2)
def _data(body: str) -> dict[str, Any]:
    np, details = _numpy(), _body(body)
    try:
        raw = files("nexus_studio").joinpath("data/" + details.file).read_bytes()
    except OSError as exc:
        raise SceneError(f"The {details.label} weight data is missing from this copy of Nexus Studio") from exc
    if hashlib.sha256(raw).hexdigest() != details.sha256:
        raise SceneError(f"The {details.label} weight data does not match the version Nexus Studio was built with")
    with np.load(io.BytesIO(raw), allow_pickle=False) as archive:
        data = {name: archive[name] for name in archive.files}
    data["joint_names"] = tuple(str(name) for name in data["joint_names"])
    return data


def _check_feet(body: str, feet: str) -> None:
    if feet not in _body(body).feet:
        raise SceneError(f"{_body(body).label} comes with these feet: {', '.join(_body(body).feet)}")


@lru_cache(maxsize=4)
def _reference(body: str, feet: str) -> dict[str, Any]:
    """Return a body complete with the chosen feet."""
    _check_feet(body, feet)
    np, data = _numpy(), _data(body)

    def joined(field):
        parts = [data["body_" + field]]
        if feet + "_" + field in data:  # Roth2's only feet are part of the body already
            parts.append(data[feet + "_" + field])
        return parts

    vertices = np.concatenate(joined("vertices")).astype(np.float64)
    offset = len(data["body_vertices"])
    triangles = np.concatenate([part.astype(np.int64) + offset * number
                                for number, part in enumerate(joined("triangles"))])
    joints = np.concatenate(joined("joints")).astype(np.int64)
    values = np.concatenate(joined("weights")).astype(np.float64)
    weights = np.zeros((len(vertices), len(data["joint_names"])))
    np.add.at(weights, (np.arange(len(vertices))[:, None], joints), values)
    weights /= weights.sum(axis=1, keepdims=True)
    corners = vertices[triangles]
    normals = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    solid = np.linalg.norm(normals, axis=1) > 1e-14
    triangles, corners, normals = triangles[solid], corners[solid], normals[solid]
    centers = corners.mean(axis=1)
    return {
        "vertices": vertices, "triangles": triangles, "weights": weights, "corners": corners,
        "normals": normals / np.linalg.norm(normals, axis=1, keepdims=True), "centers": centers,
        "radii": np.linalg.norm(corners - centers[:, None], axis=2).max(axis=1),
    }


# Skeleton -----------------------------------------------------------------------------

@lru_cache(maxsize=1)
def _hierarchy() -> dict[str, dict[str, Any]]:
    """Official joint records by name, parents before children."""
    from .skeleton_compatibility import viewer_skeleton_reference

    reference = viewer_skeleton_reference()
    return {item["name"]: item for item in [*reference["bones"], *reference["collision_volumes"]]}


# Where several collision volumes belong to one joint, this one gives its position:
# no official shape setting ever moves it away from the joint.
_STEADY_VOLUMES = {"mTorso": "LOWER_BACK", "mChest": "UPPER_BACK", "mPelvis": "PELVIS"}
_ARM_JOINTS = ("mCollar", "mShoulder", "mElbow")


@lru_cache(maxsize=2)
def _rest_matrices(body: str) -> dict[str, Any]:
    """Return the body's joint rest matrices, completed with joints its files leave out.

    Both bodies stand in their own shape, so their joints are not at the default
    Viewer positions. The files hold no elbow, knee or spine joint because
    nothing is weighted to them, but each collision volume sits at a fixed
    offset from its joint, which gives that joint's position. Shape settings
    can shift the arm volumes up, down, forward and back, but the official
    arm joints always share the wrist's height and depth.
    """
    from .viewer_collision_baselines import _reference_matrix

    np, data, records = _numpy(), _data(body), _hierarchy()
    known = {name: np.linalg.inv(matrix)
             for name, matrix in zip(data["joint_names"], data["inverse_binds"])}
    result: dict[str, Any] = {}
    for name, record in records.items():
        if name in known:
            result[name] = known[name]
            continue
        volumes = [item for item in known if "support" not in records[item] and records[item]["parent"] == name]
        volume = _STEADY_VOLUMES.get(name) if _STEADY_VOLUMES.get(name) in volumes else next(iter(volumes), None)
        if volume is None:
            local = np.array(_reference_matrix(record["position"], record["rotation_degrees"], record["scale"]))
            result[name] = result[record["parent"]] @ local
            continue
        matrix = np.eye(4)
        matrix[:3, 3] = known[volume][:3, 3] - np.array(records[volume]["position"])
        if name == "mPelvis":
            matrix[:2, 3] = 0.0
        for side in ("Left", "Right"):
            if name in tuple(joint + side for joint in _ARM_JOINTS):
                matrix[(0, 2), 3] = known["mWrist" + side][(0, 2), 3]
        result[name] = matrix
    return result


def _profile_id(body: str) -> str:
    return f"{body}_ready_made_159"


def create_body_skeleton(body: str) -> Skeleton:
    """Create the complete official joint hierarchy in the body's own bind positions."""
    data, records, matrices = _data(body), _hierarchy(), _rest_matrices(body)
    inverse = dict(zip(data["joint_names"], data["inverse_binds"]))
    ids = {joint: str(uuid.uuid4()) for joint in records}
    children: dict[str, str] = {}
    for joint, record in records.items():
        if "support" in record and record["parent"]:
            children.setdefault(record["parent"], joint)

    def rows(matrix):
        return tuple(tuple(float(value) for value in row) for row in matrix)

    bones = []
    for joint, record in records.items():
        rest = rows(matrices[joint])
        head = tuple(row[3] for row in rest[:3])
        tail = tuple(float(value) for value in matrices[children[joint]][:3, 3]) if joint in children else head
        if math.dist(head, tail) < 1e-6:
            tail = (head[0], head[1], head[2] + 0.02)
        source = joint in inverse
        bones.append(Bone(
            ids[joint], joint, ids[record["parent"]] if record["parent"] else None, head, tail,
            rest_matrix=rest,
            inverse_bind_matrix=(rows(inverse[joint]) if source
                                 else _inverse_affine_matrix(rest, f"{joint} rest transform")),
            inverse_bind_source="source" if source else "derived_rest",
            rest_transform_source="source" if source else "unknown",
        ))
    skeleton = Skeleton(str(uuid.uuid4()), _body(body).skeleton_name, bones=bones,
                        profile_id=_profile_id(body))
    skeleton.validate()
    return skeleton


def find_body_skeleton(scene: Scene, body: str) -> Skeleton | None:
    """Find an unaltered skeleton for this body, so clothing made for one avatar shares it."""
    matrices = _rest_matrices(body)
    for rig in scene.skeletons.values():
        if rig.profile_id != _profile_id(body):
            continue
        by_id = {bone.id: bone.name for bone in rig.bones}
        if ({bone.name for bone in rig.bones} == set(matrices) and all(
                bone.rest_matrix is not None and by_id.get(bone.parent_id) == _hierarchy()[bone.name]["parent"]
                and all(abs(bone.rest_matrix[row][column] - matrices[bone.name][row][column]) < 1e-6
                        for row in range(3) for column in range(4)) for bone in rig.bones)):
            return rig
    return None


def _joint_mapping(rig: Skeleton, body: str, allowed: set[str] | None = None) -> dict[str, str]:
    """Map the body's joints onto a skeleton, folding absent ones into their parent."""
    names = {bone.name for bone in rig.bones if bone.use_deform and not bone.is_control}
    if allowed is not None:
        names &= allowed
    records, mapping, homeless = _hierarchy(), {}, []
    for joint in _data(body)["joint_names"]:
        cursor: str | None = joint
        while cursor is not None and cursor not in names:
            cursor = records[cursor]["parent"]
        if cursor is None:
            homeless.append(joint)
        else:
            mapping[joint] = cursor
    if homeless:
        raise SceneError(
            f"The skeleton {rig.name!r} does not use the standard Second Life / OpenSim bone names "
            f"(nothing matches {', '.join(homeless[:3])}). Use the {_body(body).skeleton_name} instead")
    return mapping


def skeleton_accepts_body(rig: Skeleton, body: str) -> bool:
    try:
        _joint_mapping(rig, body)
    except SceneError:
        return False
    return True


# Matching -----------------------------------------------------------------------------

def _closest_on_triangles(np, points, corners):
    """Closest point on each triangle; shapes (n, 1, 3) and (n, k, 3, 3)."""
    a, b, c = corners[..., 0, :], corners[..., 1, :], corners[..., 2, :]
    ab, ac, ap = b - a, c - a, points - a

    def dot(first, second):
        return np.einsum("...i,...i->...", first, second)

    d00, d01, d11 = dot(ab, ab), dot(ab, ac), dot(ac, ac)
    d20, d21 = dot(ap, ab), dot(ap, ac)
    denominator = np.maximum(d00 * d11 - d01 * d01, 1e-30)
    v = (d11 * d20 - d01 * d21) / denominator
    w = (d00 * d21 - d01 * d20) / denominator
    best = np.stack((1.0 - v - w, v, w), axis=-1)
    inside = (best >= 0.0).all(axis=-1)
    distance = np.where(inside, dot(ap - v[..., None] * ab - w[..., None] * ac,
                                    ap - v[..., None] * ab - w[..., None] * ac), np.inf)
    for first, second in ((0, 1), (1, 2), (2, 0)):
        start = corners[..., first, :]
        edge = corners[..., second, :] - start
        along = np.clip(dot(points - start, edge) / np.maximum(dot(edge, edge), 1e-30), 0.0, 1.0)
        gap = points - start - along[..., None] * edge
        candidate = dot(gap, gap)
        better = candidate < distance
        distance = np.where(better, candidate, distance)
        weights = np.zeros(best.shape)
        weights[..., first], weights[..., second] = 1.0 - along, along
        best = np.where(better[..., None], weights, best)
    return np.sqrt(distance), best


def _match(points, reference, normals=None, *, cancel_event=None, progress=None):
    """Return the exact closest triangle, its blend factors and the distance per point.

    With normals, a surface facing the same way wins over a slightly closer one
    facing the other way. This keeps neighbouring fingers and thighs apart.
    """
    np = _numpy()
    count = len(points)
    triangle, blend = np.zeros(count, dtype=np.int64), np.zeros((count, 3))
    distance = np.zeros(count)
    centers, radii = reference["centers"], reference["radii"]
    square = np.einsum("ij,ij->i", centers, centers)
    pending, size, done = np.arange(count), 48, 0
    while len(pending):
        size = min(size, len(centers))
        block = max(1, min(256, 131_072 // size))
        retry = []
        for start in range(0, len(pending), block):
            check_cancelled(cancel_event)
            report_progress(progress, done, count, "Finding the closest place on the body")
            index = pending[start:start + block]
            here = points[index]
            nearest = np.sqrt(np.maximum(
                np.einsum("ij,ij->i", here, here)[:, None] + square - 2.0 * here @ centers.T, 0.0)) - radii
            if size < len(centers):
                chosen = np.argpartition(nearest, size - 1, axis=1)[:, :size]
                limit = np.take_along_axis(nearest, chosen, axis=1).max(axis=1)
            else:
                chosen = np.broadcast_to(np.arange(size), (len(index), size))
                limit = np.full(len(index), np.inf)
            gap, factors = _closest_on_triangles(np, here[:, None], reference["corners"][chosen])
            rows = np.arange(len(index))
            pick = gap.argmin(axis=1)
            shortest = gap[rows, pick]
            needed = shortest
            if normals is not None:
                agrees = np.einsum("nki,ni->nk", reference["normals"][chosen], normals[index]) > 0.0
                facing = np.where(agrees, gap, np.inf)
                other = facing.argmin(axis=1)
                reach = np.maximum(shortest * 1.5, shortest + 0.02)
                accept = facing[rows, other] <= reach
                pick = np.where(accept, other, pick)
                needed = np.where(accept, facing[rows, other], reach)
            settled = needed <= limit + 1e-12
            finished = index[settled]
            triangle[finished] = chosen[rows, pick][settled]
            blend[finished] = factors[rows, pick][settled]
            distance[finished] = gap[rows, pick][settled]
            done += len(finished)
            retry.append(index[~settled])
        pending = np.concatenate(retry)
        size *= 6
    return triangle, blend, distance


def _weld(np, points, faces, cancel_event):
    """Merge points sharing a position, so seams cannot be weighted apart."""
    _, first, inverse = np.unique(np.round(points / 1e-5).astype(np.int64), axis=0,
                                  return_index=True, return_inverse=True)
    inverse = inverse.reshape(-1)
    welded = points[first]
    normals = np.zeros(welded.shape)
    edges = []
    for number, face in enumerate(faces):
        if number % 4096 == 0:
            check_cancelled(cancel_event)
        ring = inverse[list(face)]
        following = np.roll(ring, -1)
        edges.append(np.stack((ring, following), axis=1))
        origin = welded[ring[0]]
        normal = np.cross(welded[ring] - origin, welded[following] - origin).sum(axis=0)
        for item in ring:
            normals[item] += normal
    pairs = np.concatenate(edges) if edges else np.zeros((0, 2), dtype=np.int64)
    pairs = np.unique(np.sort(pairs[pairs[:, 0] != pairs[:, 1]], axis=1), axis=0)
    return welded, inverse, normals, pairs


def _smooth_loose_areas(np, weights, distance, points, matched, pairs, cancel_event):
    """Blend weights where the closest place on the body is not a reliable guide.

    That is cloth hanging away from the body, and creases such as the armpits
    and between the legs, where neighbouring points can land on opposite sides.
    A correct match keeps neighbours together, so it is never changed.
    """
    if not len(pairs):
        return weights
    apart = np.linalg.norm(points[pairs[:, 0]] - points[pairs[:, 1]], axis=1)
    landed = np.linalg.norm(matched[pairs[:, 0]] - matched[pairs[:, 1]], axis=1)
    crease = np.zeros(len(weights))
    crease[pairs[landed > 2.0 * apart + 0.005].ravel()] = 1.0
    for _ in range(3):  # include the points just around each crease, with less effect
        spread = crease.copy()
        np.maximum.at(spread, pairs[:, 0], 0.75 * crease[pairs[:, 1]])
        np.maximum.at(spread, pairs[:, 1], 0.75 * crease[pairs[:, 0]])
        crease = spread
    amount = np.maximum(np.clip((distance - 0.02) / 0.06, 0.0, 1.0), crease)[:, None]
    if not amount.any():
        return weights
    source = np.concatenate((pairs[:, 0], pairs[:, 1]))
    target = np.concatenate((pairs[:, 1], pairs[:, 0]))
    order = np.argsort(target, kind="stable")
    source, target = source[order], target[order]
    owners, starts, counts = np.unique(target, return_index=True, return_counts=True)
    moving = amount[owners, 0] > 0.0
    for _ in range(12):
        check_cancelled(cancel_event)
        average = np.add.reduceat(weights[source], starts, axis=0) / counts[:, None]
        updated = weights.copy()
        chosen = owners[moving]
        updated[chosen] += amount[chosen] * (average[moving] - weights[chosen])
        weights = updated
    return weights


# Preview and apply --------------------------------------------------------------------

@dataclass(frozen=True)
class ReadyMadeWeightPreview:
    target_id: str
    body: str
    mode: str
    feet: str
    skeleton_id: str | None
    skeleton_name: str
    fingerprint: str
    # Bone names rather than IDs: the skeleton may not exist until Apply.
    vertex_weights: tuple[dict[str, float], ...]
    typical_distance: float
    largest_distance: float
    check_vertices: tuple[int, ...]
    folded_joints: tuple[str, ...]
    replaces_weights: bool
    notes: tuple[str, ...]
    test_pose_vertices: tuple[tuple[float, float, float], ...] = ()
    garment: str = ANY

    def bone_totals(self) -> dict[str, float]:
        totals: dict[str, float] = {}
        for row in self.vertex_weights:
            for name, value in row.items():
                totals[name] = totals.get(name, 0.0) + value
        return dict(sorted(totals.items(), key=lambda item: (-item[1], item[0])))


def _check_garment(garment: str, mode: str) -> None:
    if garment != ANY:
        garment_details(garment)
        if mode != "clothing":
            raise SceneError("A garment can only be chosen for clothing weights")


def _context(scene: Scene, target_id: str, body: str, mode: str, feet: str, skeleton_id: str | None):
    """Check the request; return the target, its skeleton and its bind transform."""
    if mode not in MODES:
        raise SceneError("Choose clothing or avatar weights")
    _check_feet(body, feet)
    obj = scene.objects.get(target_id)
    if obj is None or obj.mesh is None or not obj.mesh.vertices or not obj.mesh.faces:
        raise SceneError("Select the clothing or avatar mesh first")
    if len(obj.mesh.vertices) > MAX_TARGET_VERTICES:
        raise SceneError(f"This mesh has more than {MAX_TARGET_VERTICES:,} points")
    if obj.modifiers:
        raise SceneError(f"Collapse or remove the modifiers on {obj.name!r} first; they would change its points")
    if obj.skin_binding is None and (obj.unresolved_skin is not None or obj.collada_skin_controller is not None):
        raise SceneError(
            f"{obj.name!r} was imported with its own weights. Approve them under Resolve Imported Skin first")
    from .viewport_render import _world_matrices
    world = _world_matrices(scene)[target_id]
    if obj.skin_binding is not None:
        scene._require_editable_skin_binding(obj)
        rig = scene.skeletons.get(obj.skin_binding.skeleton_id)
        if rig is None:
            raise SceneError("The mesh's skeleton is missing")
    elif skeleton_id is not None:
        rig = scene.skeletons.get(skeleton_id)
        if rig is None:
            raise SceneError("The chosen skeleton no longer exists")
    else:
        rig = find_body_skeleton(scene, body)
    if rig is not None and (rig.avatar_shape_values or any(
            bone.pose_translation != (0.0, 0.0, 0.0) or bone.pose_rotation_degrees != (0.0, 0.0, 0.0)
            for bone in rig.bones)):
        raise SceneError(f"Put {rig.name!r} back in its neutral pose and shape first")
    if obj.skin_binding is not None:
        points = obj.skin_binding.rest_vertices
        matrix = obj.skin_binding.mesh_to_skeleton_matrix or tuple(
            tuple(float(row == column) for column in range(4)) for row in range(4))
    else:
        points, matrix = obj.mesh.vertices, world
    try:
        _inverse_affine_matrix(matrix, "Mesh transform")
    except RiggingError as exc:
        raise SceneError(str(exc)) from exc
    return obj, rig, points, matrix, world


def _fingerprint(obj, rig, world, body, mode, feet, garment, rows) -> str:
    payload = {"target": obj.to_dict(), "skeleton": rig.to_dict() if rig is not None else None,
               "world": world, "mode": mode, "feet": feet, "body": body, "garment": garment,
               "data": _body(body).sha256, "weights": rows}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":"),
                                     allow_nan=False).encode("utf-8")).hexdigest()


def _check_placement(np, points, body, mode, reference, distance, cancel_event):
    """Refuse a mesh that is turned, far away or the wrong size, in words that say what to do."""
    sample = np.unique(np.linspace(0, len(points) - 1, 300).astype(np.int64))
    current = float(distance[sample].mean())
    if current > 0.015:
        turned = {}
        for degrees, (cosine, sine) in ((90, (0.0, 1.0)), (180, (-1.0, 0.0)), (270, (0.0, -1.0))):
            here = points[sample]
            spun = np.stack((cosine * here[:, 0] - sine * here[:, 1],
                             sine * here[:, 0] + cosine * here[:, 1], here[:, 2]), axis=1)
            turned[degrees] = float(_match(spun, reference, cancel_event=cancel_event)[2].mean())
        best = min(turned, key=turned.get)
        if turned[best] < 0.5 * current:
            raise SceneError(
                f"This mesh faces a different way than {_body(body).name}. Turn it {best if best < 270 else -90} degrees "
                "around Z, then try again")
    typical = float(np.median(distance))
    if typical > _REFUSE_DISTANCE[mode]:
        low, high = points.min(axis=0), points.max(axis=0)
        raise SceneError(
            f"This mesh is not where {_body(body).name} stands (typically {typical:.2f} m away). "
            f"{_body(body).name} stands with feet at height 0, is {_body(body).height:.2f} m tall and holds "
            f"both arms straight out. This mesh reaches from height "
            f"{low[2]:.2f} m to {high[2]:.2f} m. Move or resize it, then try again")


def _notes(np, points, body, mode, feet, rig):
    details, notes = _body(body), []
    if mode == "avatar":
        size = points.max(axis=0) - points.min(axis=0)
        if size[2] > 1.2 and size[1] / size[2] < 0.9 * details.arm_span / details.height:
            notes.append(f"The arms do not reach straight out to the sides. {details.name}'s weights need a T-pose, "
                         "so check the arms and hands closely.")
        if size[2] > 1.2 and abs(size[2] / details.height - 1.0) > 0.12:
            notes.append(f"This avatar is {size[2]:.2f} m tall and {details.name} is {details.height:.2f} m, "
                         "so elbows, knees and other joints may not line up.")
    low = points[points[:, 2] < 0.1]
    if len(low) >= 20 and len(details.feet) > 1:
        low = low[np.unique(np.linspace(0, len(low) - 1, 300).astype(np.int64))]
        gaps = {name: float(_match(low, _reference(body, name))[2].mean()) for name in details.feet}
        best = min(gaps, key=gaps.get)
        if best != feet and gaps[best] < 0.6 * gaps[feet] and gaps[feet] > 0.003:
            notes.append(f"The feet look closer to {best.title()} than {feet.title()}. "
                         f"Try {best.title()} under Feet.")
    if rig is not None:
        matrices = _rest_matrices(body)
        gaps = {bone.name: math.dist(bone.head, matrices[bone.name][:3, 3].tolist())
                for bone in rig.bones if bone.name in _KEY_JOINTS}
        apart = [name for name, gap in gaps.items() if gap > 0.05]
        if apart:
            notes.append(f"The skeleton {rig.name!r} has its joints in different places than {details.name} "
                         f"({', '.join(friendly_bone_name(name).lower() for name in apart[:4])}), "
                         "so check how those areas bend.")
    return notes


_KEY_JOINTS = tuple(joint + side for joint in ("mShoulder", "mElbow", "mWrist", "mHip", "mKnee", "mAnkle")
                    for side in ("Left", "Right"))
_TEST_POSE = {
    "mShoulderLeft": (-50.0, 0.0, 0.0), "mShoulderRight": (50.0, 0.0, 0.0),
    "mElbowLeft": (0.0, 0.0, -35.0), "mElbowRight": (0.0, 0.0, 35.0),
    "mHipLeft": (0.0, -30.0, 0.0), "mKneeLeft": (0.0, 40.0, 0.0),
    "mHead": (0.0, 0.0, 20.0),
}


def _test_pose(rig: Skeleton, binding: SkinBinding, cancel_event):
    """Bend a detached copy; empty when this rig's bone axes would make the pose meaningless."""
    posed = copy.deepcopy(rig)
    found = False
    for bone in posed.bones:
        if bone.name not in _TEST_POSE:
            continue
        rest = bone.rest_matrix
        if rest is not None and any(abs(rest[row][column] - float(row == column)) > 0.05
                                    for row in range(3) for column in range(3)):
            return ()
        bone.pose_rotation_degrees = _TEST_POSE[bone.name]
        found = True
    return tuple(deformed_vertices(posed, binding, cancel_event=cancel_event)) if found else ()


def _bound_rows(rig: Skeleton, rows) -> list[dict[str, float]]:
    ids = {bone.name: bone.id for bone in rig.bones}
    try:
        return [{ids[name]: value for name, value in row.items()} for row in rows]
    except KeyError as exc:
        raise SceneError(f"The skeleton has no bone named {exc.args[0]}") from exc


def preview_ready_made_weights(scene: Scene, target_id: str, body: str, mode: str, feet: str = "flat",
                               skeleton_id: str | None = None, *, garment: str = ANY, cancel_event=None,
                               progress=None) -> ReadyMadeWeightPreview:
    """Work out ready-made weights for one mesh without changing the scene."""
    np = _numpy()
    _check_garment(garment, mode)
    obj, rig, local_points, matrix, world = _context(scene, target_id, body, mode, feet, skeleton_id)
    reference = _reference(body, feet)
    allowed = None
    if obj.skin_binding is not None and obj.collada_skin_controller is not None:
        allowed = set(obj.collada_skin_controller.joint_names)
    detached_rig = rig if rig is not None else create_body_skeleton(body)
    mapping = _joint_mapping(detached_rig, body, allowed)

    transform = np.array(matrix, dtype=np.float64)
    points = np.array(local_points, dtype=np.float64) @ transform[:3, :3].T + transform[:3, 3]
    welded, inverse, normals, pairs = _weld(np, points, obj.mesh.faces, cancel_event)
    if np.linalg.det(transform[:3, :3]) < 0.0:
        normals = -normals
    joints = _data(body)["joint_names"]
    if garment == ANY:
        triangle, blend, distance = _match(welded, reference, normals if mode == "avatar" else None,
                                           cancel_event=cancel_event, progress=progress)
    else:
        def match(here, surface):
            return _match(here, surface, cancel_event=cancel_event, progress=progress)

        triangle, blend, distance = garment_match(np, welded, body, garment, reference, joints, match)
        check_garment_choice(np, welded, garment, _body(body).name, reference, distance, match)
    _check_placement(np, welded, body, mode, reference, distance, cancel_event)
    report_progress(progress, 0, 0, "Blending weights")
    dense = np.einsum("nc,ncj->nj", blend, reference["weights"][reference["triangles"][triangle]])
    matched = np.einsum("nc,ncj->nj", blend, reference["corners"][triangle])
    dense = _smooth_loose_areas(np, dense, distance, welded, matched, pairs, cancel_event)
    if garment != ANY:
        rest = _rest_matrices(body)
        dense = garment_weights(np, dense, welded, garment, joints,
                                float(rest["mHipLeft"][2, 3]), float(rest["mKneeLeft"][2, 3]))

    names = sorted(set(mapping.values()))
    folded = np.zeros((len(dense), len(names)))
    for index, joint in enumerate(joints):
        folded[:, names.index(mapping[joint])] += dense[:, index]
    slots = min(_INFLUENCES, len(names))
    strongest = np.argsort(-folded, axis=1, kind="stable")[:, :slots]
    values = np.take_along_axis(folded, strongest, axis=1)
    values = np.where(values < _MINIMUM_WEIGHT, 0.0, values)
    values /= values.sum(axis=1, keepdims=True)
    unique_rows = [{names[bone]: value for bone, value in zip(bones, row) if value > 0.0}
                   for bones, row in zip(strongest.tolist(), values.tolist())]
    rows = tuple(dict(unique_rows[index]) for index in inverse.tolist())

    check_cancelled(cancel_event)
    notes = _notes(np, welded, body, mode, feet, rig)
    report_progress(progress, 0, 0, "Preparing the test pose")
    binding = SkinBinding(detached_rig.id, [tuple(point) for point in local_points],
                          _bound_rows(detached_rig, rows), None, "manual", matrix)
    binding.validate(len(rows), {bone.id for bone in detached_rig.bones})
    per_vertex = distance[inverse]
    used = {joint for index, joint in enumerate(joints) if dense[:, index].max() > _MINIMUM_WEIGHT}
    return ReadyMadeWeightPreview(
        target_id, body, mode, feet, rig.id if rig is not None else None,
        rig.name if rig is not None else _body(body).skeleton_name,
        _fingerprint(obj, rig, world, body, mode, feet, garment, rows), rows,
        float(np.median(per_vertex)), float(per_vertex.max()),
        tuple(np.flatnonzero(per_vertex > _CHECK_DISTANCE[mode]).tolist()),
        tuple(joint for joint in joints if joint in used and mapping[joint] != joint),
        obj.skin_binding is not None and any(obj.skin_binding.weights), tuple(notes),
        _test_pose(detached_rig, binding, cancel_event), garment,
    )


def apply_ready_made_weights(scene: Scene, *, target_id: str, body: str, mode: str, feet: str,
                             expected_fingerprint: str, vertex_weights,
                             skeleton_id: str | None = None, garment: str = ANY) -> dict[str, Any]:
    """Apply exactly the previewed weights; an outdated preview is rejected."""
    _check_garment(garment, mode)
    obj, rig, _points, matrix, world = _context(scene, target_id, body, mode, feet, skeleton_id)
    rows = tuple(vertex_weights)
    if _fingerprint(obj, rig, world, body, mode, feet, garment, rows) != expected_fingerprint:
        raise SceneError("The scene changed after this preview. Click the weight button again for a fresh one")
    created = rig is None
    if created:
        rig = create_body_skeleton(body)
    bound = _bound_rows(rig, rows)
    existing = obj.skin_binding
    if existing is None:
        binding = SkinBinding(rig.id, list(obj.mesh.vertices), bound, None, "manual", matrix)
    else:
        binding = copy.copy(existing)
        binding.weights = bound
    if any(not row or len(row) > _INFLUENCES for row in bound):
        raise SceneError("Every point needs between one and four bones")
    binding.validate(len(obj.mesh.vertices), {bone.id for bone in rig.bones})
    metadata = copy.deepcopy(obj.source_metadata or {})
    metadata["ready_made_weights"] = {
        "source": _body(body).label, "feet": feet, "used_for": mode, "garment": garment,
        "source_commit": _body(body).source_commit, "license": "AGPL-3.0-or-later",
    }
    if created:
        scene.skeletons[rig.id] = rig
    if existing is None:
        if rig.mesh_object_id is None:
            rig.mesh_object_id = obj.id
        if obj.id not in rig.mesh_object_ids:
            rig.mesh_object_ids.append(obj.id)
    obj.skin_binding = binding
    obj.source_metadata = metadata
    return {"target_id": obj.id, "skeleton_id": rig.id, "created_skeleton": created,
            "weighted_vertices": len(bound)}


# Labels -------------------------------------------------------------------------------

_LABELS = {
    "PELVIS": "Hips", "BUTT": "Bottom", "BELLY": "Belly", "LEFT_HANDLE": "Left love handle",
    "RIGHT_HANDLE": "Right love handle", "LOWER_BACK": "Lower back", "CHEST": "Chest",
    "LEFT_PEC": "Left breast", "RIGHT_PEC": "Right breast", "UPPER_BACK": "Upper back",
    "NECK": "Neck", "HEAD": "Head",
}


def friendly_bone_name(name: str) -> str:
    """Turn an avatar bone name into words, such as L_UPPER_ARM into Left upper arm."""
    if name in _LABELS:
        return _LABELS[name]
    side = ""
    if name[:2] in ("L_", "R_"):
        side, words = ("Left " if name[0] == "L" else "Right "), name[2:].replace("_", " ").lower()
    elif re.match(r"m[A-Z]", name):
        words = name[1:]
        for ending in ("Left", "Right"):
            if words.endswith(ending):
                side, words = ending + " ", words[:-len(ending)]
        words = re.sub(r"^(Hand|Face)(?=[A-Z])", "", words)
        words = re.sub(r"(?<=[a-z])(?=[A-Z0-9])", " ", words).lower()
    else:
        return name
    return (side + words).capitalize()
