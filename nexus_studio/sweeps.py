# SPDX-License-Identifier: GPL-2.0-or-later
"""Sweep for lines, like the Sweep modifier of 3ds Max: a small shape runs along the line.

The small shape is the section. It is a ready-made one, or a copy of a line in the scene. In a
section, x runs to the side of the path and y runs up.
"""

from __future__ import annotations

import math

import numpy as np

from .line_models import (
    DEFAULTS, MAX_CORNERS, MAX_FACES, MOST, Outline, _caps, _facing, _finished, _flattened,
    _line, _lines_or_error, _outlines, _regions, _strip_groups, _texture_lengths, surface_maker, with_maker,
)
from .splines import MAX_STEPS, curves, problem as line_problem

SECTIONS = {  # name -> (label, tip, sizes it uses)
    "cylinder": ("Cylinder", "A solid round bar, for rods, cables and railings", ("radius",)),
    "pipe": ("Pipe", "A round pipe that is hollow inside", ("radius", "thickness")),
    "bar": ("Bar", "A solid square or rectangular bar", ("length", "width", "corner_radius")),
    "tube": ("Tube", "A square pipe that is hollow inside", ("length", "width", "thickness", "corner_radius")),
    "half_round": ("Half Round", "Round on one side and flat on the other, for trim", ("radius",)),
    "quarter_round": ("Quarter Round", "A quarter of a circle, for the corner of a wall and a floor", ("radius",)),
    "angle": ("Angle", "An L shape", ("length", "width", "thickness", "corner_radius")),
    "channel": ("Channel", "A U shape, for gutters and rails", ("length", "width", "thickness", "corner_radius")),
    "tee": ("Tee", "A T shape", ("length", "width", "thickness", "corner_radius")),
    "wide_flange": ("Wide Flange", "An I shape, like a steel beam", ("length", "width", "thickness", "corner_radius")),
}
CUSTOM = "custom"
SIZES = ("radius", "length", "width", "thickness", "corner_radius")
_ROUND = ("cylinder", "pipe", "half_round", "quarter_round")
_SWITCHES = ("mirror_x", "mirror_y", "smooth_section", "smooth_path", "banking", "flip", "cap_start", "cap_end")
_UP = np.array((0.0, 0.0, 1.0))


def sizes_of(section: str) -> tuple[str, ...]:
    return ("scale",) if section == CUSTOM else SECTIONS[section][2]


def measure(settings) -> str:
    """The setting that stands for the whole size of a section."""
    return "scale" if settings["section"] == CUSTOM else "radius" if settings["section"] in _ROUND else "width"


def resized(settings, value: float) -> dict[str, float]:
    """The sizes after the main one became ``value``. The form stays the same."""
    name = measure(settings)
    if name == "scale":
        return {"scale": value}
    return {key: value if key == name else settings[key] * value / settings[name] for key in SIZES}


def drawn_problem(shape) -> str | None:
    """Why a copy of a drawn line cannot be a section, or ``None``."""
    def number(value):
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)

    if not isinstance(shape, dict) or set(shape) != {"vertices", "spline"} or not isinstance(shape["vertices"], list):
        return "The section is incomplete"
    if any(not isinstance(spot, (list, tuple)) or len(spot) != 3 or not all(map(number, spot))
           or max(map(abs, spot)) > MOST for spot in shape["vertices"]):
        return "The section has invalid points"
    return line_problem(shape["spline"], len(shape["vertices"]))


def settings_problem(values) -> str | None:
    def number(value):
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)

    section, shape = values["section"], values["shape"]
    if section != CUSTOM and section not in SECTIONS:
        return "Unknown Sweep section"
    if section == CUSTOM and shape is None:
        return "Click Pick Shape, then click the line you want to use as the section"
    if shape is not None:
        wrong = drawn_problem(shape)
        if wrong:
            return wrong
    if any(not number(values[key]) or not 1e-6 <= values[key] <= MOST
           for key in ("radius", "length", "width", "thickness", "scale")):
        return "Sweep sizes must be larger than zero"
    if not number(values["corner_radius"]) or not 0.0 <= values["corner_radius"] <= MOST:
        return "Corner Radius cannot be negative"
    if any(not number(values[key]) or abs(values[key]) > MOST for key in ("offset_x", "offset_y")):
        return "X Offset and Y Offset must be numbers of at most 100,000 meters"
    if not number(values["angle"]) or abs(values["angle"]) > 360.0:
        return "Sweep Angle must be from -360 to 360"
    if type(values["align"]) is not int or not -1 <= values["align"] <= 8:
        return "Pivot Alignment must be from -1 to 8"
    if type(values["steps"]) is not int or not 0 <= values["steps"] <= MAX_STEPS:
        return f"Section steps must be from 0 to {MAX_STEPS}"
    if any(type(values[key]) is not bool for key in _SWITCHES):
        return "Sweep options must be on or off"
    way = values["direction"]
    if not isinstance(way, (list, tuple)) or len(way) != 3 or not all(map(number, way)) or math.hypot(*way) < 1e-9:
        return "Sweep needs a direction"
    return None


# -- sections ----------------------------------------------------------------


def _ring(points, sharp) -> Outline:
    """A closed outline without corners on top of each other."""
    points, sharp = np.array(points, dtype=float), np.array(sharp, dtype=bool)
    keep = np.linalg.norm(points - np.roll(points, 1, axis=0), axis=1) > 1e-9 * max(1e-3, float(np.ptp(points, axis=0).max()))
    return Outline(np.column_stack((points[keep], np.zeros(keep.sum()))), sharp[keep], True)


def _corners(spots, steps: int) -> Outline:
    """An outline with right angles. Each spot is (x, y, radius of its rounding)."""
    points, sharp = [], []
    for index, (x, y, radius) in enumerate(spots):
        here = np.array((x, y))
        if radius <= 1e-9:
            points.append(here)
            sharp.append(True)
            continue
        back, on = (np.array(spots[(index + way) % len(spots)][:2]) - here for way in (-1, 1))
        back, on = back / np.linalg.norm(back), on / np.linalg.norm(on)
        for turn in np.linspace(0.0, math.pi / 2.0, steps + 2):
            points.append(here + radius * (back * (1.0 - math.sin(turn)) + on * (1.0 - math.cos(turn))))
            sharp.append(False)
    return _ring(points, sharp)


def _arc(radius: float, quarters: int, steps: int):
    turns = np.arange(quarters * (steps + 1) + 1) * math.pi / 2.0 / (steps + 1)
    return radius * np.stack((np.cos(turns), np.sin(turns)), axis=1)


def _built_in(s) -> list[Outline]:
    from .scene import SceneError
    kind, steps = s["section"], s["steps"]
    r, l, w, t, c = (s[key] for key in SIZES)
    room = {"pipe": r, "tube": min(l, w) / 2.0, "angle": min(l, w), "channel": min(l / 2.0, w), "tee": min(l, w),
            "wide_flange": min(l / 2.0, w)}.get(kind)
    if room is not None and t >= room * (1.0 - 1e-6):
        raise SceneError(f"Thickness is too large for this section. Make it less than {room:.4g} meters, "
                         "or make the section larger")
    if kind in ("cylinder", "pipe"):
        return [_ring(points := _arc(radius, 4, steps)[:-1], [False] * len(points))
                for radius in ((r,) if kind == "cylinder" else (r, r - t))]
    if kind == "half_round":  # the path runs along the middle of the flat side
        points = _arc(r, 2, steps)
        return [_ring(points, [True, *[False] * (len(points) - 2), True])]
    if kind == "quarter_round":  # the path runs along the corner
        points = np.concatenate(([(0.0, 0.0)], _arc(r, 1, steps)))
        return [_ring(points, [True, True, *[False] * (len(points) - 3), True])]
    x, y = w / 2.0, l / 2.0
    if kind in ("bar", "tube"):
        c = min(c, x, y)
        rings = [((x, y, c),)] + ([((x - t, y - t, max(0.0, c - t)),)] if kind == "tube" else [])
        return [_corners([(-a, -b, k), (a, -b, k), (a, b, k), (-a, b, k)], steps) for ((a, b, k),) in rings]
    if kind == "angle":
        c = min(c, w, l)
        k = max(0.0, c - t)
        return [_corners([(-x, -y, c), (x, -y, 0), (x, t - y, 0), (t - x, t - y, k), (t - x, y, 0), (-x, y, 0)], steps)]
    if kind == "channel":
        c = min(c, w, y)
        k = max(0.0, c - t)
        return [_corners([(-x, -y, c), (x, -y, 0), (x, t - y, 0), (t - x, t - y, k), (t - x, y - t, k), (x, y - t, 0),
                          (x, y, 0), (-x, y, c)], steps)]
    h = t / 2.0
    if kind == "tee":
        c = min(c, x - h, l - t)
        return [_corners([(-h, -y, 0), (h, -y, 0), (h, y - t, c), (x, y - t, 0), (x, y, 0), (-x, y, 0), (-x, y - t, 0),
                          (-h, y - t, c)], steps)]
    c = min(c, x - h, y - t)
    return [_corners([(-x, -y, 0), (x, -y, 0), (x, t - y, 0), (h, t - y, c), (h, y - t, c), (x, y - t, 0), (x, y, 0),
                      (-x, y, 0), (-x, y - t, 0), (-h, y - t, c), (-h, t - y, c), (-x, t - y, 0)], steps)]


def _section(settings, offset: bool = True) -> list[Outline]:
    """The section where it sits beside the path, as flat outlines."""
    from .scene import SceneError
    if settings["section"] == CUSTOM:
        lines = _outlines(settings["shape"]["vertices"], settings["shape"]["spline"])
        if not lines:
            raise SceneError("All points of the section are in the same spot")
        facing = _facing(lines)
        points = [line.points[:, :2] if abs(facing[2]) > 0.99 else _flattened(line.points, facing) for line in lines]
        lines = [Outline(np.column_stack((flat * settings["scale"], np.zeros(len(flat)))), line.sharp, line.closed)
                 for flat, line in zip(points, lines)]
    else:
        lines = _built_in(settings)
    if sum(map(len, lines)) > MAX_CORNERS:
        raise SceneError(f"The section has more than {MAX_CORNERS:,} corners. Lower its Steps")
    turn = math.radians(settings["angle"])
    flips = np.array((-1.0 if settings["mirror_x"] else 1.0, -1.0 if settings["mirror_y"] else 1.0, 1.0))
    spin = np.array(((math.cos(turn), math.sin(turn), 0.0), (-math.sin(turn), math.cos(turn), 0.0), (0.0, 0.0, 1.0)))
    spots = [(line.points * flips) @ spin for line in lines]
    shift = np.zeros(3)
    if settings["align"] >= 0:  # this place of its box goes on the path; counted from the top left
        every = np.concatenate(spots)
        low, high = every.min(axis=0), every.max(axis=0)
        part = np.array((settings["align"] % 3 / 2.0, 1.0 - settings["align"] // 3 / 2.0, 0.0))
        shift = -(low + (high - low) * part)
    if offset:
        shift = shift + (settings["offset_x"], settings["offset_y"], 0.0)
    return [Outline(spot + shift, line.sharp, line.closed) for spot, line in zip(spots, lines)]


# -- the path ----------------------------------------------------------------


def _path(line: Outline, up, banking: bool):
    """How a section stands at every corner of the path: (side, up, stretch direction, stretch, stretches of path)."""
    from .scene import SceneError
    points = line.points
    along = (np.roll(points, -1, axis=0) - points)[:None if line.closed else -1]
    lengths = np.linalg.norm(along, axis=1)
    along = along / lengths[:, None]
    if line.closed:
        before, after = np.roll(along, 1, axis=0), along
    else:
        before, after = np.concatenate((along[:1], along)), np.concatenate((along, along[-1:]))
    half = np.linalg.norm(before + after, axis=1) / 2.0  # cosine of half the bend
    if half.min() < 0.05:
        raise SceneError("The line turns straight back on itself, so nothing can run along it. Move a point")
    way = (before + after) / (2.0 * half[:, None])

    def carried(vector, start, end):  # turned along with the path, without rolling
        return vector - (start + end) * (vector @ end) / (1.0 + start @ end)

    def upright(tangent):
        flat = up - tangent * (up @ tangent)
        size = np.linalg.norm(flat)
        return flat / size if size > 0.05 else None

    first = upright(after[0])
    if first is None:
        first = np.eye(3)[int(np.argmin(np.abs(after[0])))]
        first = first - after[0] * (first @ after[0])
        first /= np.linalg.norm(first)
    ups, held = [], first
    for index in range(len(points)):
        if index:
            held = carried(held, after[index - 1], after[index])
        ups.append(carried(held, after[index], way[index]))
    ups = np.array(ups)
    if line.closed:  # a path through space ends with a roll: spread it over the whole path
        held = carried(held, after[-1], after[0])
        roll = math.atan2(held @ np.cross(after[0], first), held @ first)
        if abs(roll) > 1e-9:
            turns = -roll * np.concatenate(([0.0], np.cumsum(lengths[:-1]))) / lengths.sum()
            ups = np.cos(turns)[:, None] * ups + np.sin(turns)[:, None] * np.cross(way, ups)
    if not banking:
        for index, tangent in enumerate(way):
            straight = upright(tangent)
            follow = carried(ups[index - 1], way[index - 1], tangent) if index else ups[0]
            if straight is None:
                ups[index] = follow
            else:  # past straight up it goes on upside down, since half a turn would pinch the model
                ups[index] = -straight if index and straight @ follow < 0.0 else straight
    ups /= np.linalg.norm(ups, axis=1)[:, None]
    bend = after - before
    size = np.linalg.norm(bend, axis=1)
    bend = np.where(size[:, None] > 1e-9, bend / np.maximum(size, 1e-9)[:, None], 0.0)
    return np.cross(ups, way), ups, bend, 1.0 / half - 1.0, along


def _stand(flat, side, up, bend, stretch):
    """Section spots around one corner or all corners of the path, cut off where two stretches meet.

    ``flat`` is one section for all of them, or one for each.
    """
    spots = flat[..., 0, None] * side[..., None, :] + flat[..., 1, None] * up[..., None, :]
    return spots + (spots * bend[..., None, :]).sum(axis=-1, keepdims=True) * (
        bend * np.asarray(stretch)[..., None])[..., None, :]


def _colors(sharp, strips: int, closed: bool, smooth: bool) -> list[list[int]]:
    """Which of three colors each strip has. Strips that share one look round together."""
    groups = _strip_groups(sharp if smooth else np.ones(len(sharp), dtype=bool), strips, closed)
    return [[bit for bit in range(3) if group >> bit & 1] for group in groups]


def _skin(path, lines, reaches, start: int, count: int, settings, sides) -> None:
    """Add the polygons between the sections along one path. ``start`` is the number of its first corner."""
    levels = len(path) if path.closed else len(path) - 1
    travel, back = _texture_lengths(path), settings["flip"]
    across = _colors(path.sharp, levels, path.closed, settings["smooth_path"])
    for line, reach in zip(lines, reaches):
        strips = len(line) if line.closed else len(line) - 1
        around = _colors(line.sharp, strips, line.closed, settings["smooth_section"])
        for level in range(levels):
            low, high = start + level * count, start + (level + 1) % len(path) * count
            for strip in range(strips):
                after = (strip + 1) % len(line)
                face = (low + strip, low + after, high + after, high + strip)
                uv = [(reach[strip], travel[level]), (reach[strip + 1], travel[level]),
                      (reach[strip + 1], travel[level + 1]), (reach[strip], travel[level + 1])]
                group = sum(1 << 3 * a + b for a in across[level] for b in around[strip])
                sides.append((face[::-1] if back else face, uv[::-1] if back else uv, group))
        start += len(line)


def swept(vertices, spline, settings):
    """Run a section along lines. A closed section makes a solid, an open one a strip."""
    from .scene import SceneError
    paths = _lines_or_error(vertices, spline)
    section, groups = _regions(_section(settings), _UP)
    flat = np.concatenate([line.points for line in section])
    count = len(flat)
    if sum(map(len, paths)) * count > MAX_FACES:
        raise SceneError(f"That would make more than {MAX_FACES:,} polygons. Lower the Steps of the line or the section")
    filled = _caps(section, groups, _UP) or () if groups else ()
    own = (flat - flat.min(axis=0))[:, :2].tolist()
    reaches = [_texture_lengths(line) for line in section]
    up = np.array(settings["direction"], dtype=float)
    up /= np.linalg.norm(up)
    points, sides, caps, base = [], [], [], 0
    for path in paths:
        side, ups, bend, stretch, _along = _path(path, up, settings["banking"])
        points.append((path.points[:, None] + _stand(flat, side, ups, bend, stretch)).reshape(-1, 3))
        _skin(path, section, reaches, base, count, settings, sides)
        if not path.closed:
            for wanted, spot, backward in ((settings["cap_start"], base, not settings["flip"]),
                                           (settings["cap_end"], base + (len(path) - 1) * count, settings["flip"])):
                for corners in filled if wanted else ():
                    corners = corners[::-1] if backward else corners
                    caps.append((tuple(spot + index for index in corners), [tuple(own[index]) for index in corners], 0))
        base += len(path) * count
    return _finished(np.concatenate(points), sides, caps)


# -- what the window shows ---------------------------------------------------


def _working(obj):
    maker = surface_maker(obj, "sweep")
    return maker["parameters"] if maker is not None and maker["enabled"] else None


def section_crosses(obj) -> bool:
    """Whether the section runs through itself, so the ends stay open."""
    settings = _working(obj)
    if settings is None or not (settings["cap_start"] or settings["cap_end"]):
        return False
    paths = _outlines(obj.mesh.vertices, obj.spline)
    lines, groups = _regions(_section(settings), _UP)
    return any(not path.closed for path in paths) and (groups is None or _caps(lines, groups, _UP) is None)


def too_wide(obj) -> bool:
    """Whether the section is wider than a bend has room for, so the model folds over itself there."""
    settings = _working(obj)
    if settings is None:
        return False
    flat = np.concatenate([line.points for line in _section(settings)])
    for path in _outlines(obj.mesh.vertices, obj.spline):
        try:
            side, ups, bend, stretch, along = _path(path, np.array(settings["direction"], dtype=float), settings["banking"])
        except ValueError:
            return False
        rings = path.points[:, None] + _stand(flat, side, ups, bend, stretch)
        steps = (np.roll(rings, -1, axis=0) - rings)[:len(along)]
        if ((steps * along[:, None]).sum(axis=2) < -1e-9).any():
            return True
    return False


def sweep_places(obj) -> dict:
    """What the handles need, at the start of the line: [(what, place, change per unit)] and the middle."""
    settings = _working(obj)
    path = _outlines(obj.mesh.vertices, obj.spline)[0]
    up = np.array(settings["direction"], dtype=float)
    side, ups, bend, stretch, _along = _path(path, up / np.linalg.norm(up), settings["banking"])

    def there(x, y):
        return _stand(np.array([(x, y, 0.0)]), side[0], ups[0], bend[0], stretch[0])[0]

    flat = np.concatenate([line.points for line in _section(settings, offset=False)])
    x, y = flat[int(np.argmax(np.round(np.linalg.norm(flat, axis=1), 9)))][:2]
    middle = path.points[0] + there(settings["offset_x"], settings["offset_y"])
    found = [("size", tuple((middle + there(x, y)).tolist()),
              tuple((there(x, y) / settings[measure(settings)]).tolist()))]
    if settings["section"] not in ("cylinder", "pipe"):  # turning those changes nothing
        x, y = -1.8 * y, 1.8 * x
        found.append(("angle", tuple((middle + there(x, y)).tolist()),
                      tuple((there(-y, x) * math.radians(1.0)).tolist())))
    return {"middle": tuple(middle.tolist()), "handles": found}


# -- changing the scene ------------------------------------------------------


def _first_sizes(obj) -> dict[str, float]:
    """Sizes that suit the line, so the first result is neither a hair nor a balloon."""
    points = np.concatenate([line.points for line in curves(obj.mesh.vertices, obj.spline)])
    radius = float(f"{max(0.03 * float(np.ptp(points, axis=0).max()), 0.001):.1g}")
    return {"radius": radius, "length": 2 * radius, "width": 2 * radius, "thickness": radius / 4.0}


def _picked(scene, obj, section_id: str) -> dict:
    """A copy of another line, as large as it is in the scene beside ``obj``."""
    from .scene import SceneError
    from .viewport_render import _world_matrices
    source = scene._object(section_id)
    if source.spline is None:
        raise SceneError(f"{source.name} is not a line. Pick a line as the shape")
    if source.id == obj.id:
        raise SceneError("A line cannot run along itself. Pick another line as the shape")
    matrices = _world_matrices(scene)
    own, base = (np.linalg.norm(np.array(matrices[item])[:3, :3], axis=0) for item in (section_id, obj.id))
    scale = own / float(np.prod(base)) ** (1.0 / 3.0)
    return {"vertices": (np.array(source.mesh.vertices) * scale).tolist(), "spline": dict(source.spline)}


def sweep_line(scene, object_id: str, section_id: str | None = None, **settings) -> None:
    """Run a section along a line, or change how. ``section_id`` is a line to copy as the section."""
    from .scene import SceneError
    obj = _line(scene, object_id, "sweep")
    unknown = set(settings) - set(DEFAULTS["sweep"]) | ({"shape"} & set(settings))
    if unknown:
        raise SceneError(f"Unknown Sweep setting: {', '.join(sorted(unknown))}")
    old = surface_maker(obj, "sweep")
    values = {**({} if old else _first_sizes(obj)), **{key: value for key, value in settings.items() if value is not None}}
    if section_id is not None:
        values.update(section=CUSTOM, scale=1.0, shape=_picked(scene, obj, section_id))
    scene.set_object_modifiers(object_id, with_maker(obj.modifiers, "sweep", **values))


def moved(old, matrix) -> dict:
    """The settings after the pivot moved. ``matrix`` turns, moves, mirrors or scales evenly."""
    turn = np.asarray(matrix, dtype=float)[:3, :3]
    way = turn @ np.array(old["direction"], dtype=float)
    way /= np.linalg.norm(way)
    result = {**old, "direction": np.where(np.abs(way) < 1e-15, 0.0, way).tolist()}
    volume = float(np.linalg.det(turn))
    size = abs(volume) ** (1.0 / 3.0)
    if abs(size - 1.0) > 1e-12:
        for key in (*SIZES, "scale", "offset_x", "offset_y"):
            result[key] = old[key] * size
    if volume < 0.0:  # left and right trade places
        result.update(mirror_x=not old["mirror_x"], angle=-old["angle"], offset_x=-result["offset_x"])
        if old["align"] >= 0:
            result["align"] = old["align"] // 3 * 3 + 2 - old["align"] % 3
    return result
