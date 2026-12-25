# SPDX-License-Identifier: GPL-2.0-or-later
"""The Bend, Twist, Taper, Stretch and Noise modifiers of 3ds Max: their math, settings and handle places.

Each works in a frame of its own: ``center`` is a spot in the object's space, ``axis`` says which of
the frame's directions the modifier runs along, and ``turn`` holds these directions as rows. ``turn``
only differs from the object's own X, Y and Z after somebody turned the pivot. Inside this module a
spot is (u, v, w) from the center: w runs along the axis, and u and v across it.
"""

from __future__ import annotations

from dataclasses import replace
import math
import uuid

import numpy as np

from .noise import bumps, start_scale

MOST = 100_000.0
MAX_ANGLE = 3600.0
LEAST = 1e-6  # a model shorter than this along the axis cannot be changed, in meters
THIN = 0.001  # Taper stops here, because polygons squeezed into one point have no direction
NAMES = {"bend": "Bend", "twist": "Twist", "taper": "Taper", "stretch": "Stretch", "noise": "Noise"}
_FRAME = {"axis": "Z", "center": [0.0, 0.0, 0.0], "turn": [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]],
          "limit": False, "upper": 0.0, "lower": 0.0}
DEFAULTS = {
    "bend": {"angle": 0.0, "direction": 0.0, **_FRAME},
    "twist": {"angle": 0.0, "bias": 0.0, **_FRAME},
    "taper": {"amount": 0.0, "curve": 0.0, "effect": "both", "symmetry": False, **_FRAME},
    "stretch": {"stretch": 0.0, "amplify": 0.0, **_FRAME},
    # always along X, Y and Z, so it has no use for axis and limits
    "noise": {"strength_x": 0.0, "strength_y": 0.0, "strength_z": 0.0, "scale": 1.0, "seed": 0, "fractal": False,
              "roughness": 0.0, "iterations": 6, **_FRAME},
}
RANGES = {"angle": (-MAX_ANGLE, MAX_ANGLE), "direction": (-MAX_ANGLE, MAX_ANGLE), "bias": (-100.0, 100.0),
          "amount": (-10.0, 10.0), "curve": (-10.0, 10.0), "stretch": (-10.0, 10.0), "amplify": (-10.0, 10.0),
          "upper": (0.0, MOST), "lower": (-MOST, 0.0),
          "strength_x": (-MOST, MOST), "strength_y": (-MOST, MOST), "strength_z": (-MOST, MOST), "scale": (LEAST, MOST),
          "seed": (0, 999_999), "roughness": (0.0, 1.0), "iterations": (1, 10)}
MAIN = {"bend": "angle", "twist": "angle", "taper": "amount", "stretch": "stretch", "noise": "strength_z"}
STRENGTHS = ("strength_x", "strength_y", "strength_z")
COUNTS = ("seed", "iterations")
EFFECTS = ("both", "first", "second")
_ORDER = {"X": (1, 2, 0), "Y": (2, 0, 1), "Z": (0, 1, 2)}  # which directions are u, v and w


def across_names(axis: str) -> tuple[str, str]:
    """The names of the two directions across an axis, in the order of ``effect``."""
    return tuple("XYZ"[index] for index in _ORDER[axis][:2])


def settings_problem(kind: str, values) -> str | None:
    """Why these settings cannot be used, or ``None``."""
    def number(value):
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)

    def spot(value):
        return isinstance(value, (list, tuple)) and len(value) == 3 and all(map(number, value))

    for name, (low, high) in RANGES.items():
        if name in values and not (number(values[name]) and low <= values[name] <= high):
            label = {"upper": "Upper Limit", "lower": "Lower Limit"}.get(name, name.replace("_", " ").title())
            return f"{NAMES[kind]}: {label} must be from {low:,.0f} to {high:,.0f}"
    if any(name in values and type(values[name]) is not int for name in COUNTS):
        return "Noise: Seed and Iterations must be whole numbers"
    if values["axis"] not in _ORDER:
        return f"The {NAMES[kind]} axis must be X, Y or Z"
    if not spot(values["center"]) or max(map(abs, values["center"])) > MOST * 100.0:
        return f"The {NAMES[kind]} center needs three numbers"
    turn = values["turn"]
    if (not isinstance(turn, (list, tuple)) or len(turn) != 3 or not all(map(spot, turn))
            or np.abs(np.array(turn) @ np.array(turn).T - np.eye(3)).max() > 1e-6):
        return f"The {NAMES[kind]} directions must stand square to each other"
    if any(type(values[name]) is not bool for name in ("limit", "symmetry", "fractal") if name in values):
        return "Limit Effect, Symmetry and Fractal must be on or off"
    if values.get("effect", "both") not in EFFECTS:
        return "The Taper effect must be both, first or second"
    return None


def _frame(settings) -> np.ndarray:
    """The directions u, v and w as rows."""
    return np.array(settings["turn"], dtype=float)[list(_ORDER[settings["axis"]])]


def _inside(points, settings) -> np.ndarray:
    points = np.asarray(points, dtype=float).reshape(-1, 3)
    return (points - np.array(settings["center"], dtype=float)) @ _frame(settings).T


def _outside(spots, settings) -> np.ndarray:
    return np.asarray(spots, dtype=float) @ _frame(settings) + np.array(settings["center"], dtype=float)


def _bounds(points, settings):
    """The lowest and highest (u, v, w) of some points."""
    spots = _inside(points, settings)
    return spots.min(axis=0), spots.max(axis=0)


def _reach(settings, low: float, high: float) -> tuple[float, float]:
    """The stretch of w that is changed. What lies past it only follows."""
    if settings["limit"] and settings["upper"] - settings["lower"] > LEAST:
        return settings["lower"], settings["upper"]
    return low, high


def _changed(kind: str, settings, spots, low: float, high: float) -> np.ndarray:
    """Move (u, v, w) spots of a model that runs from ``low`` to ``high`` along the axis."""
    if kind == "noise":
        return bumps(spots, settings)
    start, end = _reach(settings, low, high)
    size = end - start
    if size < LEAST or not len(spots):
        return np.array(spots, dtype=float)
    u, v, w = np.array(spots, dtype=float).T
    held = np.clip(w, start, end)
    if kind == "bend":
        total = math.radians(settings["angle"])
        if abs(total) < 1e-7:
            return np.array(spots, dtype=float)
        way = math.radians(settings["direction"])
        near, side = u * math.cos(way) + v * math.sin(way), v * math.cos(way) - u * math.sin(way)
        radius, turn = size / total, held * total / size
        cos, sin = np.cos(turn), np.sin(turn)
        # 1 - cos loses its digits for small angles
        near, w = (2.0 * radius * np.sin(turn / 2.0) ** 2 + near * cos + (w - held) * sin,
                   radius * sin - near * sin + (w - held) * cos)
        u, v = near * math.cos(way) - side * math.sin(way), near * math.sin(way) + side * math.cos(way)
    elif kind == "twist":
        part = held / size
        if settings["bias"]:
            power = 1.0 + abs(settings["bias"]) / 25.0
            power = power if settings["bias"] > 0.0 else 1.0 / power
            # each side of the center is spread by itself, so its end keeps the angle it had
            most = np.where(part >= 0.0, max(end, LEAST), max(-start, LEAST)) / size
            part = np.sign(part) * most * (np.abs(part) / most) ** power
        turn = math.radians(settings["angle"]) * part
        u, v = u * np.cos(turn) - v * np.sin(turn), u * np.sin(turn) + v * np.cos(turn)
    elif kind == "taper":
        part = np.abs(held / size) if settings["symmetry"] else held / size
        factor = np.maximum(THIN, 1.0 + part * settings["amount"] + settings["curve"] * part * (1.0 - part))
        u = u if settings["effect"] == "second" else u * factor
        v = v if settings["effect"] == "first" else v * factor
    else:
        amount, amplify = settings["stretch"], settings["amplify"]
        amplify = amplify + 1.0 if amplify >= 0.0 else 1.0 / (1.0 - amplify)
        if amount >= 0.0:
            along, middle = 1.0 + amount, 1.0 / (1.0 + amplify * amount)
        else:
            along, middle = 1.0 / (1.0 - amount), 1.0 - amplify * amount
        part = (held - start) / size
        factor = 1.0 - 4.0 * (1.0 - middle) * part * (1.0 - part)  # the ends keep their width
        u, v, w = u * factor, v * factor, held * along + (w - held)
    return np.column_stack([u, v, w])


def deformed(vertices, kind: str, settings) -> list[tuple[float, float, float]]:
    """The points of a model after one of these modifiers."""
    if not len(vertices):
        return list(vertices)
    spots = _inside(vertices, settings)
    low, high = float(spots[:, 2].min()), float(spots[:, 2].max())
    start, end = _reach(settings, low, high)
    still = {"bend": ("angle",), "twist": ("angle",), "taper": ("amount", "curve"), "stretch": ("stretch",),
             "noise": STRENGTHS}[kind]
    if kind != "noise" and end - start < LEAST or not any(settings[name] for name in still):
        return list(vertices)  # exactly as it was
    return list(map(tuple, _outside(_changed(kind, settings, spots, low, high), settings).tolist()))


def moved(settings, shift) -> dict:
    """The settings after the pivot moved, turned or was scaled evenly."""
    matrix = np.asarray(shift, dtype=float)
    size = float(np.cbrt(abs(np.linalg.det(matrix[:3, :3]))))
    turn = np.array(settings["turn"], dtype=float) @ matrix[:3, :3].T / size
    turn = np.where(np.abs(turn) < 1e-15, 0.0, turn)
    result = {**settings, "turn": turn.tolist(),
              "center": (matrix[:3, :3] @ np.array(settings["center"], dtype=float) + matrix[:3, 3]).tolist()}
    if abs(size - 1.0) > 1e-12:
        result.update({name: settings[name] * size for name in ("upper", "lower", "scale", *STRENGTHS) if name in settings})
    return result


# -- in the scene ----------------------------------------------------------

def find(obj, kind: str | None = None, modifier_id: str | None = None) -> dict | None:
    """The chosen modifier, or the last one of this kind."""
    return next((item for item in reversed(obj.modifiers) if item["type"] in DEFAULTS
                 and kind in (None, item["type"]) and modifier_id in (None, item["id"])), None)


def points_before(obj, modifier_id: str | None = None) -> np.ndarray:
    """The points that reach a modifier, or that leave the last one."""
    index = next((number for number, item in enumerate(obj.modifiers) if item["id"] == modifier_id), len(obj.modifiers))
    return np.array(replace(obj, modifiers=obj.modifiers[:index]).shown_mesh().vertices, dtype=float).reshape(-1, 3)


def rows(obj, item) -> int:
    """How many levels of points a model has along the axis. Few of them cannot show a smooth curve."""
    along = np.sort(_inside(points_before(obj, item["id"]), item["parameters"])[:, 2])
    return 0 if not len(along) else 1 + int((np.diff(along) > max(LEAST, 1e-4 * (along[-1] - along[0]))).sum())


def _placed(points, settings, align: str) -> list[float]:
    """The middle of a model, at one end of the axis or halfway."""
    low, high = _bounds(points, {**settings, "center": [0.0, 0.0, 0.0]})
    spot = (low + high) / 2.0
    spot[2] = {"min": low[2], "center": spot[2], "max": high[2]}[align]
    return (spot @ _frame(settings)).tolist()


def refusal(obj, name: str) -> str | None:
    """Why a modifier that moves points cannot be put on this object, or ``None``."""
    from .line_models import is_flat
    if obj.group:
        return f"Open the group and select an object in it first. {name} works on one object"
    if is_flat(obj):
        return f"{obj.name} is a line and has no surface yet. Use Extrude, Lathe, Sweep or Loft on it first"
    if obj.skin_binding is not None or obj.unresolved_skin is not None or obj.collada_skin_controller is not None:
        return f"{obj.name} is attached to a skeleton, so {name} cannot change its form"
    if obj.cloth_settings is not None:
        return f"{obj.name} is cloth. Use {name} before turning an object into cloth"
    return None


def deform_object(scene, object_id: str, kind: str, modifier_id: str | None = None, new: bool = False,
                  align: str | None = None, **settings) -> str:
    """Add one of these modifiers, or change one. Returns its ID.

    Without ``modifier_id`` the last one of this kind is changed. ``align`` puts the center at the
    ``min`` or ``max`` end of the axis or in its ``center``.
    """
    from .scene import SceneError
    obj = scene._object(object_id)
    if kind not in DEFAULTS:
        raise SceneError("Choose bend, twist, taper, stretch or noise")
    name = NAMES[kind]
    reason = refusal(obj, name)
    if reason:
        raise SceneError(reason)
    if align not in (None, "min", "center", "max"):
        raise SceneError("Put the center at min, center or max")
    unknown = set(settings) - (set(DEFAULTS[kind]) - {"turn"})
    if unknown:
        raise SceneError(f"{name} has no setting called {sorted(unknown)[0]}")
    if modifier_id is not None and find(obj, kind, modifier_id) is None:
        raise SceneError(f"{obj.name} no longer has that {name}")
    old = None if new else find(obj, kind, modifier_id)
    settings = {key: value for key, value in settings.items() if value is not None}
    values = {**DEFAULTS[kind], **(old["parameters"] if old else {}), **settings}
    points = points_before(obj, old["id"] if old else None)
    if not len(points):
        raise SceneError(f"{obj.name} has no points to change")
    if "axis" in settings:
        if values["axis"] not in _ORDER:
            raise SceneError(f"The {name} axis must be X, Y or Z")
        values["turn"] = [list(row) for row in _FRAME["turn"]]  # what the user means is the object's own direction
    elif old is None and kind == "noise":
        if "scale" not in settings:
            values["scale"] = start_scale(float(np.ptp(points, axis=0).max()))
    elif old is None:  # upright, or along the longest side of something flat
        spread = np.ptp(points, axis=0)
        if spread[2] < LEAST:
            values["axis"] = "XYZ"[int(np.argmax(spread))]
            if values["axis"] == "X" and "direction" in values and "direction" not in settings:
                values["direction"] = 90.0  # out of the sheet instead of along it
    if "center" not in settings and (old is None or align or "axis" in settings):
        values["center"] = _placed(points, values, align or ("center" if kind == "noise" else "min"))
    wrong = settings_problem(kind, values)
    if wrong:
        raise SceneError(wrong)
    if values["limit"] and values["upper"] - values["lower"] <= LEAST and (
            "limit" in settings or "axis" in settings) and not {"upper", "lower"} & set(settings):
        low, high = _bounds(points, values)  # start with all of the model, so the ends can be pulled in
        values["upper"], values["lower"] = max(0.0, float(high[2])), min(0.0, float(low[2]))
    item = {"id": old["id"] if old else str(uuid.uuid4()), "name": old["name"] if old else name, "type": kind,
            "enabled": True, "parameters": values}
    scene.set_object_modifiers(object_id, [item if part is old else part for part in obj.modifiers]
                               if old else [*obj.modifiers, item])
    return item["id"]


# -- handles ---------------------------------------------------------------

class Gizmo:
    """Where the handles and the outline of one modifier are, in the space of the object."""

    def __init__(self, points, kind: str, settings):
        self.kind, self.settings = kind, dict(settings)
        # The box around the model without the center, which can move while the box stays.
        self.low, self.high = _bounds(points, {**settings, "center": [0.0, 0.0, 0.0]})

    def _box(self, settings):
        at = _frame(settings) @ np.array(settings["center"], dtype=float)
        return self.low - at, self.high - at

    def center(self, along: float) -> list[float]:
        """The center after it moved along the axis, but not past the ends of the model."""
        low, high = self._box(self.settings)
        along = min(max(0.0, float(high[2])), max(min(0.0, float(low[2])), along))
        return (np.array(self.settings["center"], dtype=float) + along * _frame(self.settings)[2]).tolist()

    def names(self) -> list[str]:
        """The settings that have a handle now."""
        if self.kind == "noise":
            return [*STRENGTHS, "scale"]
        if self.high[2] - self.low[2] < LEAST:
            return []
        found = {"bend": ["angle", "direction"], "twist": ["angle"], "taper": ["amount", "curve"],
                 "stretch": ["stretch", "amplify"] if self.settings.get("stretch") else ["stretch"]}[self.kind]
        return ["center", *found, *(("upper", "lower") if self.settings["limit"] else ())]

    def spot(self, name: str, value: float | None = None) -> tuple[float, float, float]:
        """The place of a handle, also for another value than the present one."""
        settings = dict(self.settings)
        if name == "center":
            return tuple(self.center(value or 0.0))
        if value is not None:
            settings[name] = value
        low, high = self._box(settings)
        if self.kind == "noise":  # an arrow's length out of each side, and Scale along a slanted line from the middle
            out = (low + high) / 2.0
            if name == "scale":
                out += settings["scale"] * np.array([math.sqrt(0.5), -math.sqrt(0.5), 0.0])
            else:
                index = STRENGTHS.index(name)
                out[index] = high[index] + settings[name]
            return tuple(_outside([out.tolist()], settings)[0].tolist())
        start, end = _reach(settings, float(low[2]), float(high[2]))
        far = end if abs(end) >= abs(start) - 1e-9 else start  # the end that moves most
        middle = (low + high) / 2.0
        wide = max(float(np.max(high[:2] - low[:2])) / 2.0, 0.08 * float(high[2] - low[2]))
        out = [float(middle[0]), float(middle[1]), far]
        if name == "direction":
            way = math.radians(settings["direction"])
            return tuple(_outside([[1.6 * wide * math.cos(way), 1.6 * wide * math.sin(way), 0.0]], settings)[0].tolist())
        if name == "angle":
            if self.kind == "twist":
                out[0] += 1.35 * wide
        elif name in ("amount", "curve", "amplify"):
            side = 1 if settings.get("effect") == "second" else 0
            out[side] = float(high[side]) if high[side] > 0.05 * wide else wide
            if name != "amount":
                out[2] = far / 2.0 if name == "curve" else (start + end) / 2.0
        elif name in ("upper", "lower"):
            out[0], out[2] = float(low[0]) - 0.35 * wide, settings[name]
        return tuple(_outside(_changed(self.kind, settings, [out], float(low[2]), float(high[2])), settings)[0].tolist())

    def outline(self) -> list[np.ndarray]:
        """Lines that show the box around the model the way the modifier bends it, like the gizmo of 3ds Max."""
        low, high = self._box(self.settings)
        ends = float(low[2]), float(high[2])
        if ends[1] - ends[0] < LEAST or self.kind == "noise":
            return []
        corners = [(low[0], low[1]), (high[0], low[1]), (high[0], high[1]), (low[0], high[1])]
        lines = [[(u, v, w) for w in np.linspace(*ends, 25)] for u, v in corners]
        levels = {*ends}
        if self.settings["limit"]:
            levels |= {min(ends[1], max(ends[0], self.settings[name])) for name in ("upper", "lower")}
        for level in sorted(levels):
            lines.append([(u, v, level) for u, v in (*corners, corners[0])])
        return [_outside(_changed(self.kind, self.settings, line, *ends), self.settings) for line in lines]
