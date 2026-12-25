# SPDX-License-Identifier: GPL-2.0-or-later
"""Roofs over closed lines: gable, hip, shed and flat, and roofs that follow the wall they were put on.

Roof is a modifier on a line, like Wall. The line is the outside of the walls at their top; the slopes
go up from there, and down from there to the end of the overhang. A roof on a wall is a child of it, and
its ``outline`` setting holds the corners it got from that wall. ``refresh`` in walls.py gives it new ones
when the wall changes. Once the corners are edited by hand it no longer follows.
"""

from __future__ import annotations

from dataclasses import replace
import math

import numpy as np

from .pieces import Piece, joined
from .roof_lines import MOST, _meeting, area, crosses, gabled, normals, shifted, skeleton, tidy

TOP, EDGE, END = "top", "edge", "end"
KINDS = ("gable", "hip", "shed", "flat")
DEFAULTS = {"kind": "gable", "pitch": 30.0, "overhang": 0.4, "thickness": 0.15, "turn": 0, "ends": True, "wall": 0.2,
            "materials": [None, None, None], "outline": None, "direction": [0.0, 0.0, 1.0]}
_SIZES = {"overhang": ("overhang", 0.0, 1000.0), "thickness": ("roof thickness", 0.001, 1000.0),
          "wall": ("thickness of the ends", 0.001, 1000.0)}


def settings_problem(values) -> str | None:
    def number(value):
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)

    if values["kind"] not in KINDS:
        return "Choose a gable, hip, shed or flat roof"
    if not number(values["pitch"]) or not 1.0 <= values["pitch"] <= 80.0:
        return "The slope of a roof must be from 1 to 80 degrees"
    for key, (label, low, high) in _SIZES.items():
        if not number(values[key]) or not low <= values[key] <= high:
            return f"The {label} must be from {low:g} to {high:g} meters"
    if type(values["turn"]) is not int or not 0 <= values["turn"] < 1000 or type(values["ends"]) is not bool:
        return "The direction of this roof cannot be used"
    names, way, outline = values["materials"], values["direction"], values["outline"]
    if not isinstance(names, (list, tuple)) or len(names) != 3 or any(
            name is not None and (not isinstance(name, str) or not name) for name in names):
        return "A roof needs one material or none for its top, edges and ends"
    if not isinstance(way, (list, tuple)) or len(way) != 3 or not all(map(number, way)) or math.hypot(*way) < 1e-9:
        return "A roof needs a direction"
    if outline is not None and (not isinstance(outline, (list, tuple)) or len(outline) > 10_000 or any(
            not isinstance(spot, (list, tuple)) or len(spot) != 3 or not all(map(number, spot)) for spot in outline)):
        return "The outline of this roof cannot be used"
    return None


def moved(settings, shift) -> dict:
    """The settings after the pivot moved, for a pivot that is only turned, moved or evenly scaled."""
    way = np.asarray(shift, dtype=float)[:3, :3] @ np.array(settings["direction"], dtype=float)
    size = float(np.linalg.norm(way)) / math.hypot(*settings["direction"])
    way /= np.linalg.norm(way)
    result = {**settings, "outline": None, "direction": np.where(np.abs(way) < 1e-15, 0.0, way).tolist()}
    if abs(size - 1.0) > 1e-12:
        result.update({key: settings[key] * size for key in _SIZES})
    return result


class Shape:
    """The slopes of a roof seen from above. Heights are measured from the top of the walls."""

    def __init__(self, points, s):
        self.wall = points = tidy(points)
        if len(points) > MOST:
            raise ValueError(f"This outline has {len(points):,} corners, and a roof can use {MOST}. Lower the Steps of the line")
        if abs(area(points)) < 1e-9 or crosses(points):
            raise ValueError("The outline of a roof must not cross or touch itself")
        self.eaves = eaves = shifted(points, s["overhang"]) if s["overhang"] else points
        if crosses(eaves) or ((np.roll(eaves, -1, axis=0) - eaves) * (np.roll(points, -1, axis=0) - points)).sum(axis=1).min() <= 0.0:
            raise ValueError("The overhang is too wide for this outline. Make it smaller")
        kind, count = s["kind"], len(points)
        self.slope = 0.0 if kind == "flat" else math.tan(math.radians(s["pitch"]))
        self.way, self.walls = normals(points), set()
        if kind in ("gable", "hip"):
            self.spots, self.faces, *more = gabled(eaves, s["turn"]) if kind == "gable" else skeleton(eaves)
            self.walls = more[0] if more else set()
            self.levels = [(level - s["overhang"]) * self.slope for _x, _y, level in self.spots]
            self.sides = list(range(count))
        else:  # one slope, up from one side
            self.sides = [s["turn"] % count]
            self.start = float((points @ self.way[self.sides[0]]).min())
            self.spots, self.faces = [(x, y, 0.0) for x, y in eaves.tolist()], [list(range(count))]
            self.levels = [self.level(spot) for spot in eaves]

    def level(self, spot) -> float:
        """The height of a shed roof."""
        return (float(np.asarray(spot)[:2] @ self.way[self.sides[0]]) - self.start) * self.slope


def _polygons(ring, spots):
    """The polygon itself, or triangles when it is not convex."""
    flat = np.array([spots[index][:2] for index in ring])
    ways = np.roll(flat, -1, axis=0) - flat
    ways /= np.hypot(*ways.T)[:, None]
    before = np.roll(ways, 1, axis=0)
    if len(ring) < 4 or (before[:, 0] * ways[:, 1] - before[:, 1] * ways[:, 0] > 1e-7).all():
        return [ring]
    import manifold3d
    return [[ring[index] for index in three] for three in manifold3d.triangulate([flat], -1.0).tolist()]


def _slab(shape: Shape, thick: float) -> Piece:
    piece, slant = Piece(), math.sqrt(1.0 + shape.slope ** 2)
    rise = thick * slant
    low = [(*spot[:2], level) for spot, level in zip(shape.spots, shape.levels)]
    high = [(x, y, z + rise) for x, y, z in low]
    border = {}
    for side, ring in zip(shape.sides, shape.faces):
        for one, two in zip(ring, ring[1:] + ring[:1]):
            if border.pop((two, one), None) is None:
                border[one, two] = True
        if side in shape.walls:
            continue
        start, way = shape.eaves[side], shape.way[side]
        for part in _polygons(ring, shape.spots):
            # textures run along the side and up the slope
            flat = [((spot := np.array(shape.spots[index][:2]) - start) @ (way[1], -way[0]), spot @ way * slant) for index in part]
            piece.add([high[index] for index in part], TOP, uv=flat)
            piece.add([low[index] for index in reversed(part)], EDGE, uv=[(-u, v) for u, v in reversed(flat)])
    # An upright end has no surface of its own: the slopes beside it end there.
    for side in shape.walls:
        ring = shape.faces[side]
        for one, two in zip(ring, ring[1:] + ring[:1]):
            border.pop((one, two), None)
        for one, two in zip(ring[1:], ring[2:] + ring[:1]):
            border[one, two] = False
    edges = [pair if keep else pair[::-1] for pair, keep in border.items()]
    for one, two in edges:
        piece.add([low[one], low[two], high[two], high[one]], EDGE)
    return piece


def _gable_end(shape: Shape, side: int, thick: float) -> Piece | None:
    """The triangle of wall under the end of a ridge."""
    count, points, way = len(shape.wall), shape.wall, shape.way
    before, after = (side - 1) % count, (side + 1) % count

    def triangle(inward):
        moved_side = points.copy()
        moved_side[side] = points[side] + inward * way[side]
        peak = _meeting(moved_side, way, (before, after, (side,)))
        ends = []
        for other, corner in ((before, points[side]), (after, points[after])):
            along = np.array((way[other][1], -way[other][0]))
            ends.append(corner + along * inward / (along @ way[side]))
        if peak is None or peak[2] <= 1e-6 or (ends[1] - ends[0]) @ (way[side][1], -way[side][0]) <= 1e-6:
            return None
        return [(*ends[0], 0.0), (*ends[1], 0.0), (peak[0], peak[1], peak[2] * shape.slope)]

    outside, inside = triangle(0.0), None
    for _try in range(12):
        inside = triangle(thick)
        if inside is not None:
            break
        thick /= 2.0
    if outside is None or inside is None:
        return None
    piece = Piece()
    piece.add(outside, END)
    piece.add(inside[::-1], END)
    for one in range(3):
        two = (one + 1) % 3
        piece.add([outside[two], outside[one], inside[one], inside[two]], END)
    return piece


def _shed_ends(shape: Shape, thick: float) -> Piece | None:
    """The walls that go on up to a slanted roof."""
    points = shape.wall
    for _try in range(12):
        inner = shifted(points, -thick)
        if not crosses(inner) and ((np.roll(inner, -1, axis=0) - inner) * (np.roll(points, -1, axis=0) - points)).sum(axis=1).min() > 0.0:
            break
        thick /= 2.0
    else:
        return None
    piece = Piece()

    def add(ring):
        ring = [spot for spot, last in zip(ring, ring[-1:] + ring[:-1]) if math.dist(spot, last) > 1e-7]
        if len(ring) > 2:
            piece.add(ring, END)

    def low(spot):
        return float(spot[0]), float(spot[1]), 0.0

    def high(spot):
        level = shape.level(spot)
        return float(spot[0]), float(spot[1]), level if level > 1e-7 else 0.0

    for index in range(len(points)):
        a, b, c, d = points[index], points[(index + 1) % len(points)], inner[(index + 1) % len(points)], inner[index]
        add([low(a), low(b), high(b), high(a)])
        add([low(c), low(d), high(d), high(c)])
        add([high(a), high(b), high(c), high(d)])
        add([low(b), low(a), low(d), low(c)])
    return piece if piece.faces else None


def roof_pieces(points, s) -> tuple[Shape, list[Piece]]:
    shape = Shape(points, s)
    made = [_slab(shape, s["thickness"])]
    if s["ends"]:
        made += [_gable_end(shape, side, s["wall"]) for side in sorted(shape.walls)]
        if s["kind"] == "shed":
            made.append(_shed_ends(shape, s["wall"]))
    return shape, [piece for piece in made if piece is not None]


def _seen(vertices, spline, settings):
    """(outline seen from above, the directions of that picture as columns, up, height of the walls)."""
    from .line_models import _flattened, _outlines
    up = np.array(settings["direction"], dtype=float)
    up /= np.linalg.norm(up)
    side = _flattened(np.eye(3), up)
    lines = [line for line in _outlines(vertices, spline) if line.closed and len(line) > 2]
    if not lines:
        raise ValueError("A roof needs a closed line. Use Close Line first")
    line = max(lines, key=lambda item: abs(area(item.points @ side)))
    return line.points @ side, side, up, float((line.points @ up).max())


def roofed(vertices, spline, settings):
    """The roof over a line, in the space of the line."""
    from .line_models import UV_MAP
    from .scene import MeshData
    outline, side, up, level = _seen(vertices, spline, settings)
    points, faces, uvs, parts, groups = joined(roof_pieces(outline, settings)[1])
    points = np.array(points) @ np.stack((*side.T, up)) + up * level
    names = dict(zip((TOP, EDGE, END), settings["materials"]))
    return MeshData(list(map(tuple, points.tolist())), faces, {UV_MAP: uvs}, UV_MAP,
                    [names[part] for part in parts] if any(settings["materials"]) else [], groups)


def handle_spots(obj, settings):
    """((highest spot, how far it is from the walls), (end of the overhang, direction outward)) in the object's space."""
    outline, side, up, level = _seen(obj.mesh.vertices, obj.spline, settings)
    shape = Shape(outline, settings)
    lift = settings["thickness"] * math.sqrt(1.0 + shape.slope ** 2)

    def world(spot, height):
        return tuple((side @ np.asarray(spot)[:2] + up * (level + height)).tolist())

    top = max(range(len(shape.spots)), key=lambda index: round(shape.levels[index], 6))
    lengths = np.hypot(*(np.roll(shape.eaves, -1, axis=0) - shape.eaves).T)
    eave = max((index for index in range(len(lengths)) if index not in shape.walls), key=lambda index: round(lengths[index], 6))
    middle = (shape.eaves[eave] + shape.eaves[(eave + 1) % len(lengths)]) / 2.0
    height = shape.level(middle) if settings["kind"] in ("shed", "flat") else -settings["overhang"] * shape.slope
    return ((world(shape.spots[top], shape.levels[top] + lift), shape.levels[top] / shape.slope if shape.slope else 0.0),
            (world(middle, height + lift), tuple((side @ -shape.way[eave]).tolist())), tuple(up.tolist()))


# -- roofs on walls --------------------------------------------------------------


def wall_outline(wall) -> list[tuple[float, float, float]]:
    """The outside of a closed wall at its top, in the wall's own space."""
    from .walls import plan_of
    plan = plan_of(wall)
    runs = [run for run in plan.runs if run.usable and run.closed] if plan is not None else []
    if not runs:
        raise ValueError("A roof needs a wall that goes all the way around. Close the room first")
    run = max(runs, key=lambda item: abs(area(item.points)))
    side = 1 if area(run.points) > 0.0 else 0  # outside
    return [tuple((plan.world(run.corner(index, side), plan.height) + 0.0).tolist()) for index in range(len(run.points))]


def _line_through(spots):
    from .splines import STEPS, record
    return [spot for spot in map(tuple, spots) for _part in range(3)], record(["corner"] * len(spots), True, STEPS)


def follows(obj) -> bool:
    """Whether this is a roof that takes its outline from a wall."""
    return bool(obj.spline is not None and obj.modifiers and obj.modifiers[0]["type"] == "roof"
                and obj.modifiers[0]["parameters"]["outline"] is not None)


def refitted(scene):
    """(roof, a copy with the present outline of its wall) for every roof whose wall or own line changed."""
    from .line_models import problem
    from .scene import MeshData
    from .walls import wall_of
    for item, obj in scene.objects.items():
        if not follows(obj) or item in scene.protected_components:
            continue
        settings = obj.modifiers[0]["parameters"]
        known, wall = list(map(tuple, settings["outline"])), wall_of(scene, obj)
        own = obj.mesh.vertices[::3]
        if wall is None or len(own) != len(known) or any(math.dist(a, b) > 1e-7 for a, b in zip(own, known)):
            spots = None  # it was taken off the wall or edited by hand
        else:
            try:
                spots = wall_outline(scene.objects[wall])
            except ValueError:
                continue
            if len(spots) == len(known) and all(math.dist(a, b) <= 1e-7 for a, b in zip(spots, known)):
                continue
        made = [{**obj.modifiers[0], "parameters": {**settings, "outline": spots and list(map(list, spots))}}, *obj.modifiers[1:]]
        new = replace(obj, modifiers=made)
        if spots:
            vertices, new.spline = _line_through(spots)
            new.mesh = MeshData(vertices, [])
        if spots is None or problem(new) is None:
            yield item, new


def roof_line(scene, object_id: str, follow: bool | None = None, **settings) -> None:
    """Put a roof over a closed line, or change its settings."""
    from .line_models import _facing, _line, _lines_or_error, surface_maker, with_maker
    from .scene import MeshData, SceneError
    from .viewport_render import _world_matrices
    from .walls import wall_of
    obj = _line(scene, object_id, "roof")
    old = surface_maker(obj, "roof")
    if any(name is not None and name not in scene.materials for name in settings.get("materials", ())):
        raise SceneError("That material does not exist")
    if old is None:
        up = np.linalg.solve(np.array(_world_matrices(scene)[object_id])[:3, :3], (0.0, 0.0, 1.0))
        up /= np.linalg.norm(up)
        facing = _facing(_lines_or_error(obj.mesh.vertices, obj.spline))
        if abs(facing @ up) < 0.1:  # drawn in a side view: the roof lies on the line
            up = facing
        settings["direction"] = np.where(np.abs(up) < 1e-12, 0.0, up).tolist()
    if follow is False:
        settings["outline"] = None
    elif follow:
        wall = wall_of(scene, obj)
        if wall is None:
            raise SceneError(f"{obj.name} is not on a wall. Link it to one first")
        spots = wall_outline(scene.objects[wall])
        settings["outline"] = list(map(list, spots))
        vertices, obj.spline = _line_through(spots)
        obj.mesh, obj.shape = MeshData(vertices, []), None
    scene.set_object_modifiers(object_id, with_maker(obj.modifiers, "roof", **settings))


def create_roof(scene, wall_id: str, name: str, **settings) -> str:
    """Put a roof on a closed wall."""
    from .scene import MeshData, SceneError
    from .walls import fittings_in, plan_of
    wall = scene._object(wall_id)
    plan = plan_of(wall)
    if plan is None:
        raise SceneError("Click a wall to put a roof on it")
    if any(follows(scene.objects[item]) for item in fittings_in(scene, wall_id)):
        raise SceneError(f"{wall.name} already has a roof. Select the roof to change it")
    spots = wall_outline(wall)
    vertices, spline = _line_through(spots)
    obj = scene._add_object(name, MeshData(vertices, []))
    obj.spline, obj.parent_id = spline, wall_id
    from .line_models import with_maker
    scene.set_object_modifiers(obj.id, with_maker([], "roof", **{
        "wall": plan.thickness, **settings, "outline": list(map(list, spots)), "direction": plan.up.tolist()}))
    return obj.id
