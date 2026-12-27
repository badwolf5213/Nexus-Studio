# SPDX-License-Identifier: GPL-2.0-or-later
"""The Slice modifier of 3ds Max: cut a whole model with a flat sheet.

The sheet goes through ``center`` and is square to the direction ``axis`` of ``turn``, whose rows only
differ from the object's own X, Y and Z after somebody turned the pivot. ``tilt`` leans it over, in
degrees, around two of its own directions. The top is the side its direction points to.
"""

from __future__ import annotations

from collections import Counter, defaultdict
import math
import uuid

import numpy as np

from .smoothing import _welded
from .symmetry import LEAST, MOST, _pieces, _texture, points_before

KINDS = {"refine": "Refine Mesh", "split": "Split Mesh", "remove_top": "Remove Top", "remove_bottom": "Remove Bottom"}
DEFAULTS = {"slice": {
    "axis": "Z", "kind": "refine", "cap": True, "tilt": [0.0, 0.0],
    "center": [0.0, 0.0, 0.0], "turn": [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]}}
_MOST_CAP = 1500  # corners of all cut faces together


def settings_problem(values) -> str | None:
    """Why these settings cannot be used, or ``None``."""
    def spot(value, size=3):
        return isinstance(value, (list, tuple)) and len(value) == size and all(
            isinstance(part, (int, float)) and not isinstance(part, bool) and math.isfinite(part) for part in value)

    if values["axis"] not in ("X", "Y", "Z"):
        return "The Slice axis must be X, Y or Z"
    if values["kind"] not in KINDS:
        return f"Slice can do {', '.join(KINDS.values())}"
    if type(values["cap"]) is not bool:
        return "Cap must be on or off"
    if not spot(values["tilt"], 2) or max(map(abs, values["tilt"])) > 180.0:
        return "Slice can tilt from -180 to 180 degrees"
    if not spot(values["center"]) or max(map(abs, values["center"])) > MOST * 100.0:
        return "The slice needs three numbers for its place"
    turn = values["turn"]
    if (not isinstance(turn, (list, tuple)) or len(turn) != 3 or not all(map(spot, turn))
            or np.abs(np.array(turn) @ np.array(turn).T - np.eye(3)).max() > 1e-6):
        return "The Slice directions must stand square to each other"
    return None


def frame(settings) -> dict:
    """The sheet's own directions: ``normal``, ``one`` and ``two`` that lie in it, and which way ``one`` and
    ``two`` go when their tilt grows."""
    turn, index = np.array(settings["turn"], dtype=float), "XYZ".index(settings["axis"])
    up, one, two = turn[index], turn[index - 2], turn[index - 1]
    first, second = np.radians(settings["tilt"])
    up, two, two_way = (math.cos(first) * up - math.sin(first) * two, math.cos(first) * two + math.sin(first) * up,
                        math.cos(first) * up - math.sin(first) * two)
    up, one = math.cos(second) * up - math.sin(second) * one, math.cos(second) * one + math.sin(second) * up
    return {"normal": up, "one": one, "two": two, "one_way": up, "two_way": two_way}


def heights(points, settings) -> np.ndarray:
    """How far points are above the sheet."""
    points = np.asarray(points, dtype=float).reshape(-1, 3)
    found = (points - np.array(settings["center"], dtype=float)) @ frame(settings)["normal"]
    size = float(np.ptp(points, axis=0).max()) if len(points) else 0.0
    # points that nearly touch the sheet count as on it, or the cut would leave slivers beside them
    return np.where(np.abs(found) <= max(LEAST, 2e-5 * size), 0.0, found)


def sliced(mesh, settings):
    """The mesh after the cut, as a new mesh. It is never cut away completely."""
    from .scene import MeshData
    points = np.array(mesh.vertices, dtype=float).reshape(-1, 3)
    high = heights(points, settings)
    same = MeshData.from_dict(mesh.to_dict())
    if not mesh.faces or high.max() <= 0.0 or high.min() >= 0.0:
        return same
    way, kind, signs = frame(settings)["normal"], settings["kind"], high.tolist()
    if kind != "refine":  # a cut face must be flat, also where the model had a point almost on the sheet
        points[high == 0.0] -= ((points[high == 0.0] - np.array(settings["center"], dtype=float)) @ way)[:, None] * way
    added, cuts = [], {}
    sides = {"top": [], "bottom": []}  # (corners, number of the old polygon, where its texture comes from)

    def corners_of(face, piece):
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
        return tuple(made)

    order = []
    for number, face in enumerate(mesh.faces):
        own = [signs[index] for index in face]
        if min(own) == max(own) == 0.0:  # lies in the sheet: the solid is behind it
            spots = points[list(face)]
            out = np.cross(spots, np.roll(spots, -1, axis=0)).sum(axis=0)
            pieces = [("bottom" if float(out @ way) > 0.0 else "top", None)]
        elif min(own) >= 0.0 or max(own) <= 0.0:
            pieces = [("top" if min(own) >= 0.0 else "bottom", None)]
        else:
            pieces = ([("top", piece) for piece in _pieces(face, high, points, way)]
                      + [("bottom", piece) for piece in _pieces(face, -high, points, -way)])
        for side, piece in pieces:
            made = tuple(face) if piece is None else corners_of(face, piece)
            if len(set(made)) == len(made) >= 3:
                item = made, number, piece
                sides[side].append(item)
                order.append(item)
    if added:
        points = np.vstack([points, added])
        high = np.concatenate([high, np.zeros(len(added))])
    if kind == "refine":
        parts = [("", order)]
    else:
        parts = [(side, sides[side]) for side in ("top", "bottom") if kind != f"remove_{side}"]
    if not any(items for _side, items in parts):
        return same
    faces, vertices = [], []
    uv_maps, materials, smoothing = {name: [] for name in mesh.uv_maps}, [], []
    for side, items in parts:  # each half gets points of its own
        number = {}
        for made, source, piece in items:
            faces.append(tuple(number.setdefault(index, len(vertices) + len(number)) for index in made))
            for name, uv_faces in mesh.uv_maps.items():
                uv_maps[name].append(_texture(uv_faces[source], piece))
            materials.append(mesh.face_material_ids[source] if mesh.face_material_ids else None)
            smoothing.append(mesh.face_smoothing[source] if mesh.face_smoothing else 0)
        if side and settings["cap"]:
            for ring, uvs, source in _caps_of(items, points, high, way if side == "bottom" else -way):
                faces.append(tuple(number[index] for index in ring))
                for name in uv_maps:
                    uv_maps[name].append(list(uvs))
                materials.append(mesh.face_material_ids[source] if mesh.face_material_ids else None)
                smoothing.append(0)  # a sharp edge all around
        vertices += [tuple(spot) for spot in points[list(number)].tolist()]
    result = MeshData(vertices, faces, uv_maps, mesh.active_uv_map, materials if mesh.face_material_ids else [],
                      smoothing if mesh.face_smoothing else [])
    result.validate()
    return result


def _caps_of(items, points, high, out) -> list:
    """The polygons that close one half where it was cut: [(points, texture corners, a polygon beside it)]."""
    from .line_models import Outline, _area, _caps, _flattened, _regions
    flat = np.flatnonzero(high == 0.0)
    place = {index: spot for index, spot in zip(flat.tolist(), _welded(points[flat]).tolist())}
    uses = defaultdict(list)
    for made, source, _piece in items:
        for a, b in zip(made, made[1:] + made[:1]):
            if a in place and b in place and place[a] != place[b]:
                uses[min(place[a], place[b]), max(place[a], place[b])].append((a, b, source))
    known, beside, links = {}, {}, defaultdict(list)
    for (one, two), found in uses.items():
        if len(found) % 2:
            a, b, source = found[0]
            known.setdefault(place[a], a)
            known.setdefault(place[b], b)
            links[one].append(two)
            links[two].append(one)
            beside[one, two] = source
    rings = _rings(links)
    size = max(1e-30, float(np.ptp(points[flat], axis=0).max())) if len(flat) else 1.0
    rings = [ring for ring in rings
             if abs(_area(_flattened(points[[known[spot] for spot in ring]], out))) > 1e-10 * size * size]
    if not rings or sum(map(len, rings)) > _MOST_CAP:
        return []
    lines = [Outline(points[[known[spot] for spot in ring]], np.ones(len(ring), dtype=bool), True) for ring in rings]
    turned, groups = _regions(lines, out)
    if groups is None:  # the outlines run through each other
        return []
    numbers = [known[spot] for ring, line, now in zip(rings, lines, turned) for spot in (ring if now is line else ring[::-1])]
    result = []
    for group in groups:
        found = _caps(turned, [group], out)
        if found is None:
            continue
        ring = rings[group[0]]
        near = Counter(beside[min(a, b), max(a, b)] for a, b in zip(ring, ring[1:] + ring[:1]))
        source = near.most_common(1)[0][0]
        spots = _flattened(np.concatenate([turned[index].points for index in group]), out)
        low, wide = spots.min(axis=0), max(1e-30, float(np.ptp(spots, axis=0).max()))
        for face in found:
            corners = [numbers[index] for index in face]
            uvs = (_flattened(points[corners], out) - low) / wide
            result.append((corners, [tuple(spot) for spot in uvs.tolist()], source))
    return result


def _rings(links) -> list[list[int]]:
    """Closed loops in a set of lines. One that touches itself becomes two; loose ends are left out."""
    links = {spot: list(others) for spot, others in links.items()}
    loose = [spot for spot, others in links.items() if len(others) == 1]
    while loose:
        spot = loose.pop()
        if links[spot]:
            other = links[spot].pop()
            links[other].remove(spot)
            if len(links[other]) == 1:
                loose.append(other)
    result = []
    for start in links:
        while links[start]:
            path, at = [start], {start: 0}
            while True:
                here = path[-1]
                if not links[here]:
                    break
                there = links[here].pop()
                links[there].remove(here)
                if there in at:
                    ring = path[at[there]:]
                    if len(ring) > 2:
                        result.append(ring)
                    for spot in ring[1:]:
                        del at[spot]
                    path = path[:at[there] + 1]
                    if len(path) == 1:
                        break
                else:
                    at[there] = len(path)
                    path.append(there)
    return result


def moved(settings, shift) -> dict:
    """The settings after the pivot moved, turned or was scaled evenly."""
    matrix = np.asarray(shift, dtype=float)
    size = float(np.cbrt(abs(np.linalg.det(matrix[:3, :3]))))
    turn = np.array(settings["turn"], dtype=float) @ matrix[:3, :3].T / size
    return {**settings, "turn": np.where(np.abs(turn) < 1e-15, 0.0, turn).tolist(),
            "center": (matrix[:3, :3] @ np.array(settings["center"], dtype=float) + matrix[:3, 3]).tolist()}


# -- in the scene ----------------------------------------------------------

def find(obj, modifier_id: str | None = None) -> dict | None:
    """The chosen Slice, or the last one."""
    return next((item for item in reversed(obj.modifiers) if item["type"] == "slice"
                 and modifier_id in (None, item["id"])), None)


def reach(points, settings) -> tuple[float, float]:
    """How far the sheet can move along its normal from the object's zero point and still cut the model."""
    along = np.asarray(points, dtype=float).reshape(-1, 3) @ frame(settings)["normal"]
    low, high = float(along.min()), float(along.max())
    size = max(high - low, 1e-6)
    return low + 0.001 * size, high - 0.001 * size


def slice_object(scene, object_id: str, modifier_id: str | None = None, new: bool = False,
                 align: str | None = None, enabled: bool = True, **settings) -> str:
    """Add Slice, or change it. Returns its ID. ``align`` puts the sheet in the ``center`` of the model."""
    from .deforms import refusal
    from .scene import SceneError
    obj = scene._object(object_id)
    wrong = refusal(obj, "Slice")
    if wrong:
        raise SceneError(wrong)
    if align not in (None, "center"):
        raise SceneError("The slice can be put in the center")
    unknown = set(settings) - (set(DEFAULTS["slice"]) - {"turn"})
    if unknown:
        raise SceneError(f"Slice has no setting called {sorted(unknown)[0]}")
    if modifier_id is not None and find(obj, modifier_id) is None:
        raise SceneError(f"{obj.name} no longer has that Slice")
    old = None if new else find(obj, modifier_id)
    settings = {key: value for key, value in settings.items() if value is not None}
    values = {**DEFAULTS["slice"], **(old["parameters"] if old else {}), **settings}
    if "axis" in settings:  # what the user means is the object's own direction
        values["turn"] = [list(row) for row in DEFAULTS["slice"]["turn"]]
        values["tilt"] = settings.get("tilt", [0.0, 0.0])
    wrong = settings_problem(values)
    if wrong:
        raise SceneError(wrong)
    points = points_before(obj, old["id"] if old else None)
    if not len(points):
        raise SceneError(f"{obj.name} has no points to slice")
    if align or "center" not in settings and (old is None or "axis" in settings):
        values["center"] = ((points.min(axis=0) + points.max(axis=0)) / 2.0).tolist()
    values["center"], values["tilt"] = ([float(part) for part in values[name]] for name in ("center", "tilt"))
    item = {"id": old["id"] if old else str(uuid.uuid4()), "name": old["name"] if old else "Slice",
            "type": "slice", "enabled": bool(enabled), "parameters": values}
    scene.set_object_modifiers(object_id, [item if part is old else part for part in obj.modifiers]
                               if old else [*obj.modifiers, item])
    return item["id"]
