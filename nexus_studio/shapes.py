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

MAX_FACES = 100_000
_LONGEST = 100_000.0


@dataclass(frozen=True)
class Setting:
    key: str
    label: str
    default: float | int
    low: float | int = 0.0001
    high: float | int = _LONGEST
    is_angle: bool = False  # degrees instead of meters

    @property
    def is_count(self) -> bool:
        return isinstance(self.default, int)


def _count(key, label, default, low, high):
    return Setting(key, label, default, low, high)


SHAPES: dict[str, tuple[Setting, ...]] = {
    "box": (Setting("width", "Width", 1.0), Setting("depth", "Depth", 1.0), Setting("height", "Height", 1.0),
            _count("width_segments", "Width segments", 1, 1, 200),
            _count("depth_segments", "Depth segments", 1, 1, 200),
            _count("height_segments", "Height segments", 1, 1, 200)),
    "plane": (Setting("width", "Width", 1.0), Setting("depth", "Depth", 1.0),
              _count("width_segments", "Width segments", 1, 1, 300),
              _count("depth_segments", "Depth segments", 1, 1, 300)),
    "sphere": (Setting("radius", "Radius", 0.5), _count("segments", "Sides", 32, 3, 1024),
               _count("rings", "Rings", 16, 2, 1024)),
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
    "rectangle": (Setting("width", "Width", 1.0), Setting("depth", "Length", 1.0),
                  Setting("corner_radius", "Corner radius", 0.0, 0.0)),
    "circle": (Setting("radius", "Radius", 0.5),),
    "arc": (Setting("radius", "Radius", 0.5), Setting("start", "From (\u00b0)", 0.0, 0.0, 360.0, True),
            Setting("end", "To (\u00b0)", 180.0, 0.0, 360.0, True)),
}
LINE_SHAPES = ("rectangle", "circle", "arc")  # these are lines without polygons, see splines.py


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
    elif kind == "rectangle":
        result["corner_radius"] = min(result["corner_radius"], result["width"] / 2, result["depth"] / 2)
    if _face_count(kind, result) > MAX_FACES:
        raise ValueError(f"That many segments would make more than {MAX_FACES:,} polygons. Use fewer.")
    return result


def _face_count(kind: str, s: Mapping[str, Any]) -> int:
    if kind in LINE_SHAPES:
        return 0
    if kind == "box":
        x, y, z = s["width_segments"], s["depth_segments"], s["height_segments"]
        return 2 * (x * y + y * z + x * z)
    if kind == "plane":
        return s["width_segments"] * s["depth_segments"]
    if kind == "sphere":
        return s["segments"] * s["rings"]
    if kind == "torus":
        return s["major_segments"] * s["minor_segments"]
    if kind == "capsule":
        return s["segments"] * (2 * s["hemisphere_rings"] + 1)
    return s["segments"] * s["height_segments"] + 2


def box_geometry(width, depth, height, x_steps: int, y_steps: int, z_steps: int):
    """A closed box whose sides share their border points."""
    counts, sizes = (x_steps, y_steps, z_steps), (width, depth, height)
    vertices, index_of = [], {}

    def corner(spot):
        if spot not in index_of:
            index_of[spot] = len(vertices)
            vertices.append(tuple(sizes[a] * (spot[a] / counts[a] - 0.5) for a in range(3)))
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
    x, front, z = (1.0, 0.0, 0.0), (0.0, -1.0, 0.0), (0.0, 0.0, 1.0)  # the sides the starting view shows
    if kind in ("box", "plane"):
        sides = (SizeHandle("width", "Width", (s["width"] / 2, 0.0, 0.0), x, 2.0),
                 SizeHandle("depth", "Depth", (0.0, -s["depth"] / 2, 0.0), front, 2.0))
        return sides if kind == "plane" else (*sides, _top(s))
    if kind == "rectangle":
        return (SizeHandle("width", "Width", (s["width"] / 2, 0.0, 0.0), x, 2.0),
                SizeHandle("depth", "Length", (0.0, -s["depth"] / 2, 0.0), front, 2.0),
                SizeHandle("corner_radius", "Corner radius", (s["width"] / 2 - s["corner_radius"], s["depth"] / 2, 0.0),
                           (-1.0, 0.0, 0.0), 1.0))
    if kind == "arc":  # in the middle of the arc
        middle = math.radians(s["start"] + ((s["end"] - s["start"]) % 360.0 or 360.0) / 2.0)
        out = (math.cos(middle), math.sin(middle), 0.0)
        return (SizeHandle("radius", "Radius", (s["radius"] * out[0], s["radius"] * out[1], 0.0), out, 1.0),)
    if kind in ("sphere", "circle"):
        return (SizeHandle("radius", "Radius", (s["radius"], 0.0, 0.0), x, 1.0),)
    if kind == "torus":
        return (SizeHandle("major_radius", "Ring radius", (0.0, -s["major_radius"], 0.0), front, 1.0),
                SizeHandle("minor_radius", "Tube radius", (s["major_radius"], 0.0, s["minor_radius"]), z, 1.0))
    level = -s["height"] / 2 if kind == "cone" else 0.0
    return (SizeHandle("radius", "Radius", (s["radius"], 0.0, level), x, 1.0), _top(s))


def _top(s) -> SizeHandle:
    return SizeHandle("height", "Height", (0.0, 0.0, s["height"] / 2), (0.0, 0.0, 1.0), 1.0)
