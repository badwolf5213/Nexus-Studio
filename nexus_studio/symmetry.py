# SPDX-License-Identifier: GPL-2.0-or-later
"""The Symmetry modifier of 3ds Max: keep one half of a model and show its mirror image as the other.

The mirror stands at ``center``, square to the direction ``axis`` of ``turn``, whose rows only
differ from the object's own X, Y and Z after somebody turned the pivot. The side the direction
points to is kept, or the other one with ``flip``.
"""

from __future__ import annotations

from dataclasses import replace
import math
from operator import is_
import uuid

import numpy as np

MOST = 100_000.0
LEAST = 1e-9
DEFAULTS = {"symmetry": {
    "axis": "X", "flip": False, "slice": True, "weld": True, "threshold": 0.001,
    "center": [0.0, 0.0, 0.0], "turn": [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]}}


def settings_problem(values) -> str | None:
    """Why these settings cannot be used, or ``None``."""
    def number(value):
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)

    def spot(value):
        return isinstance(value, (list, tuple)) and len(value) == 3 and all(map(number, value))

    if values["axis"] not in ("X", "Y", "Z"):
        return "The Symmetry axis must be X, Y or Z"
    if any(type(values[name]) is not bool for name in ("flip", "slice", "weld")):
        return "Flip, Slice Along Mirror and Weld Seam must be on or off"
    if not number(values["threshold"]) or not 0.0 <= values["threshold"] <= MOST:
        return "The Symmetry threshold cannot be below zero"
    if not spot(values["center"]) or max(map(abs, values["center"])) > MOST * 100.0:
        return "The Symmetry mirror needs three numbers for its place"
    turn = values["turn"]
    if (not isinstance(turn, (list, tuple)) or len(turn) != 3 or not all(map(spot, turn))
            or np.abs(np.array(turn) @ np.array(turn).T - np.eye(3)).max() > 1e-6):
        return "The Symmetry directions must stand square to each other"
    return None


def normal(settings) -> np.ndarray:
    """The direction the mirror moves in. It points to the kept side, unless Flip is on."""
    return np.array(settings["turn"]["XYZ".index(settings["axis"])], dtype=float)


def heights(points, settings) -> np.ndarray:
    """How far points are from the mirror. The kept side is above zero."""
    points = np.asarray(points, dtype=float).reshape(-1, 3)
    found = (points - np.array(settings["center"], dtype=float)) @ normal(settings)
    if settings["flip"]:
        found = -found
    size = float(np.ptp(points, axis=0).max()) if len(points) else 0.0
    return np.where(np.abs(found) <= max(LEAST, 1e-9 * size), 0.0, found)


def _reflected(points, high, settings) -> np.ndarray:
    side = -1.0 if settings["flip"] else 1.0
    return points - 2.0 * high[:, None] * side * normal(settings)


def _pieces(face, high, points, way) -> list[list]:
    """The parts of one polygon on the kept side. A corner is its position in the polygon, or
    (position, next position, share) where the mirror cuts a side."""
    ring = []  # (corner, height, place)
    count = len(face)
    for here in range(count):
        after = (here + 1) % count
        a, b = high[face[here]], high[face[after]]
        ring.append((here, a, points[face[here]]))
        if a * b < 0.0:
            share = a / (a - b)
            ring.append(((here, after, share), 0.0, points[face[here]] * (1.0 - share) + points[face[after]] * share))
    first = next(index for index, item in enumerate(ring) if item[1] < 0.0)
    ring = ring[first:] + ring[:first]
    spots = points[list(face)]
    across = np.cross(way, np.cross(spots, np.roll(spots, -1, axis=0)).sum(axis=0))  # along the cut
    runs, run = [], []
    for item in ring[1:] + ring[:1]:  # ends with a point of the other side
        if item[1] >= 0.0:
            run.append((item[0], item[1], float(item[2] @ across)))
            continue
        # Sides that lie on the mirror belong to the kept part only when it is above them.
        while len(run) > 1 and run[0][1] == run[1][1] == 0.0 and run[1][2] <= run[0][2]:
            run.pop(0)
        while len(run) > 1 and run[-1][1] == run[-2][1] == 0.0 and run[-1][2] <= run[-2][2]:
            run.pop()
        if len(run) > 1:
            runs.append(run)
        run = []
    if len(runs) < 2:
        return [[item[0] for item in run] for run in runs]
    # A polygon that dips below the mirror more than once: each end joins the next start along the cut.
    ends = sorted([(run[-1][2], 0, index) for index, run in enumerate(runs)]
                  + [(run[0][2], 1, index) for index, run in enumerate(runs)])
    if [kind for _place, kind, _index in ends] != [0, 1] * len(runs):
        return [[item[0] for run in runs for item in run]]
    following = {ends[number][2]: ends[number + 1][2] for number in range(0, len(ends), 2)}
    result = []
    while following:
        index, corners = next(iter(following)), []
        while index in following:
            corners += [item[0] for item in runs[index]]
            index = following.pop(index)
        result.append(corners)
    return result


def symmetrical(mesh, settings):
    """The kept half of a mesh together with its mirror image, as a new mesh.

    When nothing is on the kept side the mesh stays as it is, so a model never disappears.
    """
    from .scene import MeshData
    points = np.array(mesh.vertices, dtype=float).reshape(-1, 3)
    high = heights(points, settings)
    way = normal(settings) * (-1.0 if settings["flip"] else 1.0)
    if not len(points) or high.max() <= 0.0:
        return MeshData.from_dict(mesh.to_dict())
    zone = settings["threshold"] if settings["weld"] else 0.0
    if zone >= high.max():  # everything would shrink onto the mirror
        zone = 0.0
    faces, sources, corners = [], [], []  # corners: where the texture of each corner comes from, or None for all
    if settings["slice"] and high.min() < 0.0:
        added, cuts, spots = [], {}, points
        signs = high.tolist()
        for number, face in enumerate(mesh.faces):
            sides = [signs[index] for index in face]
            if min(sides) >= 0.0:
                faces.append(tuple(face))
                sources.append(number)
                corners.append(None)
                continue
            if max(sides) <= 0.0:
                continue
            for piece in _pieces(face, high, spots, way):
                made = []
                for corner in piece:
                    if isinstance(corner, int):
                        made.append(face[corner])
                        continue
                    a, b = face[corner[0]], face[corner[1]]
                    key = (min(a, b), max(a, b))
                    if key not in cuts:
                        share = high[key[0]] / (high[key[0]] - high[key[1]])
                        cuts[key] = len(points) + len(added)
                        added.append(points[key[0]] * (1.0 - share) + points[key[1]] * share)
                    made.append(cuts[key])
                if len(set(made)) == len(made) >= 3:
                    faces.append(tuple(made))
                    sources.append(number)
                    corners.append(piece)
        if added:
            points = np.vstack([points, added])
            high = np.concatenate([high, np.zeros(len(added))])
    else:
        faces, sources = [tuple(face) for face in mesh.faces], list(range(len(mesh.faces)))
        corners = [None] * len(faces)
    seam = np.abs(high) <= zone if settings["weld"] else np.zeros(len(high), dtype=bool)
    if settings["weld"]:
        # A wall on the mirror would end up inside the finished model.
        flat = seam.tolist()
        keep = [not all(flat[index] for index in face) for face in faces]
        if not any(keep):
            return MeshData.from_dict(mesh.to_dict())
        faces, sources, corners = ([item for item, wanted in zip(values, keep) if wanted]
                                   for values in (faces, sources, corners))
        points = points - np.where(seam, high, 0.0)[:, None] * way
        high = np.where(seam, 0.0, high)
    used = np.zeros(len(points), dtype=bool)
    if faces:
        used[np.concatenate([np.array(face) for face in faces])] = True
    kept = np.flatnonzero(used)
    number = np.full(len(points), -1)
    number[kept] = np.arange(len(kept))
    points, high, seam = points[kept], high[kept], seam[kept]
    twin = np.arange(len(kept))
    twin[~seam] = len(kept) + np.arange(int((~seam).sum()))
    number, twin = number.tolist(), twin.tolist()
    faces = [tuple(number[index] for index in face) for face in faces]
    others = [tuple(twin[index] for index in reversed(face)) for face in faces]
    vertices = list(map(tuple, np.vstack([points, _reflected(points, high, settings)[~seam]]).tolist()))
    uv_maps = {}
    for name, uv_faces in mesh.uv_maps.items():
        half = [_texture(uv_faces[source], piece) for source, piece in zip(sources, corners)]
        uv_maps[name] = half + [list(reversed(item)) for item in half]
    materials = [mesh.face_material_ids[source] for source in sources] * 2 if mesh.face_material_ids else []
    smoothing = [mesh.face_smoothing[source] for source in sources] * 2 if mesh.face_smoothing else []
    result = MeshData(vertices, faces + others, uv_maps, mesh.active_uv_map, materials, smoothing)
    result.validate()
    return result


def _texture(uvs, piece) -> list:
    if piece is None:
        return list(uvs)
    return [uvs[corner] if isinstance(corner, int) else
            tuple(float(uvs[corner[0]][i] * (1.0 - corner[2]) + uvs[corner[1]][i] * corner[2]) for i in (0, 1))
            for corner in piece]


def moved(settings, shift) -> dict:
    """The settings after the pivot moved, turned or was scaled evenly."""
    matrix = np.asarray(shift, dtype=float)
    size = float(np.cbrt(abs(np.linalg.det(matrix[:3, :3]))))
    turn = np.array(settings["turn"], dtype=float) @ matrix[:3, :3].T / size
    result = {**settings, "turn": np.where(np.abs(turn) < 1e-15, 0.0, turn).tolist(),
              "center": (matrix[:3, :3] @ np.array(settings["center"], dtype=float) + matrix[:3, 3]).tolist()}
    if abs(size - 1.0) > 1e-12:
        result["threshold"] = settings["threshold"] * size
    return result


# -- in the scene ----------------------------------------------------------

def find(obj, modifier_id: str | None = None) -> dict | None:
    """The chosen Symmetry, or the last one."""
    return next((item for item in reversed(obj.modifiers) if item["type"] == "symmetry"
                 and modifier_id in (None, item["id"])), None)


def points_before(obj, modifier_id: str | None = None) -> np.ndarray:
    """The points that reach this modifier, or that leave the last one."""
    index = next((number for number, item in enumerate(obj.modifiers) if item["id"] == modifier_id), len(obj.modifiers))
    return np.array(replace(obj, modifiers=obj.modifiers[:index]).shown_mesh().vertices, dtype=float).reshape(-1, 3)


def reach(points, settings) -> tuple[float, float]:
    """How far the mirror can move along ``normal`` from the object's zero point.

    Some of the model has to stay, and past the model it can go as far as the model is long.
    """
    along = np.asarray(points, dtype=float).reshape(-1, 3) @ normal(settings)
    low, high = float(along.min()), float(along.max())
    size = max(high - low, 1e-6)
    return (low + 0.001 * size, high + size) if settings["flip"] else (low - size, high - 0.001 * size)


def symmetry_object(scene, object_id: str, modifier_id: str | None = None, new: bool = False,
                    align: str | None = None, enabled: bool = True, **settings) -> str:
    """Add Symmetry, or change it. Returns its ID. ``align`` puts the mirror at the ``min`` or
    ``max`` side of the model, in its ``center``, or at the ``pivot``."""
    from .line_models import is_flat
    from .scene import SceneError
    obj = scene._object(object_id)
    if obj.group:
        raise SceneError("Open the group and select an object in it first. Symmetry works on one object")
    if is_flat(obj):
        raise SceneError(f"{obj.name} is a line and has no surface yet. Use Extrude, Lathe, Sweep or Loft on it first")
    if obj.skin_binding is not None or obj.unresolved_skin is not None or obj.collada_skin_controller is not None:
        raise SceneError(f"{obj.name} is attached to a skeleton, so Symmetry cannot change its form")
    if obj.cloth_settings is not None:
        raise SceneError(f"{obj.name} is cloth. Use Symmetry before turning an object into cloth")
    if align not in (None, "min", "center", "max", "pivot"):
        raise SceneError("Put the mirror at min, center, max or pivot")
    unknown = set(settings) - (set(DEFAULTS["symmetry"]) - {"turn"})
    if unknown:
        raise SceneError(f"Symmetry has no setting called {sorted(unknown)[0]}")
    if modifier_id is not None and find(obj, modifier_id) is None:
        raise SceneError(f"{obj.name} no longer has that Symmetry")
    old = None if new else find(obj, modifier_id)
    settings = {key: value for key, value in settings.items() if value is not None}
    values = {**DEFAULTS["symmetry"], **(old["parameters"] if old else {}), **settings}
    if "axis" in settings:  # what the user means is the object's own direction
        values["turn"] = [list(row) for row in DEFAULTS["symmetry"]["turn"]]
        if "center" not in settings:
            values["center"] = [0.0, 0.0, 0.0]
    wrong = settings_problem(values)
    if wrong:
        raise SceneError(wrong)
    points = points_before(obj, old["id"] if old else None)
    if not len(points):
        raise SceneError(f"{obj.name} has no points to mirror")
    way = normal(values)
    along = points @ way
    if align:
        at = {"min": along.min(), "center": (along.min() + along.max()) / 2.0, "max": along.max(), "pivot": 0.0}[align]
        center = np.array(values["center"], dtype=float)
        values["center"] = (center + (float(at) - center @ way) * way).tolist()
    if "flip" not in settings and (old is None or align or "axis" in settings):
        # Half a model is on one side already: keep that side, whichever it is.
        high = along - np.array(values["center"], dtype=float) @ way
        size = max(float(np.ptp(points, axis=0).max()), 1e-6)
        values["flip"] = bool(high.max() <= 1e-6 * size)
    if heights(points, values).max() <= 0.0:
        raise SceneError("The whole model is on the side that would be removed. Move the mirror, or use Flip")
    values["center"] = [float(part) for part in values["center"]]
    item = {"id": old["id"] if old else str(uuid.uuid4()), "name": old["name"] if old else "Symmetry",
            "type": "symmetry", "enabled": bool(enabled), "parameters": values}
    scene.set_object_modifiers(object_id, [item if part is old else part for part in obj.modifiers]
                               if old else [*obj.modifiers, item])
    return item["id"]


# -- while points, edges or polygons are edited ------------------------------

def _first(obj):
    """Symmetry that works on the points being edited, or ``None``."""
    if obj.spline is not None:
        return None
    item = next((item for item in obj.modifiers if item["enabled"]), None)
    return item["parameters"] if item is not None and item["type"] == "symmetry" else None


_last: list = []  # the newest result of _turned, because dragging points leaves the polygons alone


def _turned(mesh):
    """The polygons and textures of a mesh with their corners the other way round."""
    if _last:
        faces, uv_maps, result = _last[0]
        if len(faces) == len(mesh.faces) and all(map(is_, faces, mesh.faces)) and uv_maps == mesh.uv_maps:
            return result
    result = ([tuple(reversed(face)) for face in mesh.faces],
              {name: [list(reversed(uvs)) for uvs in faces] for name, faces in mesh.uv_maps.items()})
    _last[:] = [(list(mesh.faces), {name: [list(uvs) for uvs in faces] for name, faces in mesh.uv_maps.items()}, result)]
    return result


def other_half(obj):
    """The mirror image of a half that is being edited, as an object without selection, or ``None``.

    The views show only the edited points themselves at these levels. ``None`` also when the model
    crosses the mirror, because its own other side is still in the way there; see ``other_lines``.
    """
    from .scene import MeshData
    settings = _first(obj)
    if settings is None or not obj.mesh.faces:
        return None
    points = np.array(obj.mesh.vertices, dtype=float).reshape(-1, 3)
    high = heights(points, settings)
    if settings["slice"] and high.min() < -max(settings["threshold"], LEAST):
        return None
    mesh = obj.mesh
    faces, uv_maps = _turned(mesh)
    made = MeshData(list(map(tuple, _reflected(points, high, settings).tolist())), faces, uv_maps, mesh.active_uv_map, list(mesh.face_material_ids), list(mesh.face_smoothing))
    return replace(obj, id=f"{obj.id}:other", mesh=made, modifiers=[], shape=None)


def other_lines(obj) -> np.ndarray | None:
    """The edges of the other half as pairs of points, for a model that crosses the mirror."""
    settings = _first(obj)
    if settings is None or not obj.mesh.faces or other_half(obj) is not None:
        return None
    mesh = symmetrical(obj.mesh, settings)
    if heights(mesh.vertices, settings).min() >= 0.0:
        return None
    points = np.array(mesh.vertices, dtype=float)
    half = mesh.faces[len(mesh.faces) // 2:]
    edges = {(min(a, b), max(a, b)) for face in half for a, b in zip(face, face[1:] + face[:1])}
    return points[np.array(sorted(edges))]
