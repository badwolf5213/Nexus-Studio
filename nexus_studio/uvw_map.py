# SPDX-License-Identifier: GPL-2.0-or-later
"""UVW Map: laying a picture on a model through a frame, like the 3ds Max modifier of that name.

The frame (its gizmo) is a place, three directions and a size inside the object. It is kept with the
object, so it can be moved again later. X runs along the width of the picture and Y along its height;
a cylinder and a ball stand along Z.
"""

from __future__ import annotations

import copy
import math

import numpy as np

from .smoothing import FaceLayout, face_normals
from .uv_methods import _frame

KINDS = (("planar", "Planar", "Shine the picture straight onto the model, like a projector. Good for floors, walls and signs"),
         ("box", "Box", "Put the picture on all six sides"),
         ("cylindrical", "Cylindrical", "Wrap the picture once around, like a label on a can"),
         ("spherical", "Spherical", "Wrap the picture around a ball"),
         ("face", "Face", "Put the whole picture on every polygon"))
_WAYS = {"X": (1.0, 0.0, 0.0), "Y": (0.0, -1.0, 0.0), "Z": (0.0, 0.0, 1.0)}  # the side a flat picture is seen from
_ROUND = {"X": ((0, 1, 0), (0, 0, 1), (1, 0, 0)), "Y": ((0, 0, 1), (1, 0, 0), (0, 1, 0)),
          "Z": ((1, 0, 0), (0, 1, 0), (0, 0, 1))}
_CAP = math.cos(math.radians(45.0))
_KEYS = {"kind", "center", "axes", "size", "tile", "flip", "cap", "faces", "polygons"}
MOST_TILES = 10_000.0


def problem(frame) -> str | None:
    """What is wrong with a frame, or ``None``."""
    wrong = "The UVW Map settings are invalid"
    if not isinstance(frame, dict) or set(frame) != _KEYS or frame["kind"] not in {kind[0] for kind in KINDS}:
        return wrong
    try:
        place = np.array([frame["center"], *frame["axes"], frame["size"]], dtype=float)
        tile = np.array(frame["tile"], dtype=float)
    except (TypeError, ValueError):
        return wrong
    if place.shape != (5, 3) or tile.shape != (2,) or not np.isfinite(place).all() or not np.isfinite(tile).all():
        return wrong
    if np.abs(place[1:4] @ place[1:4].T - np.eye(3)).max() > 1e-3 or np.linalg.det(place[1:4]) < 0.0:
        return wrong
    if not (place[4] > 0.0).all() or np.abs(place).max() > 1e7:
        return "The size of the UVW Map must be more than zero"
    if not ((tile > 0.0) & (tile <= MOST_TILES)).all():
        return "Tile must be more than zero"
    if (not isinstance(frame["flip"], (list, tuple)) or len(frame["flip"]) != 2
            or any(type(value) is not bool for value in (*frame["flip"], frame["cap"]))
            or type(frame["polygons"]) is not int):
        return wrong
    faces = frame["faces"]
    if faces is not None and (not isinstance(faces, list) or not faces
                              or any(type(index) is not int or not 0 <= index < frame["polygons"] for index in faces)):
        return wrong
    return None


def fits(frame, mesh) -> bool:
    """Whether a kept frame still belongs to the model as it is now."""
    return frame["faces"] is None or frame["polygons"] == len(mesh.faces)


def _corners(mesh, chosen):
    """(points of all corners, first corner of each polygon, corners of each polygon)"""
    counts = np.array([len(mesh.faces[index]) for index in chosen], dtype=np.intp)
    flat = np.array([vertex for index in chosen for vertex in mesh.faces[index]], dtype=np.intp)
    return np.array(mesh.vertices, dtype=float)[flat], np.concatenate(([0], np.cumsum(counts)[:-1])), counts


def _normals(mesh):
    return face_normals(np.array(mesh.vertices, dtype=float), FaceLayout(mesh.faces))


def _way(mesh, chosen):
    """The way the chosen polygons face together, or ``None`` when that says nothing."""
    points, starts, counts = _corners(mesh, chosen)
    origin = np.repeat(points[starts], counts, axis=0)
    after = np.arange(len(points)) + 1
    after[starts + counts - 1] = starts
    total = np.cross(points - origin, points[after] - origin).sum(axis=0)
    length, whole = float(np.linalg.norm(total)), float(np.ptp(points, axis=0).max())
    return total / length if length > 1e-6 * whole * whole else None


def directions(mesh, kind: str, chosen=None, axis: str | None = None) -> list:
    """Three directions for a new frame. Without an axis, a flat picture faces the way the polygons do."""
    if kind not in ("planar", "face"):
        return [list(map(float, row)) for row in _ROUND[axis or "Z"]]
    way = None if axis is None else np.array(_WAYS[axis])
    if way is None and chosen is not None:
        way = _way(mesh, chosen)
    if way is None:
        size = np.ptp(_corners(mesh, chosen or range(len(mesh.faces)))[0], axis=0)
        thin = int(np.argmin(size))
        way = np.array(_WAYS["XYZ"[thin] if size[thin] < 0.5 * np.sort(size)[1] else "Z"])
    right, up = _frame(way)
    return [right.tolist(), up.tolist(), np.cross(right, up).tolist()]


def fitted_to(mesh, axes, chosen=None) -> tuple[list, list]:
    """(center, size) of a frame that just holds the chosen polygons."""
    axes = np.array(axes, dtype=float)
    points = _corners(mesh, chosen or range(len(mesh.faces)))[0] @ axes.T
    low, high = points.min(axis=0), points.max(axis=0)
    size = high - low
    largest = max(float(size.max()), 1e-6)
    size[size < 1e-6 * largest] = 0.01 * largest  # a flat model has no thickness, but the frame needs one
    return (((low + high) / 2.0) @ axes).tolist(), size.tolist()


def new_frame(mesh, kind: str, chosen=None, axis: str | None = None) -> dict:
    axes = directions(mesh, kind, chosen, axis)
    center, size = fitted_to(mesh, axes, chosen)
    return {"kind": kind, "center": center, "axes": axes, "size": size, "tile": [1.0, 1.0], "flip": [False, False],
            "cap": True, "faces": sorted(chosen) if chosen else None, "polygons": len(mesh.faces)}


def _each_face(mesh, chosen, normals) -> np.ndarray:
    """The whole picture on every polygon, upright."""
    made = []
    points = np.array(mesh.vertices, dtype=float)
    for index in chosen:
        right, up = _frame(normals[index]) if np.linalg.norm(normals[index]) > 0.5 else _frame((0.0, 0.0, 1.0))
        own = points[list(mesh.faces[index])]
        seen = np.column_stack((own @ right, own @ up))
        size = np.ptp(seen, axis=0)
        seen = (seen - seen.min(axis=0)) / np.where(size > 1e-12, size, 1.0)
        if len(own) == 4:
            first = int(np.argmin(np.round(seen.sum(axis=1), 9)))
            seen = np.roll([(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)], first, axis=0)
        made.append(seen)
    return np.concatenate(made)


def _around(spot, middle, starts, counts):
    """How far around each corner lies: 0 to 1, from the back over the left, front and right."""
    def share(points):
        return 0.5 + np.arctan2(points[:, 0], -points[:, 1]) / (2.0 * math.pi)

    u, center = share(spot), np.repeat(share(middle), counts)
    u = u + np.round(center - u)  # a polygon across the seam stays in one piece
    pole = np.hypot(spot[:, 0], spot[:, 1]) < 1e-9
    if pole.any():  # the tip of a ball belongs to every direction: take the one of its own polygon
        others = np.add.reduceat(np.where(pole, 0.0, u), starts) / np.maximum(np.add.reduceat(~pole, starts, dtype=int), 1)
        u = np.where(pole, np.repeat(others, counts), u)
    return u


def coordinates(mesh, frame, chosen) -> list:
    """The UV corners of the chosen polygons, in that order."""
    points, starts, counts = _corners(mesh, chosen)
    axes = np.array(frame["axes"], dtype=float)
    kind, normals = frame["kind"], _normals(mesh)
    if kind == "face":
        uv = _each_face(mesh, chosen, normals)
    else:
        spot = (points - np.array(frame["center"])) @ axes.T / np.array(frame["size"])
        facing = np.repeat(np.round(normals[list(chosen)] @ axes.T, 6), counts, axis=0)
        flat = np.column_stack((spot[:, 0], spot[:, 1])) + 0.5
        if kind == "planar":
            uv = flat
        elif kind == "box":
            side = np.argmax(np.abs(facing), axis=1)
            rows = np.arange(len(spot))
            across, high = np.array((1, 0, 0))[side], np.array((2, 2, 1))[side]
            uv = np.column_stack((spot[rows, across], spot[rows, high])) + 0.5
            mirrored = (facing[rows, side] > 0.0) == (side == 1)  # left runs to right on every side, seen from outside
            uv[mirrored, 0] = 1.0 - uv[mirrored, 0]
        else:
            middle = np.add.reduceat(spot, starts, axis=0) / counts[:, None]
            u = _around(spot, middle, starts, counts)
            if kind == "cylindrical":
                uv = np.column_stack((u, spot[:, 2] + 0.5))
                if frame["cap"]:
                    ends = np.abs(facing[:, 2]) > _CAP
                    below = facing[:, 2] < 0.0
                    uv[ends] = np.column_stack((np.where(below, 1.0 - flat[:, 0], flat[:, 0]), flat[:, 1]))[ends]
            else:
                away = np.maximum(np.linalg.norm(spot, axis=1), 1e-12)
                uv = np.column_stack((u, 0.5 + np.arcsin(np.clip(spot[:, 2] / away, -1.0, 1.0)) / math.pi))
    for column in (0, 1):
        if frame["flip"][column]:
            uv[:, column] = 1.0 - uv[:, column]
    corners = list(map(tuple, (uv * np.array(frame["tile"], dtype=float)).tolist()))
    return [corners[start:start + count] for start, count in zip(starts.tolist(), counts.tolist())]


def mapped(mesh, frame) -> list:
    """The UV corners of every polygon, with the frame laid on its own ones."""
    count = len(mesh.faces)
    if frame["faces"] is None:
        return coordinates(mesh, frame, range(count))
    now = mesh.uv_maps.get(mesh.active_uv_map)
    if now is None:
        now = coordinates(mesh, new_frame(mesh, "box"), range(count))
    made = [list(map(tuple, face)) for face in now]
    for index, corners in zip(frame["faces"], coordinates(mesh, frame, frame["faces"])):
        made[index] = corners
    return made


def apply(scene, object_id: str, frame) -> str:
    """Lay the picture through this frame and keep the frame. Returns the name of the UV map."""
    from .scene import SceneError
    from .uv_layouts import MAP_NAME, _model, set_layout
    obj = _model(scene, object_id)
    wrong = problem(frame) or (None if fits(frame, obj.mesh) else "The model has changed since this frame was made")
    if wrong:
        raise SceneError(wrong)
    name = obj.mesh.active_uv_map or MAP_NAME
    set_layout(scene, object_id, name, mapped(obj.mesh, frame))
    obj.uvw_map = copy.deepcopy(frame)
    return name
