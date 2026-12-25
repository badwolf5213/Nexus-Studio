# SPDX-License-Identifier: GPL-2.0-or-later
"""Tools for rows of edges, with the names 3ds Max uses: Swift Loop, Loop Tools, Turn, Split and Create.

No Qt in here. The clicks for Swift Loop and Create are in ``loop_clicks.py``.
"""

from __future__ import annotations

from collections import defaultdict
import math

import numpy as np

from .mesh_ops import (
    _area_normal, _check_outline, _dot3, _edge, _edge_uses, _flat_uvs, _moved_uv, _replace, _sub,
)
from .poly_tools import _NEARLY, _directions, _picked, _picked_edges, _rebuilt, connect_edges, points_of
from .scene import MeshData, SceneError, _number

ADJUST = (("straight", "Straight", "Put the selected row of edges on one straight line between its two ends"),
          ("circle", "Circle", "Make the selected loop of edges, or the rim of the selected polygons, perfectly round"),
          ("space", "Space", "Spread the points of the selected row evenly, without changing its path"))
_LEAST, _MOST = (1.0 - _NEARLY) / 2.0, (1.0 + _NEARLY) / 2.0  # how close to the end of an edge a loop may come

CROSSED = "This polygon has no room inside, or its sides cross. Click the points in order, around the gap"


# -- Swift Loop -------------------------------------------------------------------


def swift_row(mesh: MeshData, edge, uses=None) -> tuple[list, list, dict]:
    """What a new loop through ``edge`` crosses: the edges, the polygons with the two edges the loop joins
    in each, and which way every edge counts."""
    uses = _edge_uses(mesh) if uses is None else uses
    edge = _picked_edges(uses, [edge])[0]
    found, pending, crossed = {edge: None}, [edge], {}
    while pending:
        here = pending.pop()
        for start, _end, index in uses[here]:
            face = mesh.faces[index]
            if len(face) != 4:
                continue
            corner = face.index(start)
            across = _edge(face[(corner + 2) % 4], face[(corner + 3) % 4])
            if index in crossed:
                if set(crossed[index]) != {here, across}:
                    raise SceneError("This row of polygons crosses itself, so one loop does not fit through it. Use Cut")
                continue
            crossed[index] = here, across
            if across not in found:
                found[across] = None
                pending.append(across)
    if not crossed:
        raise SceneError("Swift Loop needs polygons with four corners on this edge. Use Cut here")
    edges = list(found)
    return edges, [(index, *pair) for index, pair in crossed.items()], _directions(mesh, uses, edges)


def swift_loop(mesh: MeshData, edge, part: float = 0.5) -> list[tuple[int, int]]:
    """Put a loop through a row of polygons. ``part`` goes from 0 at the lower point number of ``edge`` to 1."""
    part = _number(part, "Swift Loop position")
    if not 0.0 <= part <= 1.0:
        raise SceneError("Swift Loop position must be from 0 to 1")
    return connect_edges(mesh, swift_row(mesh, edge)[0], slide=(2.0 * held(part) - 1.0) / _NEARLY)


def held(part: float) -> float:
    return min(_MOST, max(_LEAST, part))


# -- Loop Tools ---------------------------------------------------------------------


def _paths(mesh: MeshData, mode: str, selected) -> list[tuple[list[int], bool]]:
    """Every row of selected edges as (points in order, whether it is closed). Polygons give their rim."""
    if mode not in ("edge", "face"):
        raise SceneError("Loop Tools work on edges and polygons")
    points_of(mesh, mode, selected)  # checks them
    if mode == "edge":
        edges = {_edge(*edge) for edge in selected}
    else:
        counts = defaultdict(int)
        for index in set(selected):
            face = mesh.faces[index]
            for pair in zip(face, face[1:] + face[:1]):
                counts[_edge(*pair)] += 1
        edges = {edge for edge, count in counts.items() if count == 1}
    beside = defaultdict(list)
    for a, b in sorted(edges):
        beside[a].append(b)
        beside[b].append(a)
    if any(len(others) > 2 for others in beside.values()):
        raise SceneError("These edges branch or cross. Select one row of edges, with Loop for example")
    found, seen = [], set()
    for start in [*(index for index, others in beside.items() if len(others) == 1), *beside]:
        if start in seen:
            continue
        row, closed = [start], False
        seen.add(start)
        while True:
            onward = [index for index in beside[row[-1]] if index not in seen]
            if not onward:
                closed = len(row) > 2 and row[0] in beside[row[-1]]
                break
            seen.add(onward[0])
            row.append(onward[0])
        found.append((row, closed))
    return found


def _straight(points):
    away = np.linalg.norm(np.diff(points, axis=0), axis=1)
    if np.linalg.norm(points[-1] - points[0]) <= 1e-9 * max(1e-30, float(away.sum())):
        raise SceneError("Both ends of this row are in the same place, so there is no straight line between them")
    part = np.concatenate(([0.0], np.cumsum(away) / away.sum()))
    return points[0] + part[:, None] * (points[-1] - points[0])


def _circle(points):
    middle = points.mean(axis=0)
    spots, count = points - middle, len(points)
    normal = np.cross(spots, np.roll(spots, -1, axis=0)).sum(axis=0)
    reach = float(np.abs(spots).max())
    if np.linalg.norm(normal) <= 1e-6 * reach * reach:
        raise SceneError("This loop has no room inside, so it cannot become a circle")
    normal /= np.linalg.norm(normal)
    right = np.cross(normal, np.eye(3)[int(np.argmin(np.abs(normal)))])
    right /= np.linalg.norm(right)
    ahead = np.cross(normal, right)
    x, y = spots @ right, spots @ ahead
    steps = 2.0 * math.pi * np.arange(count) / count
    turn = np.sum(np.exp(1j * (np.arctan2(y, x) - steps)))  # turned as little as possible
    angles = steps + (float(np.angle(turn)) if abs(turn) > 1e-9 else 0.0)
    return middle + float(np.hypot(x, y).mean()) * (np.outer(np.cos(angles), right) + np.outer(np.sin(angles), ahead))


def _spaced(points, closed: bool):
    path = np.vstack((points, points[:1])) if closed else points
    along = np.concatenate(([0.0], np.cumsum(np.linalg.norm(np.diff(path, axis=0), axis=1))))
    if along[-1] <= 0.0:
        raise SceneError("All points of this row are in the same place")
    wanted = np.linspace(0.0, along[-1], len(path))[:len(points)]
    return np.stack([np.interp(wanted, along, path[:, axis]) for axis in range(3)], axis=1)


def adjusted(mesh: MeshData, mode: str, selected, how: str, matrix=None) -> tuple[list[int], list]:
    """Where the points of the selected rows go. ``matrix`` places the object in the world, so that a circle
    is round there."""
    if how not in {name for name, _label, _tip in ADJUST}:
        raise SceneError("Loop Tools can make edges straight, round or evenly spaced")
    matrix = np.eye(4) if matrix is None else np.asarray(matrix, dtype=float)
    indices, places = [], []
    rows = _paths(mesh, mode, selected)
    for row, closed in rows:
        if how == "circle" and not closed or how == "straight" and closed or len(row) < 3:
            continue
        points = np.array([mesh.vertices[index] for index in row]) @ matrix[:3, :3].T + matrix[:3, 3]
        points = _circle(points) if how == "circle" else _straight(points) if how == "straight" else _spaced(points, closed)
        indices += row
        places += map(tuple, ((points - matrix[:3, 3]) @ np.linalg.inv(matrix[:3, :3]).T).tolist())
    if not indices:
        raise SceneError("Circle needs a row of edges that goes all the way round. Select one edge and click Loop"
                         if how == "circle" else "This row goes all the way round, so it has no ends. Use Circle, or select "
                         "only a part of it" if how == "straight" and any(closed for _row, closed in rows) else
                         "Select at least two edges that follow each other. Loop does that for you")
    return indices, places


# -- Turn -----------------------------------------------------------------------------


def turn_edges(mesh: MeshData, edges) -> tuple[list[tuple[int, int]], int]:
    """Turn edges inside the two polygons beside them, to the next corners.

    Returns the turned edges and how many could not turn.
    """
    wanted = _picked_edges(_edge_uses(mesh), edges)
    faces = list(mesh.faces)
    uv_maps = {name: [list(corners) for corners in maps] for name, maps in mesh.uv_maps.items()}
    at = defaultdict(set)
    for index, face in enumerate(faces):
        for pair in zip(face, face[1:] + face[:1]):
            at[_edge(*pair)].add(index)
    made, reason = [], ""
    for edge in wanted:
        beside = sorted(at[edge])
        if len(beside) != 2:
            reason = reason or "An edge can only turn when it has a polygon on both sides"
            continue
        rings = []
        for index in beside:  # each polygon from the end of the edge around to its start
            face = faces[index]
            corner = next(spot for spot in range(len(face)) if _edge(face[spot], face[(spot + 1) % len(face)]) == edge)
            rings.append([(corner + 1 + step) % len(face) for step in range(len(face))])
        one, two = ([faces[index][corner] for corner in ring] for index, ring in zip(beside, rings))
        if one[0] != two[-1] or one[-1] != two[0]:
            reason = reason or "These two polygons face different ways. Click Unify Normals first"
            continue
        new = one[1:] + [two[1]], two[1:] + [one[1]]  # the edge moves on by one corner
        turned = _edge(one[1], two[1])
        normal = tuple(a + b for a, b in zip(*(_area_normal([mesh.vertices[item] for item in ring]) for ring in (one, two))))
        size = _dot3(normal, normal)
        if (len(set(one + two)) != len(one) + len(two) - 2 or at.get(turned)
                or any(_dot3(_area_normal([mesh.vertices[item] for item in ring]), normal) <= 1e-9 * size for ring in new)):
            reason = reason or "This edge has no room to turn: the polygons would fold over"
            continue
        for name, maps in uv_maps.items():
            own = [[maps[index][corner] for corner in ring] for index, ring in zip(beside, rings)]
            joined = all(math.dist(own[0][a], own[1][b]) <= 1e-6 for a, b in ((0, -1), (-1, 0)))
            fresh = []
            for side, (mine, other) in enumerate(((one, two), (two, one))):
                extra = own[1 - side][1]
                if not joined:  # a cut in the picture runs here: let this side's picture go on past it
                    extra = _moved_uv([mesh.vertices[item] for item in mine], own[side], len(mine) - 1,
                                      _sub(mesh.vertices[other[1]], mesh.vertices[mine[-1]]))
                fresh.append([*own[side][1:], extra])
            for index, corners in zip(beside, fresh):
                maps[index] = corners
        for index, ring in zip(beside, new):
            face = faces[index]
            for pair in zip(face, face[1:] + face[:1]):
                at[_edge(*pair)].discard(index)
            faces[index] = tuple(ring)
        for index in beside:
            for pair in zip(faces[index], faces[index][1:] + faces[index][:1]):
                at[_edge(*pair)].add(index)
        made.append(turned)
    # An edge turned early can turn on, or go, when a later one in the same polygons turns.
    left = [edge for edge in dict.fromkeys(made) if at.get(edge)]
    if not left:
        raise SceneError(reason or "These edges cannot turn")
    _rebuilt(mesh, mesh.vertices, faces, uv_maps, range(len(faces)))
    return sorted(left), len(wanted) - len(made)


# -- Split ------------------------------------------------------------------------------


def split_edges(mesh: MeshData, edges) -> list[tuple[int, int]]:
    """Open the model along edges, so both sides get points of their own. Returns the edges of one side."""
    uses = _edge_uses(mesh)
    chosen = {edge for edge in _picked_edges(uses, edges) if len(uses[edge]) > 1}
    if not chosen:
        raise SceneError("These edges are already open: they have a polygon on one side only")
    touched = {index for edge in chosen for index in edge}
    around, links = defaultdict(list), defaultdict(list)
    for index, face in enumerate(mesh.faces):
        for corner in touched.intersection(face):
            around[corner].append(index)
    for edge, pairs in uses.items():
        if edge not in chosen:
            for corner in touched.intersection(edge):
                links[corner] += [(pairs[0][2], other) for *_ends, other in pairs[1:]]
    vertices, moved = list(mesh.vertices), {}  # (polygon, point) -> its new point
    for corner in sorted(touched):
        beside = defaultdict(list)
        for one, two in links[corner]:
            beside[one].append(two)
            beside[two].append(one)
        seen, first = set(), True
        for start in around[corner]:
            if start in seen:
                continue
            piece = [start]
            seen.add(start)
            for index in piece:
                for other in beside[index]:
                    if other not in seen:
                        seen.add(other)
                        piece.append(other)
            if not first:
                moved.update({(index, corner): len(vertices) for index in piece})
                vertices.append(mesh.vertices[corner])
            first = False
    if not moved:
        raise SceneError("One edge in the middle of a surface cannot open. Select two or more that follow each other, or one "
                         "that ends at an open border")
    split = {corner for _index, corner in moved}
    faces = [tuple(moved.get((index, corner), corner) for corner in face) for index, face in enumerate(mesh.faces)]

    # Give back one side of every opening, so that moving it opens the gap.
    sides, at = {}, defaultdict(list)
    for edge in sorted(chosen):
        for start, end, index in uses[edge]:
            sides[edge, index] = _edge(moved.get((index, start), start), moved.get((index, end), end))
            for old in edge:
                if old in split:
                    at[moved.get((index, old), old)].append((edge, index))
    kept, seen = {}, set()
    for start in sides:
        if start in seen:
            continue
        piece = [start]
        seen.add(start)
        for edge, index in piece:
            for corner in edge:
                for other in at[moved.get((index, corner), corner)] if corner in split else ():
                    if other not in seen:
                        seen.add(other)
                        piece.append(other)
        if not any(edge in kept for edge, _index in piece):
            kept.update({side[0]: sides[side] for side in piece})
    _rebuilt(mesh, vertices, faces, mesh.uv_maps, range(len(faces)))
    return sorted(set(kept.values()))


# -- Create -----------------------------------------------------------------------------


def open_points(mesh: MeshData, uses=None) -> list[int]:
    """The points a new polygon can use: those at an open border, and those without any polygon."""
    uses = _edge_uses(mesh) if uses is None else uses
    used = {index for edge in uses for index in edge}
    border = {index for edge, pairs in uses.items() if len(pairs) == 1 for index in edge}
    return [index for index in range(len(mesh.vertices)) if index in border or index not in used]


def create_polygon(mesh: MeshData, indices) -> int:
    """Make a polygon between points, given in order. It faces the way the polygons beside it do."""
    _picked(len(mesh.vertices), indices, "points")
    ring = list(indices)
    if len(set(ring)) != len(ring):
        raise SceneError("Click every point only once")
    if len(ring) < 3:
        raise SceneError("A polygon needs at least three points")
    uses = _edge_uses(mesh)
    if not set(ring) <= set(open_points(mesh, uses)):
        raise SceneError("A new polygon can only use points at an open border")
    if any(set(face) == set(ring) for face in mesh.faces):
        raise SceneError("There is already a polygon between these points")
    points = [mesh.vertices[index] for index in ring]
    normal = _area_normal(points)
    reach = max(math.dist(points[0], point) for point in points)
    if math.sqrt(_dot3(normal, normal)) <= 1e-9 * reach * reach:
        raise SceneError(CROSSED)
    try:
        _check_outline(points, normal)
    except SceneError:
        raise SceneError(CROSSED) from None
    same, other, source = 0, 0, None
    for start, end in zip(ring, ring[1:] + ring[:1]):
        beside = uses.get(_edge(start, end), ())
        if len(beside) > 1:
            raise SceneError("One of these sides already has a polygon on both sides")
        if beside:
            source = beside[0][2] if source is None else source
            if beside[0][0] == start:
                same += 1
            else:
                other += 1
    if same and other:
        raise SceneError("The polygons around this gap face different ways. Click Unify Normals first")
    if same:
        ring.reverse()
        points.reverse()
    number = len(mesh.faces)
    if mesh.face_material_ids:
        materials = [*mesh.face_material_ids, None if source is None else mesh.face_material_ids[source]]
    else:
        materials = []
    candidate = MeshData(
        list(mesh.vertices), [*mesh.faces, tuple(ring)],
        {name: [*maps, _flat_uvs(points)] for name, maps in mesh.uv_maps.items()}, mesh.active_uv_map, materials,
        [*mesh.face_smoothing, 0] if mesh.face_smoothing else [])
    candidate.validate()
    _replace(mesh, candidate)
    return number
