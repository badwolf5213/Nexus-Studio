# SPDX-License-Identifier: GPL-2.0-or-later
"""Models made from lines, like the Extrude modifier of 3ds Max.

The line itself never changes: Extrude is the first entry of ``SceneObject.modifiers``, and the
surface is worked out from the line whenever it is shown. Editing the points, the size or the
steps therefore changes the model along with the line. ``SceneObject.shown_mesh`` is the way in.
"""

from __future__ import annotations

from functools import lru_cache
import json
import math
import uuid

import numpy as np

from .splines import _segment_ends, controls, curve, handles

LEAST = 1e-6  # shortest height in meters
MOST = 100_000.0
MAX_SEGMENTS = 200
MAX_CORNERS = 1024  # around the outline; larger polygons cannot be cut into triangles
MAX_FACES = 100_000
UV_MAP = "UVMap"
DEFAULTS = {"amount": 1.0, "segments": 1, "cap_start": True, "cap_end": True, "direction": [0.0, 0.0, 1.0]}


def extrusion(obj) -> dict | None:
    """The Extrude modifier of an object, also while it is switched off."""
    return next((item for item in obj.modifiers if item["type"] == "extrude"), None)


def is_flat(obj) -> bool:
    """Whether this is a line that shows no surface."""
    if obj.spline is None:
        return False
    found = extrusion(obj)
    return found is None or not found["enabled"]


def with_extrusion(modifiers, amount: float, **settings) -> list[dict]:
    """The same modifiers with an Extrude of this height, which is switched on and comes first."""
    rest = [item for item in modifiers if item["type"] != "extrude"]
    old = next((item for item in modifiers if item["type"] == "extrude"), None)
    if abs(amount) < LEAST:
        return rest
    values = {**DEFAULTS, **(old["parameters"] if old else {}), **settings, "amount": float(amount)}
    return [{"id": old["id"] if old else str(uuid.uuid4()), "name": old["name"] if old else "Extrude",
             "type": "extrude", "enabled": True, "parameters": values}, *rest]


def problem(obj) -> str | None:
    """Why the modifiers do not fit this object, or ``None``."""
    kinds = [item["type"] for item in obj.modifiers]
    if obj.spline is None:
        return f"{obj.name} is not a line. Extrude polygons at the Polygon level instead" if "extrude" in kinds else None
    if not kinds:
        return None
    if "extrude" not in kinds:
        return f"{obj.name} is a line and has no surface. Use Extrude on it first"
    if kinds[0] != "extrude" or kinds.count("extrude") > 1:
        return "Extrude makes the surface, so there can be only one and it has to be the first modifier"
    if is_flat(obj):
        return None
    corners = len(curve(obj.mesh.vertices, obj.spline).points)
    if corners > MAX_CORNERS:
        return (f"This line has {corners:,} pieces, and Extrude can use {MAX_CORNERS:,}. "
                "Lower its Steps or remove some points")
    if corners * obj.modifiers[0]["parameters"]["segments"] > MAX_FACES:
        return f"That would make more than {MAX_FACES:,} polygons. Use fewer segments"
    if len(kinds) > 1:
        try:
            _build(*_key(obj))
        except (ValueError, ArithmeticError) as exc:
            return f"A modifier after Extrude cannot follow this change: {exc}"
    return None


def shown_mesh(obj):
    """The surface of a line, or its own mesh without polygons while it is flat."""
    if is_flat(obj):
        return obj.mesh
    key = _key(obj)
    try:
        made = _build(*key)
    except (ValueError, ArithmeticError):
        made = _build(*key[:2], json.dumps(obj.modifiers[:1]))  # only while dragging: finished edits were checked
    from .scene import MeshData
    return MeshData(list(made.vertices), list(made.faces), {name: list(uvs) for name, uvs in made.uv_maps.items()},
                    made.active_uv_map, list(made.face_material_ids), list(made.face_smoothing))


def _key(obj):
    return tuple(obj.mesh.vertices), json.dumps(obj.spline), json.dumps(obj.modifiers)


@lru_cache(maxsize=16)
def _build(vertices, spline: str, modifiers: str):
    stack = json.loads(modifiers)
    mesh = extruded(vertices, json.loads(spline), stack[0]["parameters"])
    return mesh.evaluated(stack[1:]) if len(stack) > 1 else mesh


def _outline(vertices, spline):
    """(corners, whether the line turns sharply at each of them) without corners on top of each other."""
    line = curve(vertices, spline)
    points, closed = line.points, spline["closed"]
    ends = _segment_ends(handles(controls(vertices), spline["types"], closed), closed)

    def way(spots):  # the direction in which a stretch starts
        for spot in spots[1:]:
            size = np.linalg.norm(spot - spots[0])
            if size > 1e-12:
                return (spot - spots[0]) / size
        return None

    sharp = np.zeros(len(points), dtype=bool)
    for index in np.flatnonzero(line.amounts == 0.0):
        segment = int(line.segments[index])
        before = way(ends[segment - 1][::-1]) if segment or closed else None
        after = way(ends[segment])
        sharp[index] = before is None or after is None or float(before @ after) > -math.cos(math.radians(1.0))
    keep = np.ones(len(points), dtype=bool)
    keep[1:] = np.linalg.norm(np.diff(points, axis=0), axis=1) > 1e-9
    for index in np.flatnonzero(~keep)[::-1]:  # a corner that goes passes its sharpness on
        sharp[index - 1] |= sharp[index]
    if closed:
        keep[-1] = False
    points, sharp = points[keep], sharp[keep]
    while closed and len(points) > 1 and np.linalg.norm(points[-1] - points[0]) <= 1e-9:
        sharp[0] |= sharp[-1]
        points, sharp = points[:-1], sharp[:-1]
    return points, sharp


def _flattened(points, up):
    """The corners as seen along the direction of the extrusion."""
    side = np.cross(up, np.eye(3)[int(np.argmin(np.abs(up)))])
    side /= np.linalg.norm(side)
    return np.stack((points @ side, points @ np.cross(up, side)), axis=1)


def _area(flat) -> float:
    x, y = (flat - flat[0]).T
    return float(x @ np.roll(y, -1) - y @ np.roll(x, -1)) / 2.0


def _crosses(flat) -> bool:
    """Whether a closed outline runs through or along itself."""
    start, end = flat, np.roll(flat, -1, axis=0)
    size = float(np.ptp(flat, axis=0).max()) or 1.0

    def side(a, b, c):
        value = ((b[..., 0] - a[..., 0]) * (c[..., 1] - a[..., 1]) - (b[..., 1] - a[..., 1]) * (c[..., 0] - a[..., 0]))
        return np.where(np.abs(value) <= 1e-12 * size * size, 0.0, np.sign(value))

    a, b, c, d = start[:, None], end[:, None], start[None], end[None]
    first, second, third, fourth = side(a, b, c), side(a, b, d), side(c, d, a), side(c, d, b)
    low, high = np.minimum(start, end), np.maximum(start, end)
    near = ((low[:, None] <= high[None] + 1e-9 * size) & (low[None] <= high[:, None] + 1e-9 * size)).all(axis=2)
    hit = near & (first * second <= 0.0) & (third * fourth <= 0.0)
    count = len(flat)
    index = np.arange(count)
    apart = (index[:, None] - index[None]) % count
    if (hit & (apart > 1) & (apart < count - 1)).any():
        return True
    after = np.roll(end, -1, axis=0) - end  # neighbors share a corner; folding straight back is also crossing
    along = end - start
    turn = along[:, 0] * after[:, 1] - along[:, 1] * after[:, 0]
    return bool(((np.abs(turn) <= 1e-12 * size * size) & ((along * after).sum(axis=1) < 0.0)).any())


def ends_stay_open(obj) -> bool:
    """Whether Cap Start and Cap End cannot work because the outline crosses itself."""
    if is_flat(obj) or not obj.spline["closed"]:
        return False
    settings = extrusion(obj)["parameters"]
    if not (settings["cap_start"] or settings["cap_end"]):
        return False
    return not _can_close(_outline(obj.mesh.vertices, obj.spline)[0], np.array(settings["direction"], dtype=float))


def _can_close(points, direction) -> bool:
    if len(points) < 3:
        return False
    flat = _flattened(points, direction / np.linalg.norm(direction))
    size = float(np.ptp(flat, axis=0).max())
    return abs(_area(flat)) > 1e-9 * size * size and not _crosses(flat)


def extruded(vertices, spline, settings):
    """Pull a line along a direction. Closed lines become a solid, open ones a wall."""
    from .gpu_viewport import _triangulate
    from .scene import MeshData, SceneError
    points, sharp = _outline(vertices, spline)
    count, closed = len(points), spline["closed"] and len(points) > 2
    if count < 2:
        raise SceneError("All points of this line are in the same spot")
    up = np.array(settings["direction"], dtype=float)
    up /= np.linalg.norm(up)
    amount, segments = settings["amount"], settings["segments"]
    flat = _flattened(points, up)
    # Sides and ends face outward, whichever way the line was drawn or pulled.
    turned = (closed and _area(flat) < 0.0) != (amount < 0.0)
    rings = points[None] + (up * amount)[None, None] * (np.arange(segments + 1) / segments)[:, None, None]
    strips = count if closed else count - 1
    lengths = np.linalg.norm(np.roll(points, -1, axis=0) - points, axis=1)[:strips]
    along = np.concatenate(([0.0], np.cumsum(lengths))).tolist()  # textures are one meter wide
    levels = (abs(amount) * np.arange(segments + 1) / segments).tolist()
    groups = _strip_groups(sharp, strips, closed)
    faces, uvs, smoothing = [], [], []
    for level in range(segments):
        low, high = level * count, (level + 1) * count
        for strip in range(strips):
            after = (strip + 1) % count
            face = (low + strip, low + after, high + after, high + strip)
            uv = [(along[strip], levels[level]), (along[strip + 1], levels[level]),
                  (along[strip + 1], levels[level + 1]), (along[strip], levels[level + 1])]
            faces.append(face[::-1] if turned else face)
            uvs.append(uv[::-1] if turned else uv)
            smoothing.append(groups[strip])
    if closed and (settings["cap_start"] or settings["cap_end"]) and _can_close(points, up):
        heights = points @ up
        level_enough = np.ptp(heights) <= 1e-7 * max(1.0, float(np.ptp(flat, axis=0).max()))
        outline = [tuple(range(count))] if level_enough else _triangulate(list(map(tuple, points.tolist())))
        spots = (flat - flat.min(axis=0)).tolist()
        for wanted, start, backward in ((settings["cap_start"], 0, not turned),
                                        (settings["cap_end"], segments * count, turned)):
            for corners in outline if wanted else ():
                corners = corners[::-1] if backward else corners
                faces.append(tuple(start + index for index in corners))
                uvs.append([tuple(spots[index]) for index in corners])
                smoothing.append(0)
    return MeshData(list(map(tuple, rings.reshape(-1, 3).tolist())), faces, {UV_MAP: uvs}, UV_MAP, [], smoothing)


def _strip_groups(sharp, strips: int, closed: bool) -> list[int]:
    """Smoothing groups that round off curves and keep the corners of the line hard."""
    if closed and sharp.sum() == 1:  # both sides of the only corner belong to one curve: change groups halfway
        first, half = int(np.argmax(sharp)), strips // 2
        groups = [1] * half + [2] * (strips - half)
        groups[half - 1] |= 4
        groups[half] |= 4
        return groups[strips - first:] + groups[:strips - first]
    runs, run = [], 0
    for strip in range(strips):
        run += bool(strip and sharp[strip])
        runs.append(run)
    if closed and not sharp[0]:  # the last stretch runs smoothly into the first
        runs = [0 if item == run else item for item in runs]
        run = max(runs)
    groups = [1 << (item % 2) for item in runs]
    if closed and run and run % 2 == 0:  # first and last meet, so they must differ
        groups = [4 if item == run else group for item, group in zip(runs, groups)]
    return groups


# -- changing the scene -------------------------------------------------------


def extrude_line(scene, object_id: str, amount: float, segments=None, cap_start=None, cap_end=None) -> None:
    """Give a line a height, or change the height it has."""
    from .scene import SceneError, _number
    obj = scene._object(object_id)
    if obj.spline is None:
        raise SceneError(f"{obj.name} is not a line. Extrude polygons at the Polygon level instead")
    amount = _number(amount, "Extrude amount")
    if abs(amount) < LEAST:
        raise SceneError("Extrude needs a height other than zero")
    settings = {"segments": segments, "cap_start": cap_start, "cap_end": cap_end}
    scene.set_object_modifiers(object_id, with_extrusion(
        obj.modifiers, amount, **{key: value for key, value in settings.items() if value is not None}))


def to_editable_poly(scene, object_id: str) -> None:
    """Keep the surface an object shows and drop the line and modifiers it came from."""
    from .scene import SceneError
    obj = scene._object(object_id)
    if obj.group:
        raise SceneError("Open the group and select an object in it first")
    if is_flat(obj):
        raise SceneError(f"{obj.name} is a line and has no surface. Use Extrude on it first")
    if obj.modifiers and (obj.skin_binding is not None or obj.unresolved_skin is not None
                          or obj.collada_skin_controller is not None or obj.cloth_settings is not None):
        raise SceneError(f"{obj.name} is attached to a skeleton or is cloth, which its modifiers would break")
    obj.mesh = obj.shown_mesh()
    obj.modifiers, obj.spline, obj.shape = [], None, None
    if scene.component_object_id == object_id:
        scene.set_object_selection(list(scene.selected_object_ids), scene.active_object_id)


def shifted(modifiers, shift) -> list[dict]:
    """The modifiers after the pivot moved, so the model keeps its place and form."""
    result = []
    for item in modifiers:
        if item["type"] == "extrude":
            old = item["parameters"]
            way = np.asarray(shift, dtype=float)[:3, :3] @ np.array(old["direction"], dtype=float)
            size = float(np.linalg.norm(way))
            way = np.where(np.abs(way / size) < 1e-15, 0.0, way / size)
            amount = old["amount"] if abs(size - 1.0) < 1e-12 else old["amount"] * size
            item = {**item, "parameters": {**old, "direction": way.tolist(), "amount": amount}}
        result.append(item)
    return result


def only_extruded(obj) -> bool:
    """Whether every modifier can follow a pivot that turns or loses an uneven scale."""
    return all(item["type"] == "extrude" for item in obj.modifiers)
