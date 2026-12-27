# SPDX-License-Identifier: GPL-2.0-or-later
"""Extrude Along Spline, as in Editable Poly of 3ds Max: selected polygons grow along a line.

The line is read once. It stays in the scene and does not have to touch the model: the new part always begins
at the polygons. It follows the line from where it was drawn first, unless its other end is the one at the polygons. Everything is worked out in world
space, so a stretched model does not bend the result out of form.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import math

import numpy as np

from .line_models import MAX_FACES, MAX_SEGMENTS, Outline, _outlines
from .scene import MeshData, SceneError, _number
from .smoothing import auto_groups
from .sweeps import _path

DEFAULTS = {"segments": 8, "taper": 0.0, "taper_curve": 0.0, "twist": 0.0, "align": False, "rotation": 0.0,
            "reverse": False}
LIMITS = {"taper": 10.0, "taper_curve": 10.0, "twist": 3600.0, "rotation": 360.0}
NAMES = {"taper": "Taper Amount", "taper_curve": "Taper Curve", "twist": "Twist", "rotation": "Rotation"}
THIN = 0.01  # the end never gets thinner than this part of the start
_ROUND = 50.0  # degrees between polygons that look round together
_FLAT = 0.01
TOO_THIN = "The taper makes it thinner than nothing. Use a Taper Amount closer to 0"
FLAT = "The line runs flat along the polygon. Turn on Align to Face Normal"


def checked(settings) -> dict:
    """All settings with the missing ones filled in."""
    unknown = set(settings) - set(DEFAULTS)
    if unknown:
        raise SceneError(f"Unknown Extrude Along Spline setting: {', '.join(sorted(unknown))}")
    found = {**DEFAULTS, **settings}
    if type(found["segments"]) is not int or not 1 <= found["segments"] <= MAX_SEGMENTS:
        raise SceneError(f"Segments must be from 1 to {MAX_SEGMENTS}")
    for name, most in LIMITS.items():
        found[name] = _number(found[name], NAMES[name])
        if abs(found[name]) > most:
            raise SceneError(f"{NAMES[name]} must be from -{most:g} to {most:g}")
    if type(found["align"]) is not bool or type(found["reverse"]) is not bool:
        raise SceneError("Align to Face Normal and Start at Other End must be on or off")
    return found


# -- the line ----------------------------------------------------------------


def read_line(scene, path_id: str, object_id: str | None = None) -> Outline:
    """The line in world space."""
    from .viewport_render import object_world_matrix
    source = scene._object(path_id)
    if source.spline is None or path_id == object_id:
        raise SceneError(f"{source.name} is not a line. Pick a line to extrude along")
    lines = _outlines(source.mesh.vertices, source.spline)
    if not lines:
        raise SceneError("All points of this line are in the same spot")
    if len(lines) > 1:
        raise SceneError(f"{source.name} has {len(lines)} separate pieces. Pick a line that is one piece")
    if lines[0].closed:
        raise SceneError(f"{source.name} is closed, so it has no end to grow to. Pick an open line")
    matrix = np.array(object_world_matrix(scene, path_id), dtype=float)
    points = lines[0].points @ matrix[:3, :3].T + matrix[:3, 3]
    if np.linalg.norm(np.diff(points, axis=0), axis=1).min() <= 1e-9:
        raise SceneError(f"{source.name} is too small to extrude along")
    return Outline(points, lines[0].sharp, False)


def divided(line: Outline, segments: int) -> np.ndarray:
    """Points at even steps along the line. They fall on its sharp corners when there are enough of them."""
    travel = np.concatenate(([0.0], np.cumsum(np.linalg.norm(np.diff(line.points, axis=0), axis=1))))
    stops = [0.0, *(travel[index] for index in range(1, len(line) - 1) if line.sharp[index]), travel[-1]]
    if segments < len(stops) - 1:
        stops = [0.0, travel[-1]]
    lengths = np.diff(stops)
    counts = np.ones(len(lengths), dtype=int)
    for _extra in range(segments - len(lengths)):
        counts[int(np.argmax(np.round(lengths / counts, 9)))] += 1
    places = np.concatenate([np.linspace(start, end, count, endpoint=False)
                             for start, end, count in zip(stops, stops[1:], counts)] + [[travel[-1]]])
    return np.stack([np.interp(places, travel, line.points[:, axis]) for axis in range(3)], axis=1)


def _turned(points, start, end) -> np.ndarray:
    """Points turned by the shortest way from one direction to another."""
    cosine = float(start @ end)
    if cosine < -1.0 + 1e-9:  # half a turn, around anything square to it
        side = np.eye(3)[int(np.argmin(np.abs(start)))]
        axis = np.cross(start, side)
        axis /= np.linalg.norm(axis)
        return 2.0 * np.outer(points @ axis, axis) - points
    axis = np.cross(start, end)
    return points + np.cross(axis, points) + np.cross(axis, np.cross(axis, points)) / (1.0 + cosine)


def _spun(points, axis, degrees: float) -> np.ndarray:
    turn = math.radians(degrees)
    return (points * math.cos(turn) + np.cross(axis, points) * math.sin(turn)
            + np.outer(points @ axis, axis) * (1.0 - math.cos(turn)))


# -- the polygons --------------------------------------------------------------


@dataclass
class Area:
    """Selected polygons that touch along their edges."""
    faces: list
    rim: list  # (start, end, polygon) for each outer edge
    middle: np.ndarray  # in the world, like ``normal``
    normal: np.ndarray


def areas(mesh, face_indices, matrix) -> list[Area]:
    """The selected polygons, sorted into areas that touch."""
    if not isinstance(face_indices, (list, tuple)) or not face_indices:
        raise SceneError("Select one or more polygons to extrude")
    if any(type(index) is not int or not 0 <= index < len(mesh.faces) for index in face_indices):
        raise SceneError("Selected polygon index is outside the mesh")
    if len(set(face_indices)) != len(face_indices):
        raise SceneError("Polygon selection contains duplicates")
    uses = defaultdict(list)
    for index in face_indices:
        face = mesh.faces[index]
        for start, end in zip(face, face[1:] + face[:1]):
            uses[(min(start, end), max(start, end))].append((start, end, index))
    leader = {index: index for index in face_indices}

    def find(index):
        while leader[index] != index:
            leader[index] = leader[leader[index]]
            index = leader[index]
        return index

    for pair in uses.values():
        if len(pair) > 2:
            raise SceneError("Three or more polygons share one of these edges")
        if len(pair) == 2:
            if pair[0][:2] != pair[1][1::-1]:
                raise SceneError("Selected adjacent polygons have inconsistent winding")
            leader[find(pair[0][2])] = find(pair[1][2])
    found = {}
    for index in face_indices:
        found.setdefault(find(index), ([], []))[0].append(index)
    for pair in uses.values():
        if len(pair) == 1:
            found[find(pair[0][2])][1].append(pair[0])
    mirrored = -1.0 if np.linalg.det(matrix[:3, :3]) < 0.0 else 1.0
    made = []
    for faces, rim in found.values():
        if not rim:
            raise SceneError("Every polygon of this piece is selected. Leave out the ones that should stay")
        total, middle, weight = np.zeros(3), np.zeros(3), 0.0
        for index in faces:
            points = np.array([mesh.vertices[vertex] for vertex in mesh.faces[index]], dtype=float)
            points = points @ matrix[:3, :3].T + matrix[:3, 3]
            normal = np.cross(points[1:-1] - points[0], points[2:] - points[0]).sum(axis=0) * mirrored
            size = float(np.linalg.norm(normal))
            total, middle, weight = total + normal, middle + points.mean(axis=0) * size, weight + size
        size = float(np.linalg.norm(total))
        if not math.isfinite(weight) or size <= 1e-12 or size <= 1e-6 * weight:
            raise SceneError("These polygons have no clear direction together. Select fewer of them")
        made.append(Area(faces, rim, middle / weight, total / size))
    return made


def oriented(line: Outline, found: list[Area], reverse: bool) -> Outline:
    """The line from its first point, or from its last one when that is clearly the end at the polygons."""
    middle = np.mean([area.middle for area in found], axis=0)
    first, last = (float(np.linalg.norm(line.points[index] - middle)) for index in (0, -1))
    return line.reversed() if (last < first / 2.0) != reverse else line


def _start_way(line: Outline) -> np.ndarray:
    way = line.points[1] - line.points[0]
    return way / np.linalg.norm(way)


def leads_out(line: Outline, found: list[Area], reverse: bool) -> bool:
    """Whether the line starts away from the polygons, rather than flat along them or into the model."""
    way = _start_way(oriented(line, found, reverse))
    return all(float(way @ area.normal) > 0.1 for area in found)


class Track:
    """How an area travels along the line."""

    def __init__(self, line: Outline, area: Area, settings):
        first = _start_way(line)
        points = divided(line, settings["segments"])
        points = points - points[0]
        if settings["align"]:
            points = _spun(_turned(points, first, area.normal), area.normal, settings["rotation"])
        way = points[1] / np.linalg.norm(points[1])
        if abs(float(way @ area.normal)) < _FLAT:
            raise SceneError(FLAT)
        self.points = points + area.middle
        self.side, self.ups, self.bend, self.stretch, self.along = _path(
            Outline(self.points, np.ones(len(points), dtype=bool), False), np.array((0.0, 0.0, 1.0)), True)
        self.ways = np.cross(self.side, self.ups)
        self.travel = np.concatenate(([0.0], np.cumsum(np.linalg.norm(np.diff(points, axis=0), axis=1))))
        part = self.travel / self.travel[-1]
        self.size = 1.0 + settings["taper"] * part + settings["taper_curve"] * part * (1.0 - part)
        if self.size.min() < THIN - 1e-9:
            raise SceneError(TOO_THIN)
        self.turn = np.radians(settings["twist"]) * part

    def flat(self, spots) -> np.ndarray:
        """World spots at the start, measured (sideways, up, forward) from the middle."""
        return (spots - self.points[0]) @ np.stack((self.side[0], self.ups[0], self.ways[0]), axis=1)

    def rings(self, flat) -> np.ndarray:
        """The same spots at every step along the line."""
        cosine, sine = (values[:, None] * self.size[:, None] for values in (np.cos(self.turn), np.sin(self.turn)))
        x, y = flat[:, 0] * cosine - flat[:, 1] * sine, flat[:, 0] * sine + flat[:, 1] * cosine
        spots = (x[..., None] * self.side[:, None] + y[..., None] * self.ups[:, None])
        spots = spots + (spots * self.bend[:, None]).sum(axis=-1, keepdims=True) * (
            self.bend * self.stretch[:, None])[:, None]
        return self.points[:, None] + spots + (flat[:, 2] * self.size[:, None])[..., None] * self.ways[:, None]


def _around(rim, places) -> dict:
    """How far along the outline each outer edge starts and ends: {(start, end): (from, to)}."""
    after, found = {start: end for start, end, _face in rim}, {}
    for start, end, _face in rim:
        travel = 0.0
        while (start, end) not in found:
            wide = float(np.linalg.norm(places[start] - places[end]))
            found[start, end] = (travel, travel + wide)
            travel += wide
            start = end
            end = after[start] if start in after else None
            if end is None:
                break
    return found


def extrude_along(mesh: MeshData, face_indices, line: Outline, matrix, **settings):
    """Grow polygons along a line. ``line`` is in the world and ``matrix`` puts the mesh there.

    Returns the polygons at the end, which keep their numbers, the new sides, and whether they fold over
    each other in a bend that is tighter than the polygons are wide.
    """
    settings = checked(settings)
    matrix = np.array(matrix, dtype=float)
    if abs(np.linalg.det(matrix[:3, :3])) < 1e-18:
        raise SceneError("This object has a size of zero, so its polygons cannot be extruded")
    back = np.linalg.inv(matrix)
    found = areas(mesh, face_indices, matrix)
    line = oriented(line, found, settings["reverse"])
    segments = settings["segments"]
    if sum(len(area.rim) for area in found) * segments > MAX_FACES:
        raise SceneError(f"That would make more than {MAX_FACES:,} polygons. Use fewer segments")
    selected = set(face_indices)
    needed = {vertex for index, face in enumerate(mesh.faces) if index not in selected for vertex in face}
    needed.update(vertex for area in found for start, end, _face in area.rim for vertex in (start, end))
    vertices, faces, sides = list(mesh.vertices), list(mesh.faces), []
    pictures, owners, folded = [], [], False
    for area in found:
        track = Track(line, area, settings)
        rim = list(dict.fromkeys(vertex for start, end, _face in area.rim for vertex in (start, end)))
        inside = list(dict.fromkeys(vertex for index in area.faces for vertex in mesh.faces[index]
                                    if vertex not in set(rim))) if len(area.faces) > 1 else []
        world = np.array([mesh.vertices[vertex] for vertex in rim + inside], dtype=float) @ matrix[:3, :3].T + matrix[:3, 3]
        rings = track.rings(track.flat(world))
        steps = np.diff(rings[:, :len(rim)], axis=0)
        folded = folded or bool(((steps * track.along[:, None]).sum(axis=2) < -1e-9).any())
        local = rings @ back[:3, :3].T + back[:3, 3]
        first = len(vertices)
        vertices.extend(map(tuple, local[1:, :len(rim)].reshape(-1, 3).tolist()))

        def there(level, vertex, number={vertex: place for place, vertex in enumerate(rim)}, first=first):
            return vertex if level == 0 else first + (level - 1) * len(number) + number[vertex]

        moved = {vertex: there(segments, vertex) for vertex in rim}
        for place, vertex in enumerate(inside):
            spot = tuple(local[-1, len(rim) + place].tolist())
            if vertex in needed:
                moved[vertex] = len(vertices)
                vertices.append(spot)
            else:
                moved[vertex] = vertex
                vertices[vertex] = spot
        for index in area.faces:
            faces[index] = tuple(moved[vertex] for vertex in mesh.faces[index])
        reach = _around(area.rim, dict(zip(rim, world)))
        for start, end, index in area.rim:
            low, high = reach[start, end]
            for level in range(segments):
                sides.append((there(level, start), there(level, end), there(level + 1, end), there(level + 1, start)))
                below, above = track.travel[level], track.travel[level + 1]
                pictures.append([(low, below), (high, below), (high, above), (low, above)])
                owners.append(index)
    count = len(faces)
    faces.extend(sides)
    maps = {name: [list(corners) for corners in old] + [[(float(u), float(v)) for u, v in corners] for corners in pictures]
            for name, old in mesh.uv_maps.items()}
    materials = mesh.face_material_ids and mesh.face_material_ids + [mesh.face_material_ids[index] for index in owners]
    kept = mesh.face_smoothing or [0] * count
    smoothing = auto_groups(vertices, faces, _ROUND, range(count, len(faces)), kept + [0] * len(sides))
    if not mesh.face_smoothing and not any(smoothing):
        smoothing = []
    candidate = MeshData(vertices, faces, maps, mesh.active_uv_map, list(materials), list(smoothing))
    candidate.validate()
    for name in ("vertices", "faces", "uv_maps", "active_uv_map", "face_material_ids", "face_smoothing"):
        setattr(mesh, name, getattr(candidate, name))
    return tuple(face_indices), tuple(range(count, len(faces))), folded


def places(mesh: MeshData, face_indices, line: Outline, matrix, settings) -> dict:
    """What the handles need, at the far end, in the world: the middle and [(what, place, change per unit)].

    ``mesh`` is the one from before the extrusion.
    """
    settings, matrix = checked(settings), np.array(matrix, dtype=float)
    found = areas(mesh, face_indices, matrix)
    area = next(area for area in found if face_indices[-1] in area.faces)
    track = Track(oriented(line, found, settings["reverse"]), area, settings)
    world = np.array([mesh.vertices[start] for start, _end, _face in area.rim], dtype=float) @ matrix[:3, :3].T + matrix[:3, 3]
    flat = track.flat(world)
    flat = flat[int(np.argmax(np.round(np.hypot(flat[:, 0], flat[:, 1]), 9)))][:2]
    cosine, sine = math.cos(track.turn[-1]), math.sin(track.turn[-1])
    x, y = flat[0] * cosine - flat[1] * sine, flat[0] * sine + flat[1] * cosine
    middle, way = track.points[-1], track.along[-1]
    out = x * track.side[-1] + y * track.ups[-1]
    across = 1.4 * track.size[-1] * np.cross(way, out)
    handles = [("along_size", middle + out * track.size[-1], out),
               ("along_angle", middle + across, np.cross(way, across) * math.radians(1.0))]
    if settings["align"]:
        spot = middle + 1.4 * track.size[-1] * float(np.linalg.norm(out)) * way  # past the end, clear of the others
        swing = np.cross(area.normal, spot - area.middle)
        if np.linalg.norm(swing) > 1e-3 * track.travel[-1]:  # a straight line ends in the same spot either way
            handles.append(("along_turn", spot, swing * math.radians(1.0)))
    return {"middle": tuple(middle.tolist()),
            "handles": [(what, tuple(spot.tolist()), tuple(change.tolist())) for what, spot, change in handles]}


def extrude_in_scene(scene, object_id: str, face_indices, path_id: str, **settings):
    from .viewport_render import object_world_matrix
    obj = scene._object(object_id)
    if obj.spline is not None:
        raise SceneError(f"{obj.name} is a line and has no polygons. Use Extrude or Sweep on it instead")
    line = read_line(scene, path_id, object_id)
    return extrude_along(obj.mesh, list(face_indices), line, object_world_matrix(scene, object_id), **settings)
