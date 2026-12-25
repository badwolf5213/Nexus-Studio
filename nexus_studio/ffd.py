# SPDX-License-Identifier: GPL-2.0-or-later
"""The FFD modifier of 3ds Max (Free Form Deformation): a cage of control points that bends a model along.

The cage is a box with a ``center``, half sizes (``half``) and directions of its own (the rows of
``turn``). ``offsets`` says how far each control point was moved, along those directions. A control
point has a number for every direction; the one for the third direction counts fastest.
"""

from __future__ import annotations

import math
import uuid

import numpy as np

SIZES = (2, 3, 4)
NAMES = {size: f"FFD {size}x{size}x{size}" for size in SIZES}
MOST = 1e7
_TURN = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
DEFAULTS = {"ffd": {"size": 2, "center": [0.0, 0.0, 0.0], "half": [1.0, 1.0, 1.0], "turn": _TURN,
                    "offsets": [[0.0, 0.0, 0.0]] * 8, "outside": False}}


def settings_problem(values) -> str | None:
    """Why these settings cannot be used, or ``None``."""
    def spot(value):
        return (isinstance(value, (list, tuple)) and len(value) == 3
                and all(isinstance(part, (int, float)) and not isinstance(part, bool) and math.isfinite(part)
                        and abs(part) <= MOST for part in value))

    size, turn, offsets = values["size"], values["turn"], values["offsets"]
    if type(size) is not int or size not in SIZES:
        return "FFD can have 2, 3 or 4 control points along each side"
    if not spot(values["center"]) or not spot(values["half"]) or min(values["half"]) <= 0.0:
        return "The FFD box needs a center and sizes above zero"
    if (not isinstance(turn, (list, tuple)) or len(turn) != 3 or not all(map(spot, turn))
            or np.abs(np.array(turn) @ np.array(turn).T - np.eye(3)).max() > 1e-6):
        return "The FFD directions must stand square to each other"
    if not isinstance(offsets, (list, tuple)) or len(offsets) != size ** 3 or not all(map(spot, offsets)):
        return f"FFD needs {size ** 3} control points"
    if type(values["outside"]) is not bool:
        return "Moving points outside the box must be on or off"
    return None


def control_points(settings) -> np.ndarray:
    """Where the control points are now, in the space of the object."""
    size = settings["size"]
    steps = np.linspace(-1.0, 1.0, size)
    grid = np.stack(np.meshgrid(steps, steps, steps, indexing="ij"), axis=-1).reshape(-1, 3)
    spots = grid * np.array(settings["half"], dtype=float) + np.array(settings["offsets"], dtype=float)
    return spots @ np.array(settings["turn"], dtype=float) + np.array(settings["center"], dtype=float)


def cage(size: int) -> list[tuple[int, int]]:
    """The lines between neighboring control points."""
    number = lambda i, j, k: (i * size + j) * size + k
    return [(number(i, j, k), number(i + a, j + b, k + c))
            for i in range(size) for j in range(size) for k in range(size)
            for a, b, c in ((1, 0, 0), (0, 1, 0), (0, 0, 1)) if max(i + a, j + b, k + c) < size]


def _shares(along: np.ndarray, size: int) -> np.ndarray:
    """How much each control point along one side counts (Bernstein polynomials)."""
    degree = size - 1
    return np.stack([math.comb(degree, step) * along ** step * (1.0 - along) ** (degree - step)
                     for step in range(size)], axis=1)


def formed(vertices, settings) -> list[tuple[float, float, float]]:
    """The points of a model after FFD."""
    offsets = np.array(settings["offsets"], dtype=float)
    if not len(vertices) or not offsets.any():
        return list(vertices)  # exactly as it was
    points, turn = np.asarray(vertices, dtype=float).reshape(-1, 3), np.array(settings["turn"], dtype=float)
    inside = (points - np.array(settings["center"], dtype=float)) @ turn.T
    along = (inside / np.array(settings["half"], dtype=float) + 1.0) / 2.0
    moving = np.ones(len(points), dtype=bool)
    if not settings["outside"]:
        moving = ((along > -1e-6) & (along < 1.0 + 1e-6)).all(axis=1)
        along = np.clip(along, 0.0, 1.0)
    size, result = settings["size"], points.copy()
    one, two, three = (_shares(along[moving, axis], size) for axis in range(3))
    share = np.einsum("pi,pj,pk->pijk", one, two, three).reshape(-1, size ** 3)
    result[moving] += share @ offsets @ turn
    return list(map(tuple, result.tolist()))


def moved(settings, shift) -> dict:
    """The settings after the pivot moved, turned or was scaled evenly."""
    matrix = np.asarray(shift, dtype=float)
    size = float(np.cbrt(abs(np.linalg.det(matrix[:3, :3]))))
    turn = np.array(settings["turn"], dtype=float) @ matrix[:3, :3].T / size
    return {**settings, "turn": np.where(np.abs(turn) < 1e-15, 0.0, turn).tolist(),
            "center": (matrix[:3, :3] @ np.array(settings["center"], dtype=float) + matrix[:3, 3]).tolist(),
            "half": (np.array(settings["half"], dtype=float) * size).tolist(),
            "offsets": (np.array(settings["offsets"], dtype=float) * size).tolist()}


def fitted(points, size: int, turn=None) -> dict:
    """A cage that has not been changed yet, around some points."""
    turn = np.array(_TURN if turn is None else turn, dtype=float)
    spots = np.asarray(points, dtype=float).reshape(-1, 3) @ turn.T
    low, high = spots.min(axis=0), spots.max(axis=0)
    half = (high - low) / 2.0
    half = np.maximum(half, max(1e-4, 0.05 * float(half.max())))  # something flat gets a thin cage around it
    return {"size": size, "center": ((low + high) / 2.0 @ turn).tolist(), "half": half.tolist(), "turn": turn.tolist(),
            "offsets": [[0.0, 0.0, 0.0] for _point in range(size ** 3)], "outside": False}


# -- in the scene ----------------------------------------------------------

def find(obj, modifier_id: str | None = None, size: int | None = None) -> dict | None:
    """The chosen FFD, or the last one."""
    return next((item for item in reversed(obj.modifiers) if item["type"] == "ffd" and modifier_id in (None, item["id"])
                 and size in (None, item["parameters"]["size"])), None)


def ffd_object(scene, object_id: str, size: int | None = None, modifier_id: str | None = None, new: bool = False,
               offsets=None, reset: bool = False, outside: bool | None = None, enabled: bool = True) -> str:
    """Add FFD, or change one. Returns its ID.

    Without ``modifier_id`` the last one is changed. ``offsets`` moves control points: {number: how far
    it is from its place in the box}. Another ``size`` and ``reset`` start again with a box that fits.
    """
    from .deforms import points_before, refusal
    from .scene import SceneError
    obj = scene._object(object_id)
    wrong = refusal(obj, "FFD")
    if wrong:
        raise SceneError(wrong)
    if modifier_id is not None and find(obj, modifier_id) is None:
        raise SceneError(f"{obj.name} no longer has that FFD")
    if size is not None and (type(size) is not int or size not in SIZES):
        raise SceneError("FFD can have 2, 3 or 4 control points along each side")
    old = None if new else find(obj, modifier_id)
    if old is None:
        points = points_before(obj)
        if not len(points):
            raise SceneError(f"{obj.name} has no points to change")
        values = fitted(points, size or 2)
    else:
        values = dict(old["parameters"])
        if reset or size not in (None, values["size"]):
            values = {**fitted(points_before(obj, old["id"]), size or values["size"], values["turn"]),
                      "outside": values["outside"]}
    if offsets is not None:
        found = [list(spot) for spot in values["offsets"]]
        if not hasattr(offsets, "items"):
            raise SceneError("Control points need a number and a place")
        for number, spot in offsets.items():
            number = int(number) if isinstance(number, str) and number.isdecimal() else number
            if type(number) is not int or not 0 <= number < len(found):
                raise SceneError("This FFD has no such control point")
            found[number] = list(spot) if isinstance(spot, (list, tuple)) else spot
        values["offsets"] = found
    if outside is not None:
        values["outside"] = outside
    wrong = settings_problem(values)
    if wrong:
        raise SceneError(wrong)
    named = old is not None and old["name"] not in NAMES.values()
    item = {"id": old["id"] if old else str(uuid.uuid4()), "name": old["name"] if named else NAMES[values["size"]],
            "type": "ffd", "enabled": bool(enabled), "parameters": values}
    scene.set_object_modifiers(object_id, [item if part is old else part for part in obj.modifiers]
                               if old else [*obj.modifiers, item])
    return item["id"]
