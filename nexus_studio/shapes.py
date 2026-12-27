# SPDX-License-Identifier: GPL-2.0-or-later
"""Starter shapes that remember their size and segments, so both can be changed later.

An object keeps its shape settings together with a fingerprint of the geometry
they made. Once the geometry is edited by hand the fingerprint no longer fits,
and the settings are left alone instead of overwriting that work.
"""

from __future__ import annotations

from array import array
from dataclasses import dataclass
import hashlib
from itertools import chain
import math
from typing import Any, Mapping

from . import geospheres

MAX_FACES = 100_000
_LONGEST = 100_000.0


@dataclass(frozen=True)
class Setting:
    key: str
    label: str
    default: float | int | bool | str
    low: float | int = 0.0001  # for words: the fewest and most letters
    high: float | int = _LONGEST
    is_angle: bool = False  # degrees, percent or turns, instead of meters
    choices: tuple = ()  # (what the user sees, value) of a list to choose from

    @property
    def is_flag(self) -> bool:
        return isinstance(self.default, bool)

    @property
    def is_text(self) -> bool:
        return isinstance(self.default, str)

    @property
    def is_count(self) -> bool:
        return isinstance(self.default, int) and not self.is_flag

    @property
    def is_length(self) -> bool:
        return isinstance(self.default, float) and not self.is_angle


def _count(key, label, default, low, high):
    return Setting(key, label, default, low, high)


def _opening(width, height, *more, leaf="Leaf", thick=0.04, rail=0.1, across=1, up=1):
    """The settings of a door or window; ``more`` are those only this kind has."""
    return (Setting("width", "Width", width, 0.05, 100.0), Setting("height", "Height", height, 0.05, 100.0),
            Setting("depth", "Depth", 0.2, 0.005, 100.0), Setting("frame", "Frame width", 0.05, 0.001, 10.0),
            Setting("leaf", f"{leaf} thickness", thick, 0.002, 10.0), Setting("rail", "Rail width", rail, 0.002, 10.0),
            _count("panels_across", "Panels across", across, 0 if leaf == "Leaf" else 1, 12),
            _count("panels_up", "Panels up", up, 0 if leaf == "Leaf" else 1, 12), *more)


def _open(label, high):
    return Setting("open", label, 0.0, 0.0, high, True)


_GLASS = Setting("glass", "Glass panels", False)
_DOUBLE = Setting("double", "Double", False)
_HINGE = Setting("hinge", "Hinge on the other side", False)
_SWING = Setting("swing", "Open to the other side", False)
_SASH = {"leaf": "Sash", "rail": 0.04}
OPENINGS = {  # these cut a hole into the wall they are linked to, see walls.py
    "pivot_door": _opening(1.0, 2.2, _open("Open (\u00b0)", 180.0), _GLASS, _DOUBLE, _HINGE, _SWING, up=2),
    "sliding_door": _opening(1.8, 2.2, _open("Open (%)", 100.0), Setting("glass", "Glass panels", True),
                             Setting("hinge", "Slide the other leaf", False),
                             Setting("swing", "Other leaf in front", False)),
    "bifold_door": _opening(1.0, 2.2, _open("Open (\u00b0)", 89.0), _GLASS, _DOUBLE,
                            Setting("hinge", "Fold to the other end", False),
                            Setting("swing", "Fold to the other side", False), up=2),
    "doorway": (Setting("width", "Width", 1.0, 0.05, 100.0), Setting("height", "Height", 2.2, 0.05, 100.0),
                Setting("depth", "Depth", 0.2, 0.005, 100.0), Setting("frame", "Frame width", 0.05, 0.001, 10.0)),
    "fixed_window": _opening(1.2, 1.2, across=2, up=2, **_SASH),
    "casement_window": _opening(1.2, 1.2, _open("Open (\u00b0)", 180.0), Setting("double", "Double", True), _HINGE, _SWING,
                                **_SASH),
    "awning_window": _opening(1.2, 0.6, _open("Open (\u00b0)", 90.0), Setting("hinge", "Hinge at the bottom", False),
                              _SWING, **_SASH),
    "pivoted_window": _opening(0.9, 1.2, _open("Open (\u00b0)", 90.0), Setting("flat", "Turn over the top", False), **_SASH),
    "sliding_window": _opening(1.4, 1.2, _open("Open (%)", 100.0), Setting("hung", "Slide up and down", False),
                               Setting("hinge", "Slide the other sash", False),
                               Setting("swing", "Other sash in front", False), **_SASH),
}
FILL_CHOICES = (("Nothing", "none"), ("Pickets", "pickets"), ("Solid panels", "panel"), ("Glass", "glass"))


def _stairs(*sizes, more=(), after=()):
    """The settings of a staircase, see stairs.py. ``more`` and ``after`` are those only this kind has."""
    return (*sizes, Setting("height", "Height", 3.0), *more, _count("steps", "Steps", 16, 2, 200),
            Setting("style", "Style", "closed", choices=(("Open", "open"), ("Closed", "closed"), ("Box", "box"))),
            Setting("thickness", "Step thickness", 0.05, 0.001, 10.0), *after,
            Setting("stringers", "Side boards", False), Setting("stringer_depth", "Side board height", 0.25, 0.01, 10.0),
            Setting("stringer_width", "Side board thickness", 0.04, 0.002, 10.0),
            Setting("rail_left", "Railing on the left", False), Setting("rail_right", "Railing on the right", False),
            Setting("rail_height", "Railing height", 1.0, 0.05, 10.0),
            Setting("fill", "Between posts", "pickets", choices=FILL_CHOICES))


_FLIGHT = Setting("flight", "Stair width", 1.0)
_OTHER_WAY = Setting("other_way", "Turn the other way", False)
STAIRS = {
    "straight_stairs": _stairs(Setting("width", "Width", 1.0), Setting("depth", "Length", 4.0)),
    "l_stairs": _stairs(Setting("width", "Width", 3.0), Setting("depth", "Length", 3.0), more=(_FLIGHT,), after=(_OTHER_WAY,)),
    "u_stairs": _stairs(Setting("width", "Width", 2.2), Setting("depth", "Length", 3.0), more=(_FLIGHT,), after=(_OTHER_WAY,)),
    "spiral_stairs": _stairs(Setting("radius", "Radius", 1.0), more=(
        Setting("flight", "Stair width", 0.9), Setting("turn", "Turn (\u00b0)", 360.0, 10.0, 3600.0, True)), after=(
        _count("segments", "Segments per step", 3, 1, 32), Setting("pole", "Pole in the middle", True), _OTHER_WAY)),
}
SHAPES: dict[str, tuple[Setting, ...]] = {
    "box": (Setting("width", "Width", 1.0), Setting("depth", "Depth", 1.0), Setting("height", "Height", 1.0),
            _count("width_segments", "Width segments", 1, 1, 200),
            _count("depth_segments", "Depth segments", 1, 1, 200),
            _count("height_segments", "Height segments", 1, 1, 200)),
    "plane": (Setting("width", "Width", 1.0), Setting("depth", "Depth", 1.0),
              _count("width_segments", "Width segments", 1, 1, 300),
              _count("depth_segments", "Depth segments", 1, 1, 300)),
    "sphere": (Setting("radius", "Radius", 0.5), _count("segments", "Sides", 32, 3, 1024),
               _count("rings", "Rings", 16, 2, 1024),
               Setting("hemisphere", "Hemisphere (%)", 0.0, 0.0, 95.0, True)),  # how much is cut off the bottom
    "geosphere": (Setting("radius", "Radius", 0.5), Setting("type", "Type", "icosa", choices=geospheres.TYPES),
                  _count("segments", "Segments", 4, 1, 128), Setting("dome", "Hemisphere (dome)", False)),
    "cylinder": (Setting("radius", "Radius", 0.5), Setting("height", "Height", 1.0),
                 _count("segments", "Sides", 32, 3, 1024), _count("height_segments", "Height segments", 1, 1, 500)),
    "cone": (Setting("radius", "Bottom radius", 0.5), Setting("top_radius", "Top radius", 0.0, 0.0),
             Setting("height", "Height", 1.0), _count("segments", "Sides", 32, 3, 1024),
             _count("height_segments", "Height segments", 1, 1, 500)),
    "torus": (Setting("major_radius", "Ring radius", 0.5), Setting("minor_radius", "Tube radius", 0.15),
              _count("major_segments", "Sides around", 48, 3, 1024),
              _count("minor_segments", "Sides of the tube", 12, 3, 512)),
    "capsule": (Setting("radius", "Radius", 0.5), Setting("height", "Height", 2.0),
                _count("segments", "Sides", 32, 3, 1024), _count("hemisphere_rings", "Rings per end", 8, 2, 512)),
    "tube": (Setting("radius", "Outer radius", 0.5), Setting("inner_radius", "Inner radius", 0.4),
             Setting("height", "Height", 1.0), _count("segments", "Sides", 32, 3, 1024),
             _count("height_segments", "Height segments", 1, 1, 500)),
    "pyramid": (Setting("width", "Width", 1.0), Setting("depth", "Depth", 1.0), Setting("height", "Height", 1.0),
                _count("width_segments", "Width segments", 1, 1, 200),
                _count("depth_segments", "Depth segments", 1, 1, 200),
                _count("height_segments", "Height segments", 1, 1, 200)),
    "prism": (Setting("width", "Width", 1.0), Setting("depth", "Depth", 1.0), Setting("height", "Height", 1.0),
              Setting("ridge", "Ridge place (%)", 50.0, 0.0, 100.0, True),
              _count("depth_segments", "Depth segments", 1, 1, 500),
              _count("height_segments", "Height segments", 1, 1, 500)),
    "wedge": (Setting("width", "Width", 1.0), Setting("depth", "Depth", 1.0), Setting("height", "Height", 1.0),
              _count("depth_segments", "Depth segments", 1, 1, 500),
              _count("height_segments", "Height segments", 1, 1, 500)),
    "rounded_box": (Setting("width", "Width", 1.0), Setting("depth", "Depth", 1.0), Setting("height", "Height", 1.0),
                    Setting("rounding", "Rounding", 0.1),
                    _count("rounding_segments", "Rounding segments", 2, 1, 32),
                    _count("width_segments", "Width segments", 1, 1, 100),
                    _count("depth_segments", "Depth segments", 1, 1, 100),
                    _count("height_segments", "Height segments", 1, 1, 100)),
    "rectangle": (Setting("width", "Width", 1.0), Setting("depth", "Length", 1.0),
                  Setting("corner_radius", "Corner radius", 0.0, 0.0)),
    "circle": (Setting("radius", "Radius", 0.5),),
    "arc": (Setting("radius", "Radius", 0.5), Setting("start", "From (\u00b0)", 0.0, 0.0, 360.0, True),
            Setting("end", "To (\u00b0)", 180.0, 0.0, 360.0, True)),
    "ellipse": (Setting("width", "Width", 1.0), Setting("depth", "Length", 0.6)),
    "polygon": (Setting("radius", "Radius", 0.5), _count("sides", "Sides", 6, 3, 100),
                Setting("corner_radius", "Corner radius", 0.0, 0.0)),
    "star": (Setting("radius", "Tip radius", 0.5), Setting("inner_radius", "Inner radius", 0.25),
             _count("points", "Points", 5, 3, 100), Setting("twist", "Twist (\u00b0)", 0.0, -180.0, 180.0, True),
             Setting("tip_rounding", "Tip rounding", 0.0, 0.0), Setting("inner_rounding", "Inner rounding", 0.0, 0.0)),
    "helix": (Setting("radius", "Bottom radius", 0.5), Setting("top_radius", "Top radius", 0.5, 0.0),
              Setting("height", "Height", 1.0, 0.0), Setting("turns", "Turns", 3.0, 0.05, 100.0, True),
              Setting("bias", "Bias (%)", 0.0, -100.0, 100.0, True), Setting("clockwise", "Clockwise", False)),
    # ``size`` is the height of a capital letter; without a font the one of the program is used
    "text": (Setting("text", "Text", "Text", 1, 256), Setting("font", "Font", "", 0, 256),
             Setting("size", "Letter height", 0.5), Setting("spacing", "Spacing (%)", 100.0, 50.0, 400.0, True),
             Setting("bold", "Bold", False), Setting("italic", "Italic", False)),
}
SHAPES.update(OPENINGS)
SHAPES.update(STAIRS)
_NAMES = {"geosphere": "GeoSphere", "bifold_door": "BiFold Door", "l_stairs": "L-Shaped Stairs", "u_stairs": "U-Shaped Stairs"}
LINE_SHAPES = ("rectangle", "circle", "arc", "ellipse", "polygon", "star", "helix", "text")  # these are lines without polygons, see splines.py


def shape_name(kind: str) -> str:
    """What the user sees: Rounded Box for rounded_box."""
    return _NAMES.get(kind) or kind.replace("_", " ").title()


def default_settings(kind: str) -> dict[str, Any]:
    return {setting.key: setting.default for setting in SHAPES[kind]}


def fitted_settings(kind: str, values: Mapping[str, Any]) -> dict[str, Any]:
    """Return complete settings, or raise ``ValueError``. Sizes that exclude each other are fitted."""
    if kind not in SHAPES:
        raise ValueError(f"Unknown shape: {kind}")
    known = {setting.key for setting in SHAPES[kind]}
    if not isinstance(values, Mapping) or set(values) - known:
        raise ValueError("These settings do not belong to this shape")
    result: dict[str, Any] = {}
    for setting in SHAPES[kind]:
        value = values.get(setting.key, setting.default)
        if setting.is_flag:
            if type(value) is not bool:
                raise ValueError(f"{setting.label} must be on or off")
            result[setting.key] = value
            continue
        if setting.choices:
            if value not in [choice for _label, choice in setting.choices]:
                raise ValueError(f"{setting.label} must be one of: {', '.join(label for label, _choice in setting.choices)}")
            result[setting.key] = value
            continue
        if setting.is_text:
            if not isinstance(value, str) or not value.isprintable():
                raise ValueError(f"{setting.label} must be one line of ordinary characters")
            if not setting.low <= len(value.strip()) or len(value) > setting.high:
                raise ValueError(f"{setting.label} needs from {setting.low} to {setting.high} characters")
            result[setting.key] = value
            continue
        if setting.is_count:
            if type(value) is not int:
                raise ValueError(f"{setting.label} must be a whole number")
        elif isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError(f"{setting.label} must be a number")
        if not setting.low <= value <= setting.high:
            raise ValueError(f"{setting.label} must be from {setting.low:g} to {setting.high:g}")
        result[setting.key] = value if setting.is_count else float(value)
    if kind == "capsule":
        result["height"] = max(result["height"], 2.0 * result["radius"])
    elif kind == "torus":
        result["minor_radius"] = min(result["minor_radius"], 0.98 * result["major_radius"])
    elif kind == "tube":
        result["inner_radius"] = min(result["inner_radius"], 0.98 * result["radius"])
    elif kind == "rounded_box":
        result["rounding"] = min(result["rounding"], 0.49 * min(result[key] for key in ("width", "depth", "height")))
    elif kind == "rectangle":
        result["corner_radius"] = min(result["corner_radius"], result["width"] / 2, result["depth"] / 2)
    elif kind in OPENINGS:  # the frame leaves room for a leaf, and the leaf fits into the frame
        result["frame"] = min(result["frame"], 0.25 * min(result["width"], result["height"]))
        if "leaf" in result:
            result["leaf"] = min(result["leaf"], (0.45 if kind.startswith("sliding") else 0.9) * result["depth"])
    elif kind in STAIRS:
        from .stairs import fit
        fit(kind, result)
    elif kind in ("polygon", "star"):
        from .line_shapes import fit_rounding
        fit_rounding(kind, result)
    if _face_count(kind, result) > MAX_FACES:
        raise ValueError(f"That many segments would make more than {MAX_FACES:,} polygons. Use fewer.")
    return result


def _face_count(kind: str, s: Mapping[str, Any]) -> int:
    if kind in LINE_SHAPES:
        return 0
    if kind in OPENINGS:
        return 100 + 60 * s.get("panels_across", 0) * s.get("panels_up", 0)
    if kind in STAIRS:
        return 100 + s["steps"] * (10 + 4 * s.get("segments", 1))
    if kind == "box":
        x, y, z = s["width_segments"], s["depth_segments"], s["height_segments"]
        return 2 * (x * y + y * z + x * z)
    if kind == "rounded_box":
        x, y, z = (s[f"{side}_segments"] + 2 * s["rounding_segments"] for side in ("width", "depth", "height"))
        return 2 * (x * y + y * z + x * z)
    if kind == "tube":
        return 2 * s["segments"] * (s["height_segments"] + 1)
    if kind == "pyramid":
        x, y = s["width_segments"], s["depth_segments"]
        return x * y + 2 * (x + y) * s["height_segments"]
    if kind in ("prism", "wedge"):
        return s["depth_segments"] * (2 * s["height_segments"] + 1) + 2 * s["height_segments"]
    if kind == "plane":
        return s["width_segments"] * s["depth_segments"]
    if kind == "sphere":
        return s["segments"] * s["rings"]
    if kind == "geosphere":
        return geospheres.face_count(s["type"], s["segments"])
    if kind == "torus":
        return s["major_segments"] * s["minor_segments"]
    if kind == "capsule":
        return s["segments"] * (2 * s["hemisphere_rings"] + 1)
    return s["segments"] * s["height_segments"] + 2


def box_geometry(width, depth, height, x_steps: int, y_steps: int, z_steps: int, place=None):
    """A closed box whose sides share their border points. ``place`` can put them somewhere else."""
    counts, sizes = (x_steps, y_steps, z_steps), (width, depth, height)
    vertices, index_of = [], {}

    def corner(spot):
        if spot not in index_of:
            index_of[spot] = len(vertices)
            vertices.append(place(spot) if place else tuple(sizes[a] * (spot[a] / counts[a] - 0.5) for a in range(3)))
        return index_of[spot]

    faces = []
    for fixed, across, up in ((2, 0, 1), (0, 1, 2), (1, 2, 0)):  # cyclic, so (across, up) faces outward
        for end in (0, counts[fixed]):
            for j in range(counts[up]):
                for i in range(counts[across]):
                    face = []
                    for di, dj in ((0, 0), (1, 0), (1, 1), (0, 1)):
                        spot = [0, 0, 0]
                        spot[fixed], spot[across], spot[up] = end, i + di, j + dj
                        face.append(corner(tuple(spot)))
                    faces.append(tuple(face if end else reversed(face)))
    return vertices, faces


def rounded_box_geometry(s: Mapping[str, Any]):
    """A box with round edges and corners: every point of a finer box moves onto the round surface."""
    round_steps, rounding = s["rounding_segments"], s["rounding"]
    sizes, flat = ((s["width"], s["depth"], s["height"]),
                   (s["width_segments"], s["depth_segments"], s["height_segments"]))

    def place(spot):
        middle, way = [], []
        for size, steps, index in zip(sizes, flat, spot):
            reach = size / 2.0 - rounding  # where the round part starts
            into = index - round_steps
            middle.append(reach * (2.0 * min(max(into, 0), steps) / steps - 1.0))
            turn = min(into, 0) + max(into - steps, 0)
            way.append(math.tan(math.pi / 4.0 * turn / round_steps))  # even angles
        length = math.hypot(*way)
        return tuple(middle[a] + rounding * way[a] / length for a in range(3))

    return box_geometry(*sizes, *(steps + 2 * round_steps for steps in flat), place)


def tube_geometry(radius, inner_radius, height, segments: int, height_segments: int):
    """A pipe with a wall: rings of points up the outside, then down the inside."""
    turns = [(math.cos(math.tau * i / segments), math.sin(math.tau * i / segments)) for i in range(segments)]
    levels = [height * (k / height_segments - 0.5) for k in range(height_segments + 1)]
    rings = [(radius, z) for z in levels] + [(inner_radius, z) for z in reversed(levels)]
    vertices = [(wide * x, wide * y, z) for wide, z in rings for x, y in turns]
    faces = []
    for ring in range(len(rings)):
        low, high = ring * segments, (ring + 1) % len(rings) * segments
        faces += [(low + i, low + (i + 1) % segments, high + (i + 1) % segments, high + i) for i in range(segments)]
    return vertices, faces


def pyramid_geometry(width, depth, height, x_steps: int, y_steps: int, z_steps: int):
    vertices, faces = plane_geometry(width, depth, x_steps, y_steps)
    vertices = [(x, y, -height / 2.0) for x, y, _z in vertices]
    faces = [tuple(reversed(face)) for face in faces]
    row = x_steps + 1
    around = ([x for x in range(x_steps)] + [y * row + x_steps for y in range(y_steps)]
              + [y_steps * row + x for x in range(x_steps, 0, -1)] + [y * row for y in range(y_steps, 0, -1)])
    border, lower = [vertices[index] for index in around], around
    for step in range(1, z_steps):
        part, start = step / z_steps, len(vertices)
        vertices += [(x * (1.0 - part), y * (1.0 - part), height * (part - 0.5)) for x, y, _z in border]
        upper = list(range(start, start + len(around)))
        faces += [(a, b, c, d) for a, b, c, d in zip(lower, lower[1:] + lower[:1], upper[1:] + upper[:1], upper)]
        lower = upper
    top = len(vertices)
    vertices.append((0.0, 0.0, height / 2.0))
    faces += [(a, b, top) for a, b in zip(lower, lower[1:] + lower[:1])]
    return vertices, faces


def prism_geometry(width, depth, height, ridge: float, y_steps: int, z_steps: int):
    """A triangle seen from the front, pulled back along Y. ``ridge`` is where its top lies, 0 left to 1 right."""
    top, half = width * (ridge - 0.5), width / 2.0
    climb = [k / z_steps for k in range(z_steps)]
    outline = ([(half + (top - half) * part, height * (part - 0.5)) for part in climb] + [(top, height / 2.0)]
               + [(-half + (top + half) * part, height * (part - 0.5)) for part in reversed(climb)])
    count = len(outline)
    vertices = [(x, depth * (j / y_steps - 0.5), z) for j in range(y_steps + 1) for x, z in outline]
    faces = [(j * count + i, (j + 1) * count + i, (j + 1) * count + (i + 1) % count, j * count + (i + 1) % count)
             for j in range(y_steps) for i in range(count)]
    for start, step in ((0, 1), (y_steps * count, -1)):  # the front, and the back the other way round
        ends = [(count - 1 - k, k, k + 1, count - 2 - k) for k in range(z_steps - 1)]
        ends.append((z_steps + 1, z_steps - 1, z_steps))
        faces += [tuple(start + index for index in end)[::step] for end in ends]
    return vertices, faces


def solid_geometry(kind: str, s: Mapping[str, Any]):
    """Points and polygons of the shapes that have no function of their own in scene.py."""
    if kind == "rounded_box":
        return rounded_box_geometry(s)
    if kind == "tube":
        return tube_geometry(**s)
    if kind == "geosphere":
        return geospheres.geometry(**s)
    sizes = s["width"], s["depth"], s["height"]
    if kind == "pyramid":
        return pyramid_geometry(*sizes, s["width_segments"], s["depth_segments"], s["height_segments"])
    return prism_geometry(*sizes, s["ridge"] / 100.0 if kind == "prism" else 1.0,
                          s["depth_segments"], s["height_segments"])


def plane_geometry(width, depth, x_steps: int, y_steps: int):
    vertices = [(width * (x / x_steps - 0.5), depth * (y / y_steps - 0.5), 0.0)
                for y in range(y_steps + 1) for x in range(x_steps + 1)]
    row = x_steps + 1
    faces = [(y * row + x, y * row + x + 1, (y + 1) * row + x + 1, (y + 1) * row + x)
             for y in range(y_steps) for x in range(x_steps)]
    return vertices, faces


def fingerprint(vertices, faces) -> str:
    digest = hashlib.blake2b(digest_size=16)
    digest.update(array("d", chain.from_iterable(vertices)).tobytes())
    digest.update(array("q", map(len, faces)).tobytes())
    digest.update(array("q", chain.from_iterable(faces)).tobytes())
    return digest.hexdigest()


def shape_record(kind: str, settings: Mapping[str, Any], vertices, faces) -> dict[str, Any]:
    return {"kind": kind, "settings": fitted_settings(kind, settings), "fingerprint": fingerprint(vertices, faces)}


def readable_record(data: Any) -> dict[str, Any] | None:
    """Return saved shape settings, or ``None`` when a project holds something unusable."""
    try:
        if len(data["fingerprint"]) != 32:
            return None
        return {"kind": data["kind"], "settings": fitted_settings(data["kind"], data["settings"]),
                "fingerprint": str(data["fingerprint"])}
    except (KeyError, TypeError, ValueError):
        return None


@dataclass(frozen=True)
class SizeHandle:
    key: str
    label: str
    place: tuple[float, float, float]  # on the shape, in its own space
    direction: tuple[float, float, float]
    ratio: float  # how much the setting grows per meter of travel


def size_handles(kind: str, s: Mapping[str, Any]) -> tuple[SizeHandle, ...]:
    """Spots to drag. Width and depth grow both ways; height grows from the base."""
    if kind in OPENINGS:
        from .doors_windows import handles
        return handles(kind, s)
    if kind in STAIRS:
        from .stairs import handles
        return handles(kind, s)
    x, front, z = (1.0, 0.0, 0.0), (0.0, -1.0, 0.0), (0.0, 0.0, 1.0)  # the sides the starting view shows
    if kind in ("box", "plane"):
        sides = (SizeHandle("width", "Width", (s["width"] / 2, 0.0, 0.0), x, 2.0),
                 SizeHandle("depth", "Depth", (0.0, -s["depth"] / 2, 0.0), front, 2.0))
        return sides if kind == "plane" else (*sides, _top(s))
    if kind == "rounded_box":
        return (SizeHandle("width", "Width", (s["width"] / 2, 0.0, 0.0), x, 2.0),
                SizeHandle("depth", "Depth", (0.0, -s["depth"] / 2, 0.0), front, 2.0), _top(s),
                SizeHandle("rounding", "Rounding", (s["width"] / 2 - s["rounding"], s["rounding"] - s["depth"] / 2,
                                                    s["height"] / 2), (-1.0, 0.0, 0.0), 1.0))
    if kind in ("pyramid", "prism", "wedge"):
        ridge = s["width"] * ({"prism": s.get("ridge"), "wedge": 100.0}.get(kind, 50.0) / 100.0 - 0.5)
        sides = (SizeHandle("width", "Width", (s["width"] / 2, 0.0, -s["height"] / 2), x, 2.0),
                 SizeHandle("depth", "Depth", (-s["width"] / 4 if kind == "prism" else 0.0, -s["depth"] / 2,
                                               -s["height"] / 2), front, 2.0),
                 SizeHandle("height", "Height", (ridge, 0.0, s["height"] / 2), z, 1.0))
        return sides if kind != "prism" else (*sides, SizeHandle(
            "ridge", "Ridge", (ridge, -s["depth"] / 2, 0.0), x, 100.0 / s["width"]))
    if kind == "tube":
        return (SizeHandle("radius", "Outer radius", (s["radius"], 0.0, 0.0), x, 1.0),
                SizeHandle("inner_radius", "Inner radius", (0.0, -s["inner_radius"], s["height"] / 2), front, 1.0),
                SizeHandle("height", "Height", (-(s["radius"] + s["inner_radius"]) / 2, 0.0, s["height"] / 2), z, 1.0))
    if kind == "rectangle":
        return (SizeHandle("width", "Width", (s["width"] / 2, 0.0, 0.0), x, 2.0),
                SizeHandle("depth", "Length", (0.0, -s["depth"] / 2, 0.0), front, 2.0),
                SizeHandle("corner_radius", "Corner radius", (s["width"] / 2 - s["corner_radius"], s["depth"] / 2, 0.0),
                           (-1.0, 0.0, 0.0), 1.0))
    if kind == "ellipse":
        return (SizeHandle("width", "Width", (s["width"] / 2, 0.0, 0.0), x, 2.0),
                SizeHandle("depth", "Length", (0.0, -s["depth"] / 2, 0.0), front, 2.0))
    if kind == "polygon":  # a corner, and where the rounding of the next one along the bottom starts
        half = math.pi / s["sides"]
        low, reach = -s["radius"] * math.cos(half), math.tan(half)
        out = (math.sin(half), -math.cos(half), 0.0)
        return (SizeHandle("radius", "Radius", (s["radius"] * out[0], low, 0.0), out, 1.0),
                SizeHandle("corner_radius", "Corner radius", (s["corner_radius"] * reach - s["radius"] * out[0], low, 0.0),
                           x, 1.0 / reach))
    if kind == "star":
        turn = math.pi / 2.0 - math.pi / s["points"] + math.radians(s["twist"])  # the inner corner right of the top
        out = (math.cos(turn), math.sin(turn), 0.0)
        return (SizeHandle("radius", "Tip radius", (0.0, s["radius"], 0.0), (0.0, 1.0, 0.0), 1.0),
                SizeHandle("inner_radius", "Inner radius", tuple(s["inner_radius"] * part for part in out), out, 1.0))
    if kind == "helix":
        return (SizeHandle("radius", "Bottom radius", (s["radius"], 0.0, -s["height"] / 2), x, 1.0),
                SizeHandle("top_radius", "Top radius", (0.0, -s["top_radius"], s["height"] / 2), front, 1.0), _top(s))
    if kind == "text":
        return (SizeHandle("size", "Letter height", (0.0, s["size"] / 2, 0.0), (0.0, 1.0, 0.0), 2.0),)
    if kind == "arc":  # in the middle of the arc
        middle = math.radians(s["start"] + ((s["end"] - s["start"]) % 360.0 or 360.0) / 2.0)
        out = (math.cos(middle), math.sin(middle), 0.0)
        return (SizeHandle("radius", "Radius", (s["radius"] * out[0], s["radius"] * out[1], 0.0), out, 1.0),)
    if kind in ("sphere", "geosphere", "circle"):
        reach = SizeHandle("radius", "Radius", (s["radius"], 0.0, 0.0), x, 1.0)
        if kind != "sphere":
            return (reach,)
        level = s["hemisphere"] / 50.0 - 1.0  # where the bottom is cut, on the border the starting view shows
        return (reach, SizeHandle("hemisphere", "Hemisphere", (0.0, -s["radius"] * math.sqrt(1.0 - level * level),
                                                                s["radius"] * level), z, 50.0 / s["radius"]))
    if kind == "torus":
        return (SizeHandle("major_radius", "Ring radius", (0.0, -s["major_radius"], 0.0), front, 1.0),
                SizeHandle("minor_radius", "Tube radius", (s["major_radius"], 0.0, s["minor_radius"]), z, 1.0))
    level = -s["height"] / 2 if kind == "cone" else 0.0
    return (SizeHandle("radius", "Radius", (s["radius"], 0.0, level), x, 1.0), _top(s))


def _top(s) -> SizeHandle:
    return SizeHandle("height", "Height", (0.0, 0.0, s["height"] / 2), (0.0, 0.0, 1.0), 1.0)
