# SPDX-License-Identifier: GPL-2.0-or-later
"""The Edit Poly modifier of 3ds Max: edit points and polygons on top of other modifiers.

The tools always change ``SceneObject.mesh``. So an object with Edit Poly is opened at one level: the
open Edit Poly lives in the usual fields and everything under it is packed into ``below``. Every other
Edit Poly is a modifier that knows the model it was made on and what became of it. Opening another
one only moves things between these places; the model stays the same.

When something below an Edit Poly changes, its edits are carried along: every edited point is tied to
the nearest spot on the model below, and turns with it but keeps its distance. Only the number of
points below has to stay the same.
"""

from __future__ import annotations

import base64
import copy
from dataclasses import dataclass, replace
from functools import lru_cache
import json
import math
import uuid
import zlib

import numpy as np

KIND = "edit_poly"
NAME = "Edit Poly"
DEFAULTS = {KIND: {"edit": ""}}
MOST_BYTES = 512 * 1024 * 1024
_LEVEL = {"id", "name", "mesh", "modifiers", "spline", "shape"}


# -- packing ---------------------------------------------------------------

def pack(data) -> str:
    """One unchanging piece of text, which undo, copies and saved files carry along without looking inside."""
    raw = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
    return base64.b64encode(zlib.compress(raw, 1)).decode("ascii")


@lru_cache(maxsize=16)
def _unpacked(text: str) -> dict:
    reader = zlib.decompressobj()
    raw = reader.decompress(base64.b64decode(text, validate=True), MOST_BYTES)
    if not reader.eof:
        raise ValueError("too large or incomplete")
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("not a record")
    return data


def unpack(text) -> dict:
    """What ``pack`` was given. It is shared, so nobody may change it."""
    from .scene import SceneError
    try:
        if not isinstance(text, str):
            raise ValueError("not text")
        return _unpacked(text)
    except (ValueError, zlib.error, RecursionError) as exc:
        raise SceneError(f"The saved Edit Poly data is damaged: {exc}") from exc


# -- carrying edits along --------------------------------------------------

@dataclass(frozen=True)
class _Edit:
    base: np.ndarray  # the points it was made on
    pairs: np.ndarray  # neighbors among them
    faces: list
    mesh: object  # the edited model
    near: np.ndarray  # the base points around the spot each edited point is tied to,
    share: np.ndarray  # how much each of them counts,
    away: np.ndarray  # and how far the edited point is from that spot


@lru_cache(maxsize=16)
def _edit(text: str) -> _Edit:
    from .scene import MeshData, SceneError
    data = unpack(text)
    if set(data) != {"base", "mesh"}:
        raise SceneError("The saved Edit Poly data is damaged")
    base, mesh = MeshData.from_dict(data["base"]), MeshData.from_dict(data["mesh"])
    if not base.vertices:
        raise SceneError("The saved Edit Poly data is damaged: it has no points")
    points, edited = np.array(base.vertices, dtype=float), np.array(mesh.vertices, dtype=float).reshape(-1, 3)
    pairs = np.array([pair for face in base.faces for pair in zip(face, (*face[1:], face[0]))], dtype=int).reshape(-1, 2)
    if mesh.faces == base.faces and len(edited) == len(points):  # points were only moved
        near = np.arange(len(points))[:, None]
        return _Edit(points, pairs, base.faces, mesh, near, np.ones((len(points), 1)), edited - points)
    near, share = np.zeros((len(edited), 3), dtype=int), np.zeros((len(edited), 3))
    share[:, 0] = 1.0
    same = {spot: number for number, spot in enumerate(map(tuple, points.tolist()))}
    loose = []
    for number, spot in enumerate(map(tuple, edited.tolist())):
        if spot in same:
            near[number, :] = same[spot]
        else:
            loose.append(number)
    corners = np.array([(face[0], one, two) for face in base.faces for one, two in zip(face[1:], face[2:])]
                       or [(0, 0, 0)], dtype=int)
    if loose:  # neighbors together, so each group only has to look at the triangles around it
        loose, spread = np.array(loose), max(1e-9, float(np.ptp(points, axis=0).max()))
        cells = np.floor((edited[loose] - points.min(axis=0)) / spread * 12.0)
        loose = loose[np.lexsort(cells.T)]
        low, high = points[corners].min(axis=1), points[corners].max(axis=1)
        for start in range(0, len(loose), 48):
            part = loose[start:start + 48]
            spots = edited[part]
            reach = math.sqrt(max(0.0, float(((spots[:, None, :] - points[None]) ** 2).sum(axis=2).min(axis=1).max())))
            reach = reach * (1.0 + 1e-9) + 1e-9 * spread  # some corner is at least this near
            close = np.flatnonzero(((low <= spots.max(axis=0) + reach) & (high >= spots.min(axis=0) - reach)).all(axis=1))
            near[part], share[part] = _nearest(spots, points, corners[close] if len(close) else corners)
    return _Edit(points, pairs, base.faces, mesh, near, share, edited - (points[near] * share[:, :, None]).sum(axis=1))


def _nearest(spots, points, corners):
    """For every spot the nearest place on some triangles: (their corners, the share of each corner)."""
    a, b, c = (points[corners[:, index]] for index in range(3))
    one, two = b - a, c - a
    out = spots[:, None, :] - a[None]
    d11, d12, d22 = (one * one).sum(1), (one * two).sum(1), (two * two).sum(1)
    e1, e2 = np.einsum("pti,ti->pt", out, one), np.einsum("pti,ti->pt", out, two)
    area = d11 * d22 - d12 * d12
    sound = area > 1e-14 * np.maximum(d11 * d22, 1e-300)
    safe = np.where(sound, area, 1.0)
    v, w = (d22 * e1 - d12 * e2) / safe, (d11 * e2 - d12 * e1) / safe
    inside = sound & (v >= 0.0) & (w >= 0.0) & (v + w <= 1.0)
    along = lambda top, below: np.clip(top / np.where(below > 1e-300, below, 1.0), 0.0, 1.0)
    s1, s2 = along(e1, d11), along(e2, d22)
    s3 = along(e2 - e1 + d11 - d12, d11 + d22 - 2.0 * d12)
    zero = np.zeros_like(s1)
    choices = [(np.where(inside, v, zero), np.where(inside, w, zero)), (s1, zero), (zero, s2), (1.0 - s3, s3)]
    gaps = np.stack([((out - x[:, :, None] * one - y[:, :, None] * two) ** 2).sum(axis=2) for x, y in choices])
    best = gaps.reshape(4, len(spots), -1).transpose(1, 0, 2).reshape(len(spots), -1).argmin(axis=1)
    which, triangle, row = best // len(corners), best % len(corners), np.arange(len(spots))
    x = np.stack([choice[0] for choice in choices])[which, row, triangle]
    y = np.stack([choice[1] for choice in choices])[which, row, triangle]
    return corners[triangle], np.stack([1.0 - x - y, x, y], axis=1)


def _normals(points, faces) -> np.ndarray:
    total = np.zeros_like(points)
    sizes: dict[int, list] = {}
    for face in faces:
        sizes.setdefault(len(face), []).append(face)
    for size, group in sizes.items():
        group = np.array(group)
        spots = points[group]
        area = np.cross(spots, np.roll(spots, -1, axis=1)).sum(axis=1)
        for corner in range(size):
            np.add.at(total, group[:, corner], area)
    length = np.linalg.norm(total, axis=1)
    return total / np.where(length > 1e-15, length, 1.0)[:, None]


def _frames(edit: _Edit, now: np.ndarray) -> np.ndarray:
    """How the model around every base point was turned and stretched, as 3 by 3 matrices."""
    count = len(now)
    before, after = np.zeros((count, 3, 3)), np.zeros((count, 3, 3))
    for one, two in (edit.pairs.T, edit.pairs.T[::-1]):
        old, new = edit.base[two] - edit.base[one], now[two] - now[one]
        size = np.maximum((old ** 2).sum(axis=1), 1e-18)[:, None, None]
        np.add.at(before, one, old[:, :, None] * old[:, None, :] / size)
        np.add.at(after, one, new[:, :, None] * old[:, None, :] / size)
    total = np.trace(before, axis1=1, axis2=2)
    # Around a flat spot nothing says what happens to the height, so there it stays as it was.
    flat = np.linalg.eigvalsh(before)[:, 0] < 0.02 * np.maximum(total, 1e-18)
    old, new = _normals(edit.base, edit.faces), _normals(now, edit.faces)
    weight = np.where(flat, np.maximum(total, 1e-9), 0.0)[:, None, None]
    before += weight * old[:, :, None] * old[:, None, :]
    after += weight * new[:, :, None] * old[:, None, :]
    lost = np.linalg.eigvalsh(before)[:, 0] < 1e-6 * np.maximum(np.trace(before, axis1=1, axis2=2), 1e-18)
    before[lost] = after[lost] = np.eye(3)  # a loose point or edge only moves
    return after @ np.linalg.inv(before)


def _turns(frames) -> np.ndarray:
    """Only the turning, so a pulled out detail keeps its size when the model below grows."""
    left, _sizes, right = np.linalg.svd(frames)
    left[:, :, 2] *= np.sign(np.linalg.det(left @ right))[:, None]
    return left @ right


def applied(mesh, parameters):
    """The edited model, on top of what the modifiers below it make now."""
    from .scene import SceneError
    edit, now = _edit(parameters["edit"]), np.array(mesh.vertices, dtype=float).reshape(-1, 3)
    if len(now) != len(edit.base):
        raise SceneError(f"{NAME} was made on a model with {len(edit.base):,} points, and this would leave {len(now):,} "
                         f"below it. Delete {NAME} first, or use Collapse To on it")
    result = replace(edit.mesh)
    size = max(1e-6, float(np.ptp(edit.base, axis=0).max()))
    if np.abs(now - edit.base).max() <= 1e-9 * size:
        result.vertices = list(edit.mesh.vertices)
    else:
        carried = (now[edit.near] * edit.share[:, :, None]).sum(axis=1)
        far = np.flatnonzero((np.abs(edit.away) > 1e-12 * size).any(axis=1))
        if len(far):
            turns = _turns(_frames(edit, now))[edit.near[far]]
            turns = _turns((turns * edit.share[far][:, :, None, None]).sum(axis=1))
            carried[far] += np.einsum("pij,pj->pi", turns, edit.away[far])
        result.vertices = list(map(tuple, carried.tolist()))
    result.faces = list(edit.mesh.faces)
    result.uv_maps = {name: [list(corners) for corners in maps] for name, maps in edit.mesh.uv_maps.items()}
    result.face_material_ids, result.face_smoothing = list(edit.mesh.face_material_ids), list(edit.mesh.face_smoothing)
    return result


def settings_problem(parameters) -> str | None:
    text = parameters["edit"]
    return _text_problem(text) if isinstance(text, str) else "The saved Edit Poly data is damaged"


@lru_cache(maxsize=256)
def _text_problem(text: str) -> str | None:
    from .scene import SceneError
    try:
        _edit(text)
    except SceneError as exc:
        return str(exc)
    return None


def misfit(obj) -> str | None:
    """Why an Edit Poly no longer fits what is below it, or ``None``."""
    last = max((index for index, item in enumerate(obj.modifiers) if item["type"] == KIND), default=None)
    if last is None:
        return None
    try:
        replace(obj, modifiers=obj.modifiers[:last + 1]).shown_mesh()
    except ValueError as exc:
        return str(exc)
    return None


def moved(parameters, shift) -> dict:
    """The settings after the pivot moved, turned or was scaled."""
    from .soft_selection import world_points
    data = unpack(parameters["edit"])
    change = lambda mesh: {**mesh, "vertices": world_points(shift, mesh["vertices"]).tolist()}
    return {"edit": pack({"base": change(data["base"]), "mesh": change(data["mesh"])})}


# -- levels ------------------------------------------------------------------

def _mesh(data):
    from .scene import MeshData
    mesh = MeshData.from_dict(data)
    return replace(mesh, face_material_ids=list(mesh.face_material_ids))


def level_id(obj) -> str | None:
    """Which Edit Poly is open. ``None`` is the object itself."""
    return None if obj.below is None else unpack(obj.below)["id"]


def flattened(obj):
    """The object opened at the bottom, where every Edit Poly is a modifier."""
    if obj.below is None:
        return obj
    level = unpack(obj.below)
    lower = replace(obj, mesh=_mesh(level["mesh"]), modifiers=copy.deepcopy(level["modifiers"]),
                    spline=copy.deepcopy(level["spline"]), shape=copy.deepcopy(level["shape"]), below=None)
    base = lower.shown_mesh()
    edit = pack({"base": {"vertices": [list(spot) for spot in base.vertices], "faces": [list(face) for face in base.faces]},
                 "mesh": obj.mesh.to_dict()})
    lower.modifiers += [{"id": level["id"], "name": level["name"], "type": KIND, "enabled": True,
                         "parameters": {"edit": edit}}, *obj.modifiers]
    return lower


def _packed(obj, modifiers, new: str, name: str) -> str:
    """What is under an Edit Poly. ``obj`` is opened at the bottom."""
    return pack({"id": new, "name": name, "mesh": obj.mesh.to_dict(), "modifiers": modifiers, "spline": obj.spline,
                 "shape": obj.shape})


def opened(obj, modifier_id: str | None):
    """The object opened where this modifier can be changed: ``None`` for the object itself."""
    if within_reach(obj, modifier_id):
        return obj
    obj = flattened(obj)
    index = next((i for i, item in enumerate(obj.modifiers) if item["id"] == modifier_id and item["type"] == KIND), None)
    if index is None:
        return obj
    item, under = obj.modifiers[index], obj.modifiers[:index]
    return replace(obj, mesh=applied(replace(obj, modifiers=under).shown_mesh(), item["parameters"]),
                   modifiers=obj.modifiers[index + 1:], spline=None, shape=None,
                   below=_packed(obj, under, item["id"], item["name"]))


def within_reach(obj, modifier_id: str | None) -> bool:
    """Whether this row of the Modifier Stack can be changed without opening another level."""
    return level_id(obj) == modifier_id or any(
        item["id"] == modifier_id and item["type"] != KIND for item in obj.modifiers)


def stack(obj) -> list[dict]:
    """Every modifier, the oldest first. The open Edit Poly is one of them."""
    if obj.below is None:
        return list(obj.modifiers)
    level = unpack(obj.below)
    return [*level["modifiers"], {"id": level["id"], "name": level["name"], "type": KIND, "enabled": True}, *obj.modifiers]


@lru_cache(maxsize=32)
def base_shape(text: str) -> tuple[str | None, bool]:
    """(the starter shape, whether it is a line) of the object itself, from what is under an open Edit Poly."""
    from .shapes import fingerprint
    level = unpack(text)
    shape = level["shape"]
    alive = shape is not None and shape.get("fingerprint") == fingerprint(
        [tuple(map(float, spot)) for spot in level["mesh"]["vertices"]], level["mesh"]["faces"])
    return shape["kind"] if alive else None, level["spline"] is not None


def below_problem(obj) -> str | None:
    """Why what is under the open Edit Poly cannot be used, or ``None``."""
    if not isinstance(obj.below, str):
        return "The saved Edit Poly data is damaged"
    return _below_problem(obj.below, obj.id, obj.name)


@lru_cache(maxsize=256)
def _below_problem(text: str, object_id: str, name: str) -> str | None:
    from .scene import SceneError, SceneObject
    try:
        level = unpack(text)
        if (set(level) != _LEVEL or not isinstance(level["name"], str) or not level["name"].strip()
                or len(level["name"]) > 128 or str(uuid.UUID(level["id"])) != level["id"]):
            return "The saved Edit Poly data is damaged"
        SceneObject.from_dict({"id": object_id, "name": name, "mesh": level["mesh"], "shape": level["shape"],
                               "modifiers": copy.deepcopy(level["modifiers"]), "spline": level["spline"]})
    except SceneError as exc:
        return str(exc)
    except (ValueError, KeyError, TypeError, AttributeError):
        return "The saved Edit Poly data is damaged"
    return None


def shifted_below(text: str, shift) -> str:
    """Everything under the open Edit Poly after the pivot moved."""
    from .line_models import shifted
    from .shapes import fingerprint
    from .soft_selection import world_points
    level = unpack(text)
    mesh, shape = level["mesh"], level["shape"]
    spots = list(map(tuple, world_points(shift, mesh["vertices"]).tolist()))
    faces = [tuple(face) for face in mesh["faces"]]
    if shape is not None and fingerprint(list(map(tuple, mesh["vertices"])), faces) == shape.get("fingerprint"):
        shape = {**shape, "fingerprint": fingerprint(spots, faces)}
    return pack({**level, "mesh": {**mesh, "vertices": spots}, "shape": shape,
                 "modifiers": shifted(copy.deepcopy(level["modifiers"]), shift)})


# -- in the scene ----------------------------------------------------------

def _put(scene, obj, made) -> None:
    """Give an object the state of an opened copy."""
    if made is obj:
        return
    obj.mesh, obj.modifiers, obj.spline, obj.shape, obj.below = made.mesh, made.modifiers, made.spline, made.shape, made.below
    if scene.component_object_id == obj.id:  # its points have other numbers now
        scene.set_object_selection(list(scene.selected_object_ids), scene.active_object_id)


def _object(scene, object_id: str):
    from .deforms import refusal
    from .scene import SceneError
    obj = scene._object(object_id)
    levels = obj.below is not None or any(item["type"] == KIND for item in obj.modifiers)
    wrong = refusal(replace(obj, spline=None), NAME) if levels else None  # a flat line may have one that waits above it
    if wrong:
        raise SceneError(wrong)
    return obj


def add_edit_poly(scene, object_id: str) -> str:
    """Put a new Edit Poly on top and open it. Returns its ID."""
    from .deforms import refusal
    from .scene import SceneError
    obj = scene._object(object_id)
    wrong = refusal(obj, NAME)
    if wrong:
        raise SceneError(wrong)
    shown, whole, new = obj.shown_mesh(), flattened(obj), str(uuid.uuid4())
    if not shown.vertices:
        raise SceneError(f"{obj.name} has no points to edit")
    _put(scene, obj, replace(obj, mesh=_mesh(shown.to_dict()), modifiers=[], spline=None, shape=None,
                             below=_packed(whole, whole.modifiers, new, NAME)))
    return new


def open_modifier(scene, object_id: str, modifier_id: str | None = None) -> str | None:
    """Open the level where a modifier can be changed. Returns the Edit Poly that is open now."""
    from .scene import SceneError
    obj = _object(scene, object_id)
    if modifier_id is not None and all(item["id"] != modifier_id for item in stack(obj)):
        raise SceneError(f"{obj.name} no longer has that modifier")
    _put(scene, obj, opened(obj, modifier_id))
    return level_id(obj)


def change_stack(scene, object_id: str, items) -> None:
    """Give all modifiers a new order, names and switches at once: [{"id", "name", "enabled"}], the oldest first.

    Modifiers that are left out are removed. An item with ``copy_of`` is a copy of that modifier.
    The open Edit Poly stays open, unless it was removed or turned off.
    """
    from .scene import SceneError
    obj = _object(scene, object_id)
    present, whole = level_id(obj), flattened(obj)
    known, modifiers = {item["id"]: item for item in whole.modifiers}, []
    if not isinstance(items, (list, tuple)) or any(not isinstance(item, dict) for item in items):
        raise SceneError("The modifiers must be a list")
    for item in items:
        source = known.get(item.get("copy_of", item.get("id")))
        if source is None:
            raise SceneError(f"{obj.name} no longer has that modifier")
        modifiers.append({**copy.deepcopy(source), **{key: item[key] for key in ("id", "name", "enabled") if key in item}})
    trial, aside = replace(whole, modifiers=[]), type(scene)()
    aside.objects[trial.id] = trial
    aside.set_object_modifiers(trial.id, modifiers)  # with all of its checks
    back = next((item for item in trial.modifiers if item["id"] == present), None)
    _put(scene, obj, opened(trial, present) if back is not None and back["enabled"] else trial)
