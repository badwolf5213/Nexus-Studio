# SPDX-License-Identifier: GPL-2.0-or-later
"""Walls made from lines, and the openings that doors and windows cut into them.

Wall is a modifier on a line, like Extrude. A door or window is an object of its own that is linked
to the wall. ``refresh`` runs after every operation: it looks where the doors and windows of each
wall are and stores the holes with the wall as rows of (part of the line, start and end in meters
along it, bottom, top). ``walled`` builds the surface from those numbers alone.
"""

from __future__ import annotations

from bisect import bisect_right
import copy
from dataclasses import replace
import math

import numpy as np

SIDES = ("left", "right", "edges")  # the order of ``materials``
JUSTIFY = ("left", "center", "right")
DEFAULTS = {"height": 3.0, "thickness": 0.2, "justify": "center", "materials": [None, None, None], "openings": [],
            "direction": [0.0, 0.0, 1.0]}
_SAME = 1e-5  # meters; edges closer together than this become one
_LEAST = 0.01  # smaller holes are left out
_PIER = 0.02  # what stays of the wall beside a sharp corner
_BEND = math.cos(math.radians(20.0))  # a sharper corner than this ends the straight stretch for a door


def settings_problem(values) -> str | None:
    def number(value):
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)

    if not number(values["height"]) or not 0.01 <= values["height"] <= 10_000.0:
        return "The wall height must be from 0.01 to 10,000 meters"
    if not number(values["thickness"]) or not 0.001 <= values["thickness"] <= 1_000.0:
        return "The wall thickness must be from 0.001 to 1,000 meters"
    if values["justify"] not in JUSTIFY:
        return "The line can run along the left side, the center or the right side of the wall"
    names, way = values["materials"], values["direction"]
    if not isinstance(names, (list, tuple)) or len(names) != 3 or any(
            name is not None and (not isinstance(name, str) or not name) for name in names):
        return "A wall needs one material or none for its left side, right side and edges"
    if not isinstance(way, (list, tuple)) or len(way) != 3 or not all(map(number, way)) or math.hypot(*way) < 1e-9:
        return "A wall needs a direction"
    rows = values["openings"]
    if not isinstance(rows, (list, tuple)) or len(rows) > 1000 or any(
            not isinstance(row, (list, tuple)) or len(row) != 5 or type(row[0]) is not int or row[0] < 0
            or not all(map(number, row[1:])) for row in rows):
        return "The openings of this wall cannot be used"
    return None


def moved(settings, shift) -> dict:
    """The settings after the pivot moved, for a pivot that is only turned, moved or evenly scaled."""
    way = np.asarray(shift, dtype=float)[:3, :3] @ np.array(settings["direction"], dtype=float)
    size = float(np.linalg.norm(way)) / math.hypot(*settings["direction"])
    way /= np.linalg.norm(way)
    result = {**settings, "direction": np.where(np.abs(way) < 1e-15, 0.0, way).tolist()}
    if abs(size - 1.0) > 1e-12:
        result.update(height=settings["height"] * size, thickness=settings["thickness"] * size,
                      openings=[[row[0], *(value * size for value in row[1:])] for row in settings["openings"]])
    return result


class Run:
    """One stretch of wall seen from above, measured in meters along its line."""

    def __init__(self, points, sharp, closed: bool, offsets):
        keep = [0]
        sharp = list(map(bool, sharp))
        for index in range(1, len(points)):
            if math.dist(points[index], points[keep[-1]]) > _SAME:
                keep.append(index)
            else:
                sharp[keep[-1]] |= sharp[index]
        if closed and len(keep) > 1 and math.dist(points[keep[-1]], points[0]) <= _SAME:
            keep.pop()
        self.points, self.sharp = points[keep], np.array([sharp[index] for index in keep])
        self.closed, self.offsets = closed and len(keep) > 2, offsets  # left, right
        after = np.roll(self.points, -1, axis=0) if self.closed else self.points[1:]
        steps = after - self.points[:len(after)]
        lengths = np.hypot(*steps.T)
        self.usable = len(steps) > 0
        if not self.usable:
            return
        self.ways = steps / lengths[:, None]
        self.normals = np.stack((-self.ways[:, 1], self.ways[:, 0]), axis=1)  # toward the left
        self.starts = np.concatenate(([0.0], np.cumsum(lengths)))
        self.length = float(self.starts[-1])
        count = len(self.points)
        self.joints, self.turns = np.zeros((count, 2)), np.ones(count)
        for index in range(count):
            before = self.normals[index - 1] if index or self.closed else self.normals[0]
            following = self.normals[index] if index < len(self.normals) else self.normals[-1]
            both = before + following
            size = float(np.hypot(*both))
            self.turns[index] = before @ following
            # the point where both sides meet; a very sharp corner is not allowed to shoot out
            self.joints[index] = both / size * min(2.0 / size, 4.0) if size > 1e-6 else following
        # how far a corner reaches into the stretches beside it
        reach = np.sqrt(np.maximum((self.joints ** 2).sum(axis=1) - 1.0, 0.0))
        self.reach = reach * max(map(abs, offsets))

    def segment(self, along: float) -> int:
        return min(max(bisect_right(self.starts.tolist(), along) - 1, 0), len(self.ways) - 1)

    def corner(self, number: int, side: int):
        return self.points[number] + self.joints[number] * self.offsets[side]

    def spot(self, along: float, offset: float):
        number = self.segment(along)
        return (self.points[number] + self.ways[number] * (along - self.starts[number]) + self.normals[number] * offset)

    def stretch(self, number: int) -> tuple[float, float]:
        """How far an opening in this segment can reach. Below zero or past the length goes on around a closed line."""
        count = len(self.ways)
        found = []
        for step in (-1, 1):
            segment, edge = number, float(self.starts[number + (step > 0)])
            for _turn in range(count):
                corner = segment + (step > 0)
                if not self.closed and corner in (0, count):
                    break
                corner %= count
                if self.turns[corner] < _BEND:
                    edge -= step * (float(self.reach[corner]) + _PIER)
                    break
                segment = (segment + step) % count
                edge += step * float(self.starts[segment + 1] - self.starts[segment])
            found.append(edge)
        return found[0], found[1]

    def fitted(self, along: float, width: float) -> float:
        """The middle of an opening of this width, moved so that it does not run around a sharp corner."""
        low, high = self.stretch(self.segment(along))
        if high - low <= width:
            return (low + high) / 2.0
        return min(max(along, low + width / 2.0), high - width / 2.0)


class Plan:
    """A wall object seen from above: its stretches, and how to get from there to the object's own space."""

    def __init__(self, vertices, spline, settings):
        from .line_models import _flattened, _outlines
        up = np.array(settings["direction"], dtype=float)
        self.up = up / np.linalg.norm(up)
        lines = _outlines(vertices, spline)
        points = np.concatenate([line.points for line in lines]) if lines else np.zeros((1, 3))
        self.base = float((points @ self.up).min())
        self.height, thick = settings["height"], settings["thickness"]
        left = {"left": 0.0, "center": thick / 2.0, "right": thick}[settings["justify"]]
        self.offsets, self.thickness = (left, left - thick), thick
        self.side = _flattened(np.eye(3), self.up)  # the columns are the directions of the plan
        self.runs = [Run(line.points @ self.side, line.sharp, line.closed, self.offsets) for line in lines]

    def world(self, flat, level: float):
        """From the plan to the object's own space."""
        return self.side @ np.asarray(flat, dtype=float) + self.up * (self.base + level)

    def nearest(self, flat):
        """(run number, meters along it, distance to the left) of the closest spot on the line."""
        best = None
        for number, run in enumerate(self.runs):
            if not run.usable:
                continue
            away = flat - run.points[:len(run.ways)]
            along = np.clip((away * run.ways).sum(axis=1), 0.0, np.diff(run.starts))
            gaps = np.hypot(*(away - run.ways * along[:, None]).T)
            index = int(np.argmin(gaps))
            if best is None or gaps[index] < best[0]:
                best = (float(gaps[index]), number, index, float(run.starts[index] + along[index]),
                        float(away[index] @ run.normals[index]))
        return best and best[1:]


def plan_of(obj) -> Plan | None:
    from .line_models import surface_maker
    if obj.spline is None:
        return None
    maker = surface_maker(obj, "wall")
    return Plan(obj.mesh.vertices, obj.spline, maker["parameters"]) if maker is not None else None


def _solid(rows, low: float, high: float, height: float) -> list[tuple[float, float]]:
    """What is left of the wall from bottom to top between two spots along it."""
    left, level = [], 0.0
    middle = (low + high) / 2.0
    for start, end, bottom, top in sorted(rows, key=lambda row: row[2]):
        if not start < middle < end:
            continue
        if bottom > level:
            left.append((level, bottom))
        level = max(level, top)
    if level < height:
        left.append((level, height))
    return left


def _edges_along(run: Run, rows, height: float):
    """(borders as (meters along, corner number or None), the holes with tidy edges)."""
    count = len(run.points)
    borders = [(float(run.starts[index]), index) for index in range(count)]
    if run.closed:
        borders.append((run.length, 0))

    def tidy(along):
        for spot, corner in borders:  # an edge inside the joint of a gentle bend moves to that bend
            gentle = corner is not None and run.turns[corner] >= _BEND
            if abs(along - spot) <= max(_SAME, float(run.reach[corner]) if gentle else 0.0):
                return spot
        borders.append((along, None))
        return along

    found = []
    for low, high, bottom, top in rows:
        low, high = tidy(min(max(low, 0.0), run.length)), tidy(min(max(high, 0.0), run.length))
        bottom = 0.0 if bottom <= _SAME else round(bottom, 6)
        top = height if top >= height - _SAME else round(top, 6)
        if high > low and top > bottom:
            found.append((low, high, bottom, top))
    return sorted(borders, key=lambda item: item[0]), found


def walled(vertices, spline, settings):
    """The closed surface of a wall with its openings, in the space of the line."""
    from .line_models import UV_MAP, _strip_groups
    from .scene import MeshData, SceneError
    plan, height = Plan(vertices, spline, settings), settings["height"]
    if not any(run.usable for run in plan.runs):
        raise SceneError("This line is too short for a wall")
    points, faces, uvs, groups, sides = [], [], [], [], []
    for number, run in enumerate(plan.runs):
        if not run.usable:
            continue
        borders, rows = _edges_along(run, [row[1:] for row in settings["openings"] if row[0] == number], height)
        spots = [along for along, _corner in borders]
        columns = [_solid(rows, low, high, height) for low, high in zip(spots, spots[1:])]
        count, known = len(columns), {}
        smooth = _strip_groups(run.sharp, len(run.ways), run.closed)

        def beside(border):  # what is solid before and after a border
            if run.closed:
                return columns[(border - 1) % count], columns[border % count]
            return columns[border - 1] if border else [], columns[border] if border < count else []

        levels = [sorted({end for part in beside(border) for piece in part for end in piece})
                  for border in range(count + 1)]

        def corner(border, side, level):
            key = (border % count if run.closed else border, side, level)
            if key not in known:
                along, turn = borders[border]
                flat = run.corner(turn, side) if turn is not None else run.spot(along, run.offsets[side])
                known[key] = len(points)
                points.append(tuple(plan.world(flat, level).tolist()))
            return known[key]

        def add(corners, kind, group=0):
            """``corners`` are (border, side, level) and run counterclockwise seen from outside."""
            faces.append(tuple(corner(*item) for item in corners))
            uvs.append([(-spots[b] if kind == 0 else spots[b], level) if kind < 2
                        else (run.offsets[side], level) if kind == 2 else (spots[b], run.offsets[side])
                        for b, side, level in corners])
            groups.append(group)
            sides.append(min(kind, 2))

        for column, pieces in enumerate(columns):
            group = smooth[run.segment((spots[column] + spots[column + 1]) / 2.0)]
            for low, high in pieces:
                one, two = ([level for level in levels[border] if low <= level <= high] for border in (column, column + 1))
                a = b = 0
                while a < len(one) - 1 or b < len(two) - 1:  # climb both edges at once
                    if a == len(one) - 1 or b < len(two) - 1 and two[b + 1] < one[a + 1]:
                        ring, b = [(column, one[a]), (column + 1, two[b]), (column + 1, two[b + 1])], b + 1
                    elif b == len(two) - 1 or one[a + 1] < two[b + 1]:
                        ring, a = [(column, one[a]), (column + 1, two[b]), (column, one[a + 1])], a + 1
                    else:
                        ring = [(column, one[a]), (column + 1, two[b]), (column + 1, two[b + 1]), (column, one[a + 1])]
                        a, b = a + 1, b + 1
                    add([(border, 1, level) for border, level in ring], 1, group)
                    add([(border, 0, level) for border, level in reversed(ring)], 0, group)
                add([(column, 1, high), (column + 1, 1, high), (column + 1, 0, high), (column, 0, high)], 3)
                add([(column, 0, low), (column + 1, 0, low), (column + 1, 1, low), (column, 1, low)], 3)
        for border in range(count + (not run.closed)):
            before, after = beside(border)
            for low, high in zip(levels[border], levels[border][1:]):
                was, now = (any(piece[0] <= low and high <= piece[1] for piece in part) for part in (before, after))
                if was != now:
                    ring = [(border, 0, low), (border, 1, low), (border, 1, high), (border, 0, high)]
                    add(ring if now else ring[::-1], 2)
    names = settings["materials"]
    return MeshData(points, faces, {UV_MAP: uvs}, UV_MAP, [names[side] for side in sides] if any(names) else [], groups)


# -- doors and windows ---------------------------------------------------------


def wall_of(scene, obj) -> str | None:
    """The wall a door or window is linked to, also from inside a group."""
    from .line_models import surface_maker
    seen, above = set(), obj.parent_id
    while above in scene.objects and above not in seen:
        seen.add(above)
        found = scene.objects[above]
        if found.spline is not None and surface_maker(found, "wall") is not None:
            return above
        above = found.parent_id if found.group else None
    return None


def openings_in(scene, wall_id: str) -> list[str]:
    return [item for item, obj in scene.objects.items() if obj.opening is not None and wall_of(scene, obj) == wall_id]


def fittings_in(scene, wall_id: str) -> list[str]:
    """The doors, windows and roof of a wall."""
    from .roofs import follows
    return [*openings_in(scene, wall_id),
            *(item for item, obj in scene.objects.items() if follows(obj) and wall_of(scene, obj) == wall_id)]


def together(scene, object_ids) -> list[str]:
    """The same objects and everything that is copied and deleted with them: what is in a group, the doors,
    windows and roof of a wall, and the leaves of a door."""
    from .groups import members, with_members
    result: dict[str, None] = {}
    for item in with_members(scene, object_ids):
        result[item] = None
        for fitting in [item] if item in scene.objects and scene.objects[item].opening else fittings_in(scene, item):
            result.update(dict.fromkeys((fitting, *members(scene, fitting))))
    return list(result)


def _within(scene, obj, wall_id: str):
    """The matrix from an object's space to that of the wall above it."""
    from .viewport_render import _local_matrix
    matrix = np.array(_local_matrix(obj))
    while obj.parent_id != wall_id:
        obj = scene.objects[obj.parent_id]
        matrix = np.array(_local_matrix(obj)) @ matrix
    return matrix


def holes(scene, wall_id: str) -> list[list]:
    """Where the doors and windows of a wall are now, as rows for the ``openings`` setting."""
    from .pivots import pivot_matrix
    items = openings_in(scene, wall_id)
    if not items:
        return []
    plan, rows = plan_of(scene.objects[wall_id]), []
    for item in items:
        obj = scene.objects[item]
        matrix = _within(scene, obj, wall_id) @ pivot_matrix(obj)
        half = matrix[:3, :3] * (np.array(obj.opening) / 2.0)  # width, depth and height as columns
        found = plan.nearest(matrix[:3, 3] @ plan.side)
        if found is None:
            continue
        number, segment, along, _left = found
        run = plan.runs[number]
        way, normal = plan.side @ run.ways[segment], plan.side @ run.normals[segment]
        place = plan.world(run.points[segment], 0.0)
        across = float((matrix[:3, 3] - place) @ normal) - sum(plan.offsets) / 2.0
        if abs(across) > plan.thickness / 2.0 + float(np.abs(normal @ half).sum()):
            continue  # it was moved out of the wall
        reach = float(abs(way @ half[:, 0]) + abs(way @ half[:, 2]))
        tall = float(np.abs(plan.up @ half).sum())
        middle = float(matrix[:3, 3] @ plan.up) - plan.base
        low, high = run.stretch(segment)
        low, high = max(low, along - reach), min(high, along + reach)
        bottom, top = max(0.0, middle - tall), min(plan.height, middle + tall)
        if high - low < _LEAST or top - bottom < _LEAST:
            continue
        spans = [(low, high)]
        if run.closed and high - low >= run.length:
            spans = [(0.0, run.length)]
        elif run.closed and low < 0.0:
            spans = [(low + run.length, run.length), (0.0, high)]
        elif run.closed and high > run.length:
            spans = [(low, run.length), (0.0, high - run.length)]
        rows += [[number, *(round(value, 9) + 0.0 for value in (*span, bottom, top))] for span in spans]
    return sorted(rows)


def _changed(scene):
    """(wall, its modifiers with the present openings) for every wall whose doors or windows moved.

    Railings and roofs are here too, as a material they use can be gone."""
    from .line_models import problem
    for item, obj in scene.objects.items():
        if (obj.spline is None or not obj.modifiers or obj.modifiers[0]["type"] not in ("wall", "railing", "roof")
                or item in scene.protected_components):
            continue
        settings = obj.modifiers[0]["parameters"]
        wall = obj.modifiers[0]["type"] == "wall"
        now = holes(scene, item) if wall else None
        names = [name if name in scene.materials else None for name in settings["materials"]]
        if now == settings.get("openings") and names == list(settings["materials"]):
            continue
        made = [{**obj.modifiers[0], "parameters": {**settings, **({"openings": now} if wall else {}), "materials": names}}, *obj.modifiers[1:]]
        if len(made) == 1 or problem(replace(obj, modifiers=made)) is None:  # an Edit Poly above may not follow
            yield item, made


def refresh(scene) -> None:
    """Let every wall follow its doors and windows, and every roof its wall."""
    from .roofs import refitted
    for item, modifiers in list(_changed(scene)):
        scene.objects[item].modifiers = modifiers
    for item, made in list(refitted(scene)):
        obj = scene.objects[item]
        obj.modifiers, obj.mesh, obj.spline = made.modifiers, made.mesh, made.spline


def shown_scene(scene):
    """The scene with walls that follow while something is still being dragged. The scene itself stays as it is."""
    from .roofs import refitted
    swapped = dict(refitted(scene))
    for item, modifiers in _changed(scene):
        swapped[item] = copy.copy(swapped.get(item, scene.objects[item]))
        swapped[item].modifiers = modifiers
    if not swapped:
        return scene
    shown = copy.copy(scene)
    shown.objects = {item: swapped.get(item, obj) for item, obj in scene.objects.items()}
    return shown


def wall_line(scene, object_id: str, **settings) -> None:
    """Make a line into a wall, or change its settings."""
    from .line_models import _facing, _line, _lines_or_error, surface_maker, with_maker
    from .scene import SceneError
    from .viewport_render import _world_matrices
    obj = _line(scene, object_id, "wall")
    old = surface_maker(obj, "wall")
    if "materials" in settings:
        settings["materials"] = list(settings["materials"])
        if any(name is not None and name not in scene.materials for name in settings["materials"]):
            raise SceneError("That material does not exist")
    if old is None:
        lines = _lines_or_error(obj.mesh.vertices, obj.spline)
        up = np.linalg.solve(np.array(_world_matrices(scene)[object_id])[:3, :3], (0.0, 0.0, 1.0))
        up /= np.linalg.norm(up)
        points = np.concatenate([line.points for line in lines])
        away = points - points.mean(axis=0)
        if np.linalg.svd(away, compute_uv=False)[1] > 1e-6 * float(np.abs(away).max()):  # not one straight line
            facing = _facing(lines)
            up = facing if facing @ up >= 0.0 else -facing
        settings["direction"] = np.where(np.abs(up) < 1e-12, 0.0, up).tolist()
    scene.set_object_modifiers(object_id, with_maker(obj.modifiers, "wall", **settings))


def placed(plan: Plan, part: int, along: float, bottom: float, side: int, size):
    """(position, rotation) in the wall for a door or window whose front looks to the left (1) or right (-1)."""
    from .viewport_render import _rotation_degrees
    run = plan.runs[part]
    width, _depth, height = size
    along = run.fitted(along, width)
    if run.closed:
        along %= run.length
    number = run.segment(along)
    way, normal = plan.side @ run.ways[number], plan.side @ run.normals[number]
    turn = np.stack((-side * way, -side * normal, plan.up), axis=1)
    bottom = min(max(bottom, 0.0), max(plan.height - height, 0.0))
    spot = plan.world(run.spot(along, sum(plan.offsets) / 2.0), bottom + height / 2.0)
    return tuple(map(float, spot)), _rotation_degrees(turn)


def _part(plan, part):
    from .scene import SceneError
    if plan is None:
        raise SceneError("Doors and windows go into a wall")
    if type(part) is not int or not 0 <= part < len(plan.runs) or not plan.runs[part].usable:
        raise SceneError("This wall does not have that part")


def create_opening(scene, wall_id: str, kind: str, name: str, settings, part: int, along: float, bottom: float,
                   side: int = 1) -> str:
    """Make a door or window in a wall."""
    from .scene import SceneError
    from .shapes import OPENINGS
    if kind not in OPENINGS:
        raise SceneError("Choose a door or a window")
    plan = plan_of(scene._object(wall_id))
    _part(plan, part)
    obj = scene.add_shape(kind, name, settings)
    obj.parent_id = wall_id
    obj.position, obj.rotation_degrees = placed(plan, part, along, bottom, 1 if side >= 0 else -1, obj.opening)
    return obj.id


def slide_opening(scene, object_id: str, wall_id: str, part: int, along: float, bottom: float, side: int = 1) -> None:
    """Move a door or window along its wall, around a corner or into another wall."""
    from .pivots import pivot_matrix
    from .scene import SceneError
    from .viewport_render import closest_transform, rotation_matrix
    obj, plan = scene._object(object_id), plan_of(scene._object(wall_id))
    if obj.opening is None or wall_of(scene, obj) is None:
        raise SceneError(f"{obj.name} is not a door or window in a wall")
    _part(plan, part)
    old = scene.objects[wall_of(scene, obj)]
    own = _within(scene, obj, old.id) @ pivot_matrix(obj)
    if obj.parent_id != wall_id and obj.parent_id != old.id:
        raise SceneError(f"{obj.name} is in a group. Take it out of the group first")
    scales = np.linalg.norm(own[:3, :3], axis=0)
    position, rotation = placed(plan, part, along, bottom, 1 if side >= 0 else -1, np.array(obj.opening) * scales)
    target = np.eye(4)
    target[:3, :3], target[:3, 3] = rotation_matrix(rotation) * scales, position
    obj.parent_id = wall_id
    obj.position, obj.rotation_degrees, obj.scale, _exact = closest_transform(
        target @ np.linalg.inv(pivot_matrix(obj)), obj.scale, obj.name)


def hit(plan: Plan, start, ray, slack: float = 0.0):
    """Where a ray in the wall's own space meets it: (distance, part, along, level, side), or ``None``.

    Openings count as wall. ``slack`` lets a click from above miss a thin wall by a little.
    """
    start, ray = np.asarray(start, dtype=float), np.asarray(ray, dtype=float)
    flat, turn = start @ plan.side, ray @ plan.side
    level, climb = float(start @ plan.up) - plan.base, float(ray @ plan.up)
    best = None
    for part, run in enumerate(plan.runs):
        if not run.usable:
            continue
        lengths = np.diff(run.starts)
        for side, offset in ((1, run.offsets[0]), (-1, run.offsets[1])):
            toward = run.normals @ turn
            with np.errstate(divide="ignore", invalid="ignore"):
                far = (offset - ((flat - run.points[:len(lengths)]) * run.normals).sum(axis=1)) / toward
                along = ((flat + far[:, None] * turn - run.points[:len(lengths)]) * run.ways).sum(axis=1)
                tall = level + far * climb
                good = ((toward * side < -1e-9) & (far > 0.0) & (along >= 0.0) & (along <= lengths)
                        & (tall >= 0.0) & (tall <= plan.height))
            for index in np.flatnonzero(good):
                if best is None or far[index] < best[0]:
                    best = (float(far[index]), part, float(run.starts[index] + along[index]), float(tall[index]), side)
    if best is None and climb < -1e-9:
        far = (plan.height - level) / climb
        found = plan.nearest(flat + far * turn) if far > 0.0 else None
        if found and plan.offsets[1] - slack <= found[3] <= plan.offsets[0] + slack:
            run = plan.runs[found[0]]
            x, y = run.points.T
            area = float(x @ np.roll(y, -1) - y @ np.roll(x, -1)) if run.closed else 1.0
            spot = run.spot(found[2], found[3])
            if math.dist(spot, flat + far * turn) <= slack + _SAME:
                best = (far, found[0], found[2], plan.height, -1 if area >= 0.0 else 1)  # outward
    return best
