# SPDX-License-Identifier: GPL-2.0-or-later
"""Models made from lines, like the Extrude, Lathe and Sweep modifiers and Loft of 3ds Max.

The line itself never changes: one of these is the first entry of ``SceneObject.modifiers``, and the
surface is worked out from the line whenever it is shown. Editing the points, the size or the
steps therefore changes the model along with the line. ``SceneObject.shown_mesh`` is the way in.
The math of Sweep is in sweeps.py and that of Loft in lofts.py.
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass, replace
import json
import math
from threading import Lock
import uuid

import numpy as np

from .deforms import DEFAULTS as DEFORMS, moved as moved_deform
from .ffd import moved as moved_ffd
from .slicing import moved as moved_slice
from .symmetry import moved as moved_symmetry
from .splines import _segment_ends, controls, curve, curves, handles, parts_of, single
from .railings import DEFAULTS as RAILING, moved as moved_railing, railed, settings_problem as railing_problem
from .roofs import DEFAULTS as ROOF, moved as moved_roof, roofed, settings_problem as roof_problem
from .walls import DEFAULTS as WALL, moved as moved_wall, settings_problem as wall_problem, walled

LEAST = 1e-6  # shortest height in meters
MOST = 100_000.0
MAX_SEGMENTS = 200
MAX_CORNERS = 1024  # around the outline; larger polygons cannot be cut into triangles
MAX_FACES = 100_000
UV_MAP = "UVMap"
DEFAULTS = {
    "extrude": {"amount": 1.0, "segments": 1, "cap_start": True, "cap_end": True, "direction": [0.0, 0.0, 1.0]},
    # ``axis`` is a spot the axis goes through, in the space of the line
    "lathe": {"degrees": 360.0, "segments": 16, "cap_start": True, "cap_end": True, "flip": False,
              "axis": [0.0, 0.0, 0.0], "direction": [0.0, 1.0, 0.0]},
    # ``direction`` is up for the section, ``shape`` a copy of the line picked as the section
    "sweep": {"section": "cylinder", "shape": None, "scale": 1.0, "radius": 0.05, "length": 0.1, "width": 0.1,
              "thickness": 0.0125, "corner_radius": 0.0, "steps": 6, "angle": 0.0, "offset_x": 0.0, "offset_y": 0.0,
              "align": -1, "mirror_x": False, "mirror_y": False, "smooth_section": True, "smooth_path": True,
              "banking": True, "flip": False, "cap_start": True, "cap_end": True, "direction": [0.0, 0.0, 1.0]},
    # ``shapes`` are copies of picked lines: {"place": percent of the path, "shape", "scale", "angle"}
    "loft": {"shapes": [], "steps": 8, "linear": False, "smooth_section": True, "smooth_path": True, "banking": True,
             "flip": False, "cap_start": True, "cap_end": True, "mirror": False, "direction": [0.0, 0.0, 1.0]},
    "wall": WALL,
    "railing": RAILING,
    "roof": ROOF,
}
NAMES = {"extrude": "Extrude", "lathe": "Lathe", "sweep": "Sweep", "loft": "Loft", "wall": "Wall",
         "railing": "Railing", "roof": "Roof"}


def surface_maker(obj, kind: str | None = None) -> dict | None:
    """The Extrude, Lathe, Sweep or Loft modifier of an object, also while it is switched off."""
    return next((item for item in obj.modifiers if item["type"] in DEFAULTS and kind in (None, item["type"])), None)


def shape_problem(kind: str, values) -> str | None:
    """Why these settings of Extrude, Lathe or Sweep cannot be used, or ``None``."""
    if kind == "sweep":
        from .sweeps import settings_problem
        return settings_problem(values)
    if kind == "loft":
        from .lofts import settings_problem
        return settings_problem(values)
    if kind == "wall":
        return wall_problem(values)
    if kind == "railing":
        return railing_problem(values)
    if kind == "roof":
        return roof_problem(values)

    def number(value):
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)

    def spot(value):
        return isinstance(value, (list, tuple)) and len(value) == 3 and all(map(number, value))

    if kind == "extrude" and not (number(values["amount"]) and LEAST <= abs(values["amount"]) <= MOST):
        return "Extrude needs a height other than zero, of at most 100,000 meters"
    if kind == "lathe" and not (number(values["degrees"]) and 1.0 <= values["degrees"] <= 360.0):
        return "Lathe degrees must be from 1 to 360"
    least = 3 if kind == "lathe" else 1
    if type(values["segments"]) is not int or not least <= values["segments"] <= MAX_SEGMENTS:
        return f"{NAMES[kind]} segments must be from {least} to {MAX_SEGMENTS}"
    if any(type(values[key]) is not bool for key in ("cap_start", "cap_end", "flip") if key in values):
        return "Cap Start, Cap End and Flip Normals must be on or off"
    if not spot(values["direction"]) or math.hypot(*values["direction"]) < 1e-9 or not spot(values.get("axis", (0,) * 3)):
        return f"{NAMES[kind]} needs a direction"
    return None


def is_flat(obj) -> bool:
    """Whether this is a line that shows no surface."""
    if obj.spline is None:
        return False
    found = surface_maker(obj)
    return found is None or not found["enabled"]


def with_maker(modifiers, kind: str, /, **settings) -> list[dict]:
    """The same modifiers with this surface maker switched on and first. It replaces another one."""
    rest = [item for item in modifiers if item["type"] not in DEFAULTS]
    old = next((item for item in modifiers if item["type"] == kind), None)
    if kind == "extrude" and abs(settings.get("amount", 1.0)) < LEAST:
        return rest
    return [{"id": old["id"] if old else str(uuid.uuid4()), "name": old["name"] if old else NAMES[kind],
             "type": kind, "enabled": True,
             "parameters": {**DEFAULTS[kind], **(old["parameters"] if old else {}), **settings}}, *rest]


def problem(obj) -> str | None:
    """Why the modifiers do not fit this object, or ``None``."""
    kinds = [item["type"] for item in obj.modifiers]
    makers = [kind for kind in kinds if kind in DEFAULTS]
    if obj.spline is None:
        if makers:
            return (f"{obj.name} is not a line. Extrude polygons at the Polygon level instead" if "extrude" in makers
                    else f"{obj.name} is not a line, and {NAMES[makers[0]]} only works on lines")
        return None
    if not kinds:
        return None
    if not makers:
        return f"{obj.name} is a line and has no surface. Use Extrude on it first"
    if kinds[0] not in DEFAULTS or len(makers) > 1:
        return "Extrude, Lathe, Sweep, Loft, Wall, Railing or Roof makes the surface, so there can be only one and it has to be the first modifier"
    if is_flat(obj):
        return None
    name, corners = NAMES[kinds[0]], sum(len(line.points) for line in curves(obj.mesh.vertices, obj.spline))
    if corners > MAX_CORNERS and kinds[0] not in ("sweep", "loft"):
        return (f"This line has {corners:,} pieces, and {name} can use {MAX_CORNERS:,}. "
                "Lower its Steps or remove some points")
    if corners * obj.modifiers[0]["parameters"].get("segments", 1) > MAX_FACES:
        return f"That would make more than {MAX_FACES:,} polygons. Use fewer segments"
    try:
        _build(*_key(obj))
    except (ValueError, ArithmeticError) as exc:
        return str(exc) if len(kinds) == 1 else f"A modifier after {name} cannot follow this change: {exc}"
    return None


def shown_mesh(obj):
    """The surface of a line, or its own mesh without polygons while it is flat."""
    if is_flat(obj):
        return obj.mesh
    from .scene import MeshData
    key = _key(obj)
    try:
        made = _build(*key)
    except (ValueError, ArithmeticError):  # only while dragging: finished edits were checked
        try:
            made = _build(*key[:2], json.dumps(obj.modifiers[:1]))
        except (ValueError, ArithmeticError):
            return MeshData([], [])
    return MeshData(list(made.vertices), list(made.faces), {name: list(uvs) for name, uvs in made.uv_maps.items()},
                    made.active_uv_map, list(made.face_material_ids), list(made.face_smoothing))


def _key(obj):
    return tuple(obj.mesh.vertices), json.dumps(obj.spline), json.dumps(obj.modifiers)


class _Remembered:
    """The newest models. Every edit checks all of them, so a whole scene has to fit; huge ones go sooner."""

    def __init__(self, polygons: int = 400_000, least: int = 16):
        self.polygons, self.least = polygons, least
        self.found, self.total, self.lock = OrderedDict(), 0, Lock()

    def __call__(self, *key):
        with self.lock:
            mesh = self.found.get(key)
            if mesh is not None:
                self.found.move_to_end(key)
                return mesh
        mesh = _make(*key)
        with self.lock:
            if key not in self.found:
                self.found[key] = mesh
                self.total += len(mesh.faces) + 1
                while self.total > self.polygons and len(self.found) > self.least:
                    self.total -= len(self.found.popitem(last=False)[1].faces) + 1
        return mesh


_build = _Remembered()


def _make(vertices, spline: str, modifiers: str):
    stack = json.loads(modifiers)
    from .lofts import lofted
    from .sweeps import swept
    maker = {"extrude": extruded, "lathe": lathed, "sweep": swept, "loft": lofted, "wall": walled,
             "railing": railed, "roof": roofed}[stack[0]["type"]]
    mesh = maker(vertices, json.loads(spline), stack[0]["parameters"])
    return mesh.evaluated(stack[1:]) if len(stack) > 1 else mesh


@dataclass(frozen=True)
class Outline:
    points: np.ndarray  # corners in space
    sharp: np.ndarray  # whether the line turns sharply at each of them
    closed: bool

    def __len__(self):
        return len(self.points)

    def reversed(self) -> Outline:
        return replace(self, points=self.points[::-1], sharp=self.sharp[::-1])


def _outlines(vertices, spline) -> list[Outline]:
    found = [_outline(vertices[3 * part[0]:3 * part[1]], single(spline, part)) for part in parts_of(spline)]
    return [line for line in found if len(line) > 1]


def _outline(vertices, spline) -> Outline:
    """One line without corners on top of each other."""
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
    return Outline(points, sharp, closed and len(points) > 2)


def _flattened(points, up):
    """The corners as seen along the direction of the extrusion."""
    side = np.cross(up, np.eye(3)[int(np.argmin(np.abs(up)))])
    side /= np.linalg.norm(side)
    return np.stack((points @ side, points @ np.cross(up, side)), axis=1)


def _area(flat) -> float:
    x, y = (flat - flat[0]).T
    return float(x @ np.roll(y, -1) - y @ np.roll(x, -1)) / 2.0


def _crosses(rings) -> bool:
    """Whether closed outlines run through or along themselves or each other."""
    start = np.concatenate(rings)
    end = np.concatenate([np.roll(ring, -1, axis=0) for ring in rings])
    size = float(np.ptp(start, axis=0).max()) or 1.0

    def side(a, b, c):
        value = ((b[..., 0] - a[..., 0]) * (c[..., 1] - a[..., 1]) - (b[..., 1] - a[..., 1]) * (c[..., 0] - a[..., 0]))
        return np.where(np.abs(value) <= 1e-12 * size * size, 0.0, np.sign(value))

    a, b, c, d = start[:, None], end[:, None], start[None], end[None]
    first, second, third, fourth = side(a, b, c), side(a, b, d), side(c, d, a), side(c, d, b)
    low, high = np.minimum(start, end), np.maximum(start, end)
    near = ((low[:, None] <= high[None] + 1e-9 * size) & (low[None] <= high[:, None] + 1e-9 * size)).all(axis=2)
    hit = near & (first * second <= 0.0) & (third * fourth <= 0.0)
    offset = 0
    for ring in rings:  # neighbors share a corner; folding straight back is also crossing
        numbers = np.arange(len(ring))
        after = np.roll(numbers, -1)
        hit[offset + numbers, offset + numbers] = False
        hit[offset + numbers, offset + after] = hit[offset + after, offset + numbers] = False
        along = np.roll(ring, -1, axis=0) - ring
        follow = np.roll(along, -1, axis=0)
        turn = along[:, 0] * follow[:, 1] - along[:, 1] * follow[:, 0]
        if ((np.abs(turn) <= 1e-12 * size * size) & ((along * follow).sum(axis=1) < 0.0)).any():
            return True
        offset += len(ring)
    return bool(hit.any())


def _inside(spot, ring) -> bool:
    start, end = ring, np.roll(ring, -1, axis=0)
    spans = (start[:, 1] > spot[1]) != (end[:, 1] > spot[1])
    a, b = start[spans], end[spans]
    return bool(np.count_nonzero(spot[0] < a[:, 0] + (spot[1] - a[:, 1]) / (b[:, 1] - a[:, 1]) * (b[:, 0] - a[:, 0])) % 2)


def _regions(lines, up):
    """(lines, [[outer, *holes]] or ``None`` when the ends cannot be filled).

    Outer lines are turned to run counterclockwise seen from ``up``, and holes the other way.
    """
    rings = {index: _flattened(line.points, up) for index, line in enumerate(lines) if line.closed}
    areas = {index: _area(ring) for index, ring in rings.items()}
    around = {index: [other for other in rings if other != index and abs(areas[other]) > abs(areas[index])
                      and _inside(rings[index][0], rings[other])] for index in rings}
    result = list(lines)
    for index in rings:
        if (areas[index] < 0.0) != bool(len(around[index]) % 2):
            result[index] = lines[index].reversed()
    extent = max((float(np.ptp(ring, axis=0).max()) for ring in rings.values()), default=0.0)
    if not rings:
        return result, []
    if min(map(abs, areas.values())) <= 1e-9 * extent * extent or _crosses(list(rings.values())):
        return result, None
    groups = []
    for index in rings:
        if len(around[index]) % 2 == 0:
            groups.append([index, *(other for other in rings if len(around[other]) == len(around[index]) + 1
                                    and index in around[other])])
    return result, groups


def _caps(lines, groups, up):
    """Polygons that fill the closed lines, as corner numbers counted over all lines, or ``None``."""
    starts = np.concatenate(([0], np.cumsum([len(line) for line in lines]))).astype(int)
    points = np.concatenate([line.points for line in lines])
    flat, found = _flattened(points, up), []
    for group in groups:
        rings = [list(range(starts[index], starts[index + 1])) for index in group]
        numbers = [number for ring in rings for number in ring]
        level = np.ptp(points[numbers] @ up) <= 1e-7 * max(1.0, float(np.ptp(flat[numbers], axis=0).max()))
        if len(rings) == 1 and level:
            found.append(tuple(rings[0]))
            continue
        cut = _triangles(flat, rings)
        if cut is None:
            return None
        found += cut
    return found


def _triangles(flat, rings):
    """Cut an outline with holes into triangles without adding corners, or ``None`` when that fails."""
    def side(a, b, c):
        return (b[..., 0] - a[..., 0]) * (c[..., 1] - a[..., 1]) - (b[..., 1] - a[..., 1]) * (c[..., 0] - a[..., 0])

    numbers = [number for ring in rings for number in ring]
    size = float(np.ptp(flat[numbers], axis=0).max())
    tiny = 1e-12 * size * size
    start = flat[numbers]
    end = flat[[number for ring in rings for number in ring[1:] + ring[:1]]]
    loop = list(rings[0])
    waiting = sorted(rings[1:], key=lambda ring: -flat[ring, 0].max())
    for hole in waiting:  # join each hole to the outline by a cut that is walked twice
        spots, own = flat[loop], flat[hole]
        first, last = np.concatenate((start, spots)), np.concatenate((end, np.roll(spots, -1, axis=0)))  # earlier cuts too
        gaps = ((own[:, None] - spots[None]) ** 2).sum(axis=2)
        bridge = None
        for best in np.argsort(gaps, axis=None, kind="stable"):
            mine, theirs = divmod(int(best), len(loop))
            p, q = own[mine], spots[theirs]
            before, after = spots[theirs - 1], spots[(theirs + 1) % len(loop)]
            one, two = side(before, q, p), side(q, after, p)
            if not (one > tiny and two > tiny if side(before, q, after) > 0.0 else one > tiny or two > tiny):
                continue
            free = np.all([(spot != corner).any(axis=1) for spot in (first, last) for corner in (p, q)], axis=0)
            a, b = first[free], last[free]
            cut = ((np.sign(side(a, b, p[None])) * np.sign(side(a, b, q[None])) <= 0.0)
                   & (side(p[None], q[None], a) * side(p[None], q[None], b) <= 0.0))
            low, high = np.minimum(p, q), np.maximum(p, q)
            cut &= ((np.minimum(a, b) <= high) & (np.maximum(a, b) >= low)).all(axis=1)
            if not cut.any():
                bridge = mine, theirs
                break
        if bridge is None:
            return None
        mine, theirs = bridge
        loop = loop[:theirs + 1] + hole[mine:] + hole[:mine + 1] + loop[theirs:]
    wanted, total, found, cursor, misses = len(loop) - 2, sum(_area(flat[ring]) for ring in rings), [], 0, 0
    left = np.array(loop)
    while len(left) > 3 and misses <= len(left):
        count = len(left)
        cursor %= count
        a, b, c = (flat[left[(cursor + way) % count]] for way in (-1, 0, 1))
        misses += 1
        if side(a, b, c) > tiny:
            spots = flat[left]
            inside = ((side(a[None], b[None], spots) >= -tiny) & (side(b[None], c[None], spots) >= -tiny)
                      & (side(c[None], a[None], spots) >= -tiny))
            if inside.any():
                near = spots[inside]
                inside = ((near != a).any(axis=1) & (near != b).any(axis=1) & (near != c).any(axis=1))
            if not inside.any() and (spots == b).all(axis=1).sum() > 1:  # a cut also ends here: do not go through it
                ends = np.roll(spots, -1, axis=0)
                inside = ((side(a[None], c[None], spots) * side(a[None], c[None], ends) < 0.0)
                          & (side(spots, ends, a[None]) * side(spots, ends, c[None]) < 0.0))
            if not inside.any():
                found.append(tuple(int(left[(cursor + way) % count]) for way in (-1, 0, 1)))
                left = np.delete(left, cursor)
                misses = 0
                continue  # the next corner has moved up to this place
        cursor += 1
    if len(left) != 3:
        return None
    found.append(tuple(map(int, left)))
    areas = [side(*(flat[number] for number in corners)) / 2.0 for corners in found]
    if len(found) != wanted or min(areas) <= 0.0 or abs(sum(areas) - total) > 1e-6 * size * size:
        return None
    return found


def ends_stay_open(obj) -> bool:
    """Whether Cap Start and Cap End cannot work because the outlines cross."""
    maker = surface_maker(obj)
    if is_flat(obj) or maker is None or maker["type"] in ("wall", "railing", "roof"):
        return False
    if maker["type"] == "sweep":
        from .sweeps import section_crosses
        return section_crosses(obj)
    if maker["type"] == "loft":
        from .lofts import section_crosses
        return section_crosses(obj)
    settings = maker["parameters"]
    if not (settings["cap_start"] or settings["cap_end"]) or settings.get("degrees", 0.0) == 360.0:
        return False
    lines = _outlines(obj.mesh.vertices, obj.spline)
    up = np.array(settings["direction"], dtype=float) if maker["type"] == "extrude" else _facing(lines)
    up /= np.linalg.norm(up)
    lines, groups = _regions(lines, up)
    return groups is None or _caps(lines, groups, up) is None


def crosses_axis(obj) -> bool:
    """Whether a line lies on both sides of its Lathe axis, so the model runs through itself."""
    maker = surface_maker(obj, "lathe")
    if maker is None or not maker["enabled"]:
        return False
    settings = maker["parameters"]
    across = sideways(obj, settings["direction"])
    points = np.concatenate([line.points for line in curves(obj.mesh.vertices, obj.spline)])
    spread = (points - np.array(settings["axis"])) @ across
    slack = 1e-6 * float(np.ptp(spread))
    return bool(spread.min() < -slack and spread.max() > slack)


def lathe_places(obj) -> dict:
    """What the handles of Lathe need: the axis, and the widest corner where the turn ends."""
    settings = surface_maker(obj, "lathe")["parameters"]
    way = np.array(settings["direction"], dtype=float)
    way /= np.linalg.norm(way)
    axis, points = np.array(settings["axis"], dtype=float), np.concatenate(
        [line.points for line in curves(obj.mesh.vertices, obj.spline)])
    along = (points - axis) @ way
    outward = points - axis - np.outer(along, way)
    widest = int(np.argmax(np.linalg.norm(outward, axis=1)))
    turn, out = math.radians(settings["degrees"]), outward[widest]
    side = np.cross(way, out)
    ends = [axis + way * (level + reach) for level, reach in (
        (along.min(), -0.15 * max(np.ptp(along), 0.1)), (along.max(), 0.15 * max(np.ptp(along), 0.1)))]
    return {"ends": [tuple(end.tolist()) for end in ends],
            "axis": tuple((axis + way * (along.min() + along.max()) / 2.0).tolist()),
            "across": tuple(sideways(obj, way).tolist()),
            "corner": tuple((axis + way * along[widest] + math.cos(turn) * out + math.sin(turn) * side).tolist()),
            "turn": tuple(((math.cos(turn) * side - math.sin(turn) * out) * math.radians(1.0)).tolist())}


def _facing(lines) -> np.ndarray:
    """The direction a flat drawing faces."""
    best = np.array((0.0, 0.0, 1.0))
    size = 0.0
    for line in lines:
        away = line.points - line.points.mean(axis=0)
        normal = np.cross(away, np.roll(away, -1, axis=0)).sum(axis=0)
        length = float(np.linalg.norm(normal))
        if length > max(size, 1e-9 * float(np.abs(away).max()) ** 2):
            best, size = normal / length, length
    return best


def _lines_or_error(vertices, spline):
    from .scene import SceneError
    lines = _outlines(vertices, spline)
    if not lines:
        raise SceneError("All points of this line are in the same spot")
    return lines


def _texture_lengths(line) -> list[float]:
    """Meters along the line at every corner, and once more at the end of a closed one."""
    steps = np.linalg.norm(np.roll(line.points, -1, axis=0) - line.points, axis=1)
    return np.concatenate(([0.0], np.cumsum(steps if line.closed else steps[:-1]))).tolist()


def _finished(points, sides, caps):
    from .scene import MeshData
    parts = sides + caps
    return MeshData(list(map(tuple, points.tolist())), [face for face, _uv, _group in parts],
                    {UV_MAP: [uv for _face, uv, _group in parts]}, UV_MAP, [], [group for *_rest, group in parts])


def extruded(vertices, spline, settings, whole: bool = False):
    """Pull lines along a direction. Closed ones become solid, open ones a wall.

    ``whole`` joins the triangles of ends with holes. Models on top of a line count on them, so only Convert does.
    """
    up = np.array(settings["direction"], dtype=float)
    up /= np.linalg.norm(up)
    amount, segments = settings["amount"], settings["segments"]
    lines, groups = _regions(_lines_or_error(vertices, spline), up)
    points = np.concatenate([line.points for line in lines])
    count, back = len(points), amount < 0.0
    rings = points[None] + (up * amount)[None, None] * (np.arange(segments + 1) / segments)[:, None, None]
    levels = (amount * np.arange(segments + 1) / segments).tolist()
    sides, start = [], 0
    for line in lines:
        strips = len(line) if line.closed else len(line) - 1
        along, smoothing = _texture_lengths(line), _strip_groups(line.sharp, strips, line.closed)
        for level in range(segments):
            low, high = level * count + start, (level + 1) * count + start
            for strip in range(strips):
                after = (strip + 1) % len(line)
                face = (low + strip, low + after, high + after, high + strip)
                uv = [(along[strip], levels[level]), (along[strip + 1], levels[level]),
                      (along[strip + 1], levels[level + 1]), (along[strip], levels[level + 1])]
                sides.append((face[::-1] if back else face, uv[::-1] if back else uv, smoothing[strip]))
        start += len(line)
    caps = []
    if groups and (settings["cap_start"] or settings["cap_end"]):
        flat = _flattened(points, up)
        spots = (flat - flat.min(axis=0)).tolist()
        filled = _caps(lines, groups, up) or ()
        if whole:
            from .text_geometry import whole_polygons
            filled = whole_polygons(filled, spots)
        for wanted, base, backward in ((settings["cap_start"], 0, not back),
                                       (settings["cap_end"], segments * count, back)):
            for corners in filled if wanted else ():
                corners = corners[::-1] if backward else corners
                caps.append((tuple(base + index for index in corners), [tuple(spots[index]) for index in corners], 0))
    return _finished(rings.reshape(-1, 3), sides, caps)


def lathed(vertices, spline, settings):
    """Spin lines around an axis. Corners on the axis become a single point."""
    from .scene import SceneError
    way, center = np.array(settings["direction"], dtype=float), np.array(settings["axis"], dtype=float)
    way /= np.linalg.norm(way)
    lines = _lines_or_error(vertices, spline)
    up = _facing(lines)
    lines, groups = _regions(lines, up)
    points = np.concatenate([line.points for line in lines]) - center
    height = np.outer(points @ way, way)
    outward = points - height
    reach = np.linalg.norm(outward, axis=1)
    widest = float(reach.max())
    if widest <= 1e-9:
        raise SceneError("The line lies on the axis of Lathe. Move the axis or some points sideways")
    middle = reach <= 1e-6 * max(widest, float(np.ptp(points @ way)))
    whole, segments = settings["degrees"] == 360.0, settings["segments"]
    angles = np.radians(settings["degrees"]) * np.arange(segments if whole else segments + 1) / segments
    count, across = len(points), np.cross(way, outward)
    rings = (center + height)[None] + (np.cos(angles)[:, None, None] * outward[None]
                                       + np.sin(angles)[:, None, None] * across[None])
    rings[:, middle] = (center + height)[middle]
    turns = (math.radians(settings["degrees"]) * widest * np.arange(segments + 1) / segments).tolist()

    def corner(number, step):
        return number if middle[number] else (step % len(angles)) * count + number

    def volume(faces):  # as seen from the axis; positive when the faces look outward
        flat = rings.reshape(-1, 3) - center - height.mean(axis=0)
        cut = np.array([(face[0], face[index], face[index + 1]) for face in faces for index in range(1, len(face) - 1)])
        return float((flat[cut[:, 0]] * np.cross(flat[cut[:, 1]], flat[cut[:, 2]])).sum()) if len(cut) else 0.0

    solid, walls, start = [], [], 0
    for line in lines:
        strips = len(line) if line.closed else len(line) - 1
        along, smoothing, made = _texture_lengths(line), _strip_groups(line.sharp, strips, line.closed), []
        for step in range(segments):
            for strip in range(strips):
                one, two = start + strip, start + (strip + 1) % len(line)
                if middle[one] and middle[two]:
                    continue
                face = [corner(one, step), corner(two, step), corner(two, step + 1), corner(one, step + 1)]
                uv = [(-turns[step], along[strip]), (-turns[step], along[strip + 1]),
                      (-turns[step + 1], along[strip + 1]), (-turns[step + 1], along[strip])]
                if middle[one] or middle[two]:  # a triangle, with its tip in the middle of its texture
                    tip, drop = (0, 3) if middle[one] else (1, 2)
                    uv[tip] = ((uv[tip][0] + uv[drop][0]) / 2.0, uv[tip][1])
                    del face[drop], uv[drop]
                made.append((tuple(face), uv, smoothing[strip]))
        (solid if line.closed else walls).append(made)
        start += len(line)
    solid = [part for made in solid for part in made]
    if solid and not whole and groups and (settings["cap_start"] or settings["cap_end"]):
        flat = _flattened(points, up)
        spots = (flat - flat.min(axis=0)).tolist()
        filled = _caps(lines, groups, up) or ()
        for wanted, step, backward in ((settings["cap_start"], 0, True), (settings["cap_end"], segments, False)):
            for corners in filled if wanted else ():
                corners = corners[::-1] if backward else corners
                solid.append((tuple(corner(index, step) for index in corners), [spots[index] for index in corners], 0))
        solid = [(face, list(map(tuple, uv)), group) for face, uv, group in solid]
    finished = []
    for made in (solid, *walls):
        if not made:
            continue
        if (volume([face for face, _uv, _group in made]) < 0.0) != settings["flip"]:
            made = [(face[::-1], [(-u, v) for u, v in uv[::-1]], group) for face, uv, group in made]
        finished += made
    used = np.zeros(rings.shape[0] * count, dtype=int)
    used[[index for face, _uv, _group in finished for index in face]] = 1
    numbers = (np.cumsum(used) - 1).tolist()  # corners on the axis are there only once
    finished = [(tuple(numbers[index] for index in face), uv, group) for face, uv, group in finished]
    return _finished(rings.reshape(-1, 3)[used == 1], finished, [])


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


def _line(scene, object_id: str, kind: str):
    from .scene import SceneError
    obj = scene._object(object_id)
    if obj.spline is None:
        raise SceneError(f"{obj.name} is not a line. " + (
            "Extrude polygons at the Polygon level instead" if kind == "extrude" else f"{NAMES[kind]} only works on lines"))
    return obj


def extrude_line(scene, object_id: str, amount: float, segments=None, cap_start=None, cap_end=None) -> None:
    """Give a line a height, or change the height it has."""
    from .scene import SceneError, _number
    obj, amount = _line(scene, object_id, "extrude"), _number(amount, "Extrude amount")
    if abs(amount) < LEAST:
        raise SceneError("Extrude needs a height other than zero")
    settings = {"segments": segments, "cap_start": cap_start, "cap_end": cap_end}
    scene.set_object_modifiers(object_id, with_maker(
        obj.modifiers, "extrude", amount=amount, **{key: value for key, value in settings.items() if value is not None}))


def lathe_line(scene, object_id: str, align=None, direction=None, **settings) -> None:
    """Spin a line around an axis, or change how. ``align`` puts the axis at a side of the line."""
    from .scene import SceneError
    obj = _line(scene, object_id, "lathe")
    old = surface_maker(obj, "lathe")
    if direction is not None and direction not in ("x", "y", "z"):
        raise SceneError("The Lathe axis can run along X, Y or Z")
    if align not in (None, "min", "center", "max"):
        raise SceneError("Align the Lathe axis to min, center or max")
    values = {**DEFAULTS["lathe"], **(old["parameters"] if old else {})}
    if direction is not None:
        values["direction"] = [float(axis == direction) for axis in "xyz"]
    if settings.get("axis") is None and (old is None or align or direction):
        values["axis"] = _aligned(obj, values["direction"], align)
    values.update({key: value for key, value in settings.items() if value is not None})
    values["axis"] = list(values["axis"])
    scene.set_object_modifiers(object_id, with_maker(obj.modifiers, "lathe", **values))


def sideways(obj, direction) -> np.ndarray:
    """The direction across the axis in which a line is spread out most."""
    way = np.array(direction, dtype=float)
    way /= np.linalg.norm(way)
    points = np.concatenate([line.points for line in curves(obj.mesh.vertices, obj.spline)])
    choices = [axis - (axis @ way) * way for axis in np.eye(3)]
    best = max(choices, key=lambda axis: round(float(np.ptp(points @ axis)), 9))
    return best / np.linalg.norm(best)


def _aligned(obj, direction, align) -> list[float]:
    """A spot for the axis. Without ``align`` it goes to the side where an open line starts and ends."""
    across = sideways(obj, direction)
    lines = curves(obj.mesh.vertices, obj.spline)
    points = np.concatenate([line.points for line in lines])
    spread = points @ across
    low, high = float(spread.min()), float(spread.max())
    if align is None:
        ends = [spot @ across for line, part in zip(lines, parts_of(obj.spline)) if not part[2]
                for spot in (line.points[0], line.points[-1])]
        align = "max" if ends and float(np.mean(ends)) > (low + high) / 2.0 + 1e-9 else "min"
    middle = (points.min(axis=0) + points.max(axis=0)) / 2.0
    place = {"min": low, "center": (low + high) / 2.0, "max": high}[align]
    return (middle + across * (place - middle @ across)).tolist()


def filled(obj):
    """The flat surface inside closed lines, as 3ds Max makes when it converts them."""
    from .scene import SceneError
    if not all(single(obj.spline, part)["closed"] for part in parts_of(obj.spline)):
        raise SceneError(f"{obj.name} is an open line, so there is nothing to fill. Close it, or use Extrude or Sweep on it")
    lines = _lines_or_error(obj.mesh.vertices, obj.spline)
    points = np.concatenate([line.points for line in lines])
    up = _facing(lines)
    if np.ptp(points @ up) > 1e-5 * max(1.0, float(np.ptp(points, axis=0).max())):
        raise SceneError(f"{obj.name} is not flat, so it cannot be filled. Use Extrude or Sweep on it")
    lines, groups = _regions(lines, up)
    caps = _caps(lines, groups, up) if groups else None
    if caps is None:
        raise SceneError(f"The lines of {obj.name} cross each other, so they cannot be filled")
    from .text_geometry import whole_polygons
    points = np.concatenate([line.points for line in lines])
    flat = _flattened(points, up)
    spots = (flat - flat.min(axis=0)).tolist()
    return _finished(points, [], [(face, [tuple(spots[index]) for index in face], 0)
                                  for face in whole_polygons(caps, spots)])


def to_editable_poly(scene, object_id: str, trial=None) -> None:
    """Keep the surface an object shows and drop the line and modifiers it came from.

    ``trial`` is the same object with only some of its modifiers, when the others are to stay.
    """
    from .scene import SceneError
    obj = scene._object(object_id)
    if obj.group:
        raise SceneError("Open the group and select an object in it first")
    if obj.light is not None:
        raise SceneError(f"{obj.name} is a light and has no surface")
    flat = filled(obj) if is_flat(trial or obj) else None
    if obj.modifiers and (obj.skin_binding is not None or obj.unresolved_skin is not None
                          or obj.collada_skin_controller is not None or obj.cloth_settings is not None):
        raise SceneError(f"{obj.name} is attached to a skeleton or is cloth, which its modifiers would break")
    kinds = [item["type"] for item in obj.modifiers if item["enabled"]]
    if flat is None and trial is None and obj.spline is not None and kinds == ["extrude"]:
        flat = extruded(obj.mesh.vertices, obj.spline, surface_maker(obj, "extrude")["parameters"], whole=True)
    obj.mesh = flat or (trial or obj).shown_mesh()
    obj.modifiers, obj.spline, obj.shape, obj.below = [], None, None, None
    if scene.component_object_id == object_id:
        scene.set_object_selection(list(scene.selected_object_ids), scene.active_object_id)


def shifted(modifiers, shift) -> list[dict]:
    """The modifiers after the pivot moved, so the model keeps its place and form."""
    result = []
    for item in modifiers:
        if item["type"] == "lathe":  # only turned, moved or evenly scaled, see only_extruded
            old, matrix = item["parameters"], np.asarray(shift, dtype=float)
            way = matrix[:3, :3] @ np.array(old["direction"], dtype=float)
            way = np.where(np.abs(way) < 1e-15 * np.linalg.norm(way), 0.0, way / np.linalg.norm(way))
            spot = matrix[:3, :3] @ np.array(old["axis"], dtype=float) + matrix[:3, 3]
            item = {**item, "parameters": {**old, "direction": way.tolist(), "axis": spot.tolist()}}
        elif item["type"] == "sweep":
            from .sweeps import moved
            item = {**item, "parameters": moved(item["parameters"], shift)}
        elif item["type"] == "loft":
            from .lofts import moved
            item = {**item, "parameters": moved(item["parameters"], shift)}
        elif item["type"] == "wall":
            item = {**item, "parameters": moved_wall(item["parameters"], shift)}
        elif item["type"] == "railing":
            item = {**item, "parameters": moved_railing(item["parameters"], shift)}
        elif item["type"] == "roof":
            item = {**item, "parameters": moved_roof(item["parameters"], shift)}
        elif item["type"] in DEFORMS:
            item = {**item, "parameters": moved_deform(item["parameters"], shift)}
        elif item["type"] == "edit_poly":
            from .edit_levels import moved
            item = {**item, "parameters": moved(item["parameters"], shift)}
        elif item["type"] == "ffd":
            item = {**item, "parameters": moved_ffd(item["parameters"], shift)}
        elif item["type"] == "symmetry":
            item = {**item, "parameters": moved_symmetry(item["parameters"], shift)}
        elif item["type"] == "slice":
            item = {**item, "parameters": moved_slice(item["parameters"], shift)}
        elif item["type"] == "extrude":
            old = item["parameters"]
            way = np.asarray(shift, dtype=float)[:3, :3] @ np.array(old["direction"], dtype=float)
            size = float(np.linalg.norm(way))
            way = np.where(np.abs(way / size) < 1e-15, 0.0, way / size)
            amount = old["amount"] if abs(size - 1.0) < 1e-12 else old["amount"] * size
            item = {**item, "parameters": {**old, "direction": way.tolist(), "amount": amount}}
        result.append(item)
    return result


def only_extruded(obj) -> bool:
    """Whether every modifier can follow a pivot that loses an uneven scale."""
    from .edit_levels import stack
    return all(item["type"] in ("extrude", "edit_poly") for item in stack(obj))
