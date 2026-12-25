# SPDX-License-Identifier: GPL-2.0-or-later
"""Everyday polygon tools with the names 3ds Max uses.

Selecting: Grow, Shrink, Loop, Ring (edges and polygons). Changing: Connect, Target Weld, Collapse, Make Planar, Relax.
"""

from __future__ import annotations

from collections import defaultdict, deque
import math

import numpy as np

from .mesh_ops import _add, _area_normal, _dot3, _edge, _edge_uses, _replace, _sub, _unit
from .scene import MeshData, SceneError, _number

MAX_SEGMENTS = 64
_NEARLY = 0.98  # Slide and Pinch stop just before the ends of an edge


def _picked(count: int, indices, what: str) -> list[int]:
    if not isinstance(indices, (list, tuple)) or not indices:
        raise SceneError(f"Select one or more {what} first")
    if any(type(index) is not int or not 0 <= index < count for index in indices):
        raise SceneError(f"The selected {what} are not in this object")
    return sorted(set(indices))


def _picked_edges(uses, edges) -> list[tuple[int, int]]:
    if not isinstance(edges, (list, tuple)) or not edges:
        raise SceneError("Select one or more edges first")
    found = []
    for edge in edges:
        if (not isinstance(edge, (list, tuple)) or len(edge) != 2 or any(type(index) is not int for index in edge)
                or _edge(*edge) not in uses):
            raise SceneError("The selected edges are not in this object")
        found.append(_edge(*edge))
    return list(dict.fromkeys(found))


# -- selecting ----------------------------------------------------------------


def _corners(mesh: MeshData, mode: str) -> tuple[list, dict]:
    """Every part of a level with the points it touches. Points themselves touch along edges."""
    if mode == "face":
        return list(range(len(mesh.faces))), dict(enumerate(mesh.faces))
    edges = sorted(mesh.edges)
    return edges, {edge: edge for edge in edges}


def grown(mesh: MeshData, mode: str, selected) -> list:
    """The selection with everything beside it."""
    chosen = set(selected)
    if mode == "vertex":
        return sorted(chosen | {index for edge in mesh.edges if chosen & set(edge) for index in edge})
    parts, corners = _corners(mesh, mode)
    reached = {index for part in chosen for index in corners[part]}
    return [part for part in parts if not reached.isdisjoint(corners[part])]


def shrunk(mesh: MeshData, mode: str, selected) -> list:
    """The selection without its outermost parts."""
    chosen = set(selected)
    if mode == "vertex":
        return sorted(chosen - {index for edge in mesh.edges if not chosen >= set(edge) for index in edge})
    parts, corners = _corners(mesh, mode)
    outside = {index for part in parts if part not in chosen for index in corners[part]}
    return sorted(part for part in chosen if outside.isdisjoint(corners[part]))


def edge_ring(mesh: MeshData, edges) -> list[tuple[int, int]]:
    """Edges that lie side by side, across polygons with four corners."""
    uses = _edge_uses(mesh)
    pending = _picked_edges(uses, edges)
    found = set(pending)
    while pending:
        for start, _end, index in uses[pending.pop()]:
            face = mesh.faces[index]
            if len(face) == 4:
                corner = face.index(start)
                across = _edge(face[(corner + 2) % 4], face[(corner + 3) % 4])
                if across not in found:
                    found.add(across)
                    pending.append(across)
    return sorted(found)


def edge_loop(mesh: MeshData, edges) -> list[tuple[int, int]]:
    """Edges that follow each other end to end, straight on where four edges meet, or along an open border."""
    uses = _edge_uses(mesh)
    pending = _picked_edges(uses, edges)
    around = defaultdict(list)
    for edge in uses:
        for vertex in edge:
            around[vertex].append(edge)
    found = set(pending)
    while pending:
        edge = pending.pop()
        beside = {index for *_ends, index in uses[edge]}
        for vertex in edge:
            others = [other for other in around[vertex] if other != edge]
            if len(uses[edge]) == 1:
                following = [other for other in others if len(uses[other]) == 1]
            elif len(others) == 3 and all(len(uses[other]) == 2 for other in others):
                following = [other for other in others if beside.isdisjoint(index for *_ends, index in uses[other])]
            else:
                continue
            if len(following) == 1 and following[0] not in found:
                found.add(following[0])
                pending.append(following[0])
    return sorted(found)


def face_rows(mesh: MeshData, faces, how: str, matrix=None) -> list[int]:
    """Loop follows the row the selected polygons lie in, Ring goes across it. Both need four corners.

    One polygon alone has no row yet: Loop then goes level and Ring the other way. ``matrix`` turns
    the object's directions into those of the world.
    """
    if how not in ("loop", "ring"):
        raise SceneError("Polygons can be selected by Loop or Ring")
    chosen = _picked(len(mesh.faces), faces, "polygons")
    uses, picked = _edge_uses(mesh), set(chosen)

    def across(index, side):
        """The polygon behind one side of another, and which of its sides that is."""
        face = mesh.faces[index]
        edge = _edge(face[side], face[(side + 1) % 4])
        others = [(start, other) for start, _end, other in uses[edge] if other != index]
        if len(uses[edge]) != 2 or len(others) != 1:
            return None
        start, other = others[0]
        return (other, mesh.faces[other].index(start)) if len(mesh.faces[other]) == 4 else None

    turn = np.eye(3) if matrix is None else np.asarray(matrix, dtype=float)[:3, :3]
    pending = []
    for index in chosen:
        if len(mesh.faces[index]) != 4:
            continue
        ways = {side % 2 for side in range(4) if (across(index, side) or (None,))[0] in picked}
        if not ways:
            spots = np.array([mesh.vertices[vertex] for vertex in mesh.faces[index]]) @ turn.T
            slopes = []
            for way in (0, 1):  # from the middle of one side to the middle of the opposite one
                along = spots[[way + 2, (way + 3) % 4]].sum(axis=0) - spots[[way, way + 1]].sum(axis=0)
                along = np.abs(along) / max(1e-30, float(np.linalg.norm(along)))
                slopes.append((round(float(along[2]), 6), round(float(along[1]), 6)))
            ways = {0 if slopes[0] <= slopes[1] else 1}
        pending += [(index, way if how == "loop" else 1 - way) for way in ways]
    if not pending:
        raise SceneError("Loop and Ring need polygons with four corners")
    found = set(pending)
    while pending:
        index, way = pending.pop()
        for side in (way, way + 2):
            behind = across(index, side)
            if behind is not None:
                state = behind[0], behind[1] % 2
                if state not in found:
                    found.add(state)
                    pending.append(state)
    return sorted(picked | {index for index, _way in found})


# -- Connect ------------------------------------------------------------------


def _outline_is_round(flat) -> bool:
    ahead = np.roll(flat, -1, axis=0) - flat
    after = np.roll(ahead, -1, axis=0)
    return bool((ahead[:, 0] * after[:, 1] - ahead[:, 1] * after[:, 0] >= -1e-12).all())


def _runs_inside(flat, a: int, b: int) -> bool:
    """Whether a straight line between two corners stays inside the outline."""
    def side(p, q, r):
        return (q[..., 0] - p[..., 0]) * (r[..., 1] - p[..., 1]) - (q[..., 1] - p[..., 1]) * (r[..., 0] - p[..., 0])

    start, end = flat, np.roll(flat, -1, axis=0)
    away = [index for index in range(len(flat)) if not {a, b} & {index, (index + 1) % len(flat)}]
    p, q = flat[a], flat[b]
    if away and ((side(p, q, start[away]) * side(p, q, end[away]) <= 0.0)
                 & (side(start[away], end[away], p) * side(start[away], end[away], q) <= 0.0)).any():
        return False
    x, y = (p + q) / 2.0
    spans = (start[:, 1] > y) != (end[:, 1] > y)
    first, second = start[spans], end[spans]
    return bool(np.count_nonzero(x < first[:, 0] + (y - first[:, 1]) / (second[:, 1] - first[:, 1])
                                 * (second[:, 0] - first[:, 0])) % 2)


def _split(points, count: int, cuts) -> tuple[list[tuple[int, ...]], list[tuple[int, int]]]:
    """Divide an outline along lines between its corners. Returns the pieces and the lines that were possible."""
    pieces, made = [tuple(range(count))], []
    normal = _area_normal(points)
    if math.sqrt(_dot3(normal, normal)) <= 1e-18:
        return pieces, made
    normal = np.array(_unit(normal))
    right = np.cross(normal, np.eye(3)[int(np.argmin(np.abs(normal)))])
    right /= np.linalg.norm(right)
    spots = np.array(points)
    flat = np.stack((spots @ right, spots @ np.cross(normal, right)), axis=1)
    flat -= flat[0]
    flat /= max(1e-30, float(np.ptp(flat, axis=0).max()))
    simple = _outline_is_round(flat)
    for a, b in cuts:
        piece = next((item for item in pieces if a in item and b in item), None)
        if piece is None:
            continue
        first, second = sorted((piece.index(a), piece.index(b)))
        parts = piece[first:second + 1], piece[second:] + piece[:first + 1]
        if min(map(len, parts)) < 3 or not simple and not _runs_inside(flat, a, b):
            continue
        if any(_dot3(_area_normal([points[index] for index in part]), normal) <= 0.0 for part in parts):
            continue  # all on one straight line
        pieces.remove(piece)
        pieces += parts
        made.append((a, b))
    return pieces, made


def _rebuilt(mesh: MeshData, vertices, faces, uv_maps, sources) -> None:
    candidate = MeshData(
        vertices, faces, uv_maps, mesh.active_uv_map,
        [mesh.face_material_ids[index] for index in sources] if mesh.face_material_ids else [],
        [mesh.face_smoothing[index] for index in sources] if mesh.face_smoothing else [])
    candidate.validate()
    _replace(mesh, candidate)


def edge_places(segments: int, pinch: float = 0.0, slide: float = 0.0) -> list[float]:
    """Where Connect puts its points along an edge, from 0 to 1. Pinch and Slide go from -1 to 1."""
    places = [index / (segments + 1) for index in range(1, segments + 1)]
    if segments > 1:
        reach = places[-1] - 0.5
        spread = 1.0 + pinch * _NEARLY * (0.5 / reach - 1.0 if pinch > 0.0 else 1.0)
        places = [0.5 + (place - 0.5) * spread for place in places]
    return [place + slide * slide_room(places) for place in places]


def slide_room(places) -> float:
    return (0.5 - (max(places) - min(places)) / 2.0) * _NEARLY


def _directions(mesh: MeshData, uses, edges) -> dict[tuple[int, int], bool]:
    """Which way Slide goes along every edge, so it moves to the same side along a whole ring."""
    chosen, forward = set(edges), {}
    beside = defaultdict(list)
    for index in {index for edge in edges for *_ends, index in uses[edge]}:
        face = mesh.faces[index]
        own = [pair for pair in zip(face, face[1:] + face[:1]) if _edge(*pair) in chosen]
        if len(own) == 2:
            (a, b), (c, d) = own
            same = (a < b) != (c < d)  # they run around the polygon, so side by side they are opposite
            beside[_edge(a, b)].append((_edge(c, d), same))
            beside[_edge(c, d)].append((_edge(a, b), same))
    for seed in edges:
        if seed in forward:
            continue
        forward[seed], pending = True, deque([seed])
        while pending:
            edge = pending.popleft()
            for other, same in beside[edge]:
                if other not in forward:
                    forward[other] = forward[edge] == same
                    pending.append(other)
    return forward


def connect_edges(mesh: MeshData, edges, segments: int = 1, pinch: float = 0.0, slide: float = 0.0
                  ) -> list[tuple[int, int]]:
    """Put new edges between selected edges of the same polygon. Returns the new edges."""
    uses = _edge_uses(mesh)
    edges = _picked_edges(uses, edges)
    if type(segments) is not int or not 1 <= segments <= MAX_SEGMENTS:
        raise SceneError(f"Connect segments must be from 1 to {MAX_SEGMENTS}")
    pinch, slide = _number(pinch, "Pinch"), _number(slide, "Slide")
    if not -1.0 <= pinch <= 1.0 or not -1.0 <= slide <= 1.0:
        raise SceneError("Pinch and Slide must be from -100 to 100")
    chosen = set(edges)
    counts = defaultdict(int)
    for edge in edges:
        for *_ends, index in uses[edge]:
            counts[index] += 1
    working = {edge for edge in edges if any(counts[index] > 1 for *_ends, index in uses[edge])}
    if not working:
        raise SceneError("Select at least two edges of the same polygon. Ring selects edges that fit together")
    if len(mesh.vertices) + len(working) * segments > 2_000_000:
        raise SceneError("Connect would make more than two million points")
    places, forward = edge_places(segments, pinch, slide), _directions(mesh, uses, edges)
    vertices, along = list(mesh.vertices), {}
    for edge in edges:
        if edge not in working:
            continue
        start, end = (mesh.vertices[index] for index in edge)
        spots = places if forward[edge] else [1.0 - place for place in reversed(places)]
        along[edge] = [(len(vertices) + number, place) for number, place in enumerate(spots)]
        vertices += [_add(start, _sub(end, start), place) for place in spots]

    faces, sources, made = [], [], set()
    uv_maps = {name: [] for name in mesh.uv_maps}
    for index, face in enumerate(mesh.faces):
        sides = [_edge(*pair) for pair in zip(face, face[1:] + face[:1])]
        if not any(side in along for side in sides):
            faces.append(face)
            sources.append(index)
            for name, corners in mesh.uv_maps.items():
                uv_maps[name].append(list(corners[index]))
            continue
        ring, runs, uvs = [], [], {name: [] for name in mesh.uv_maps}
        for corner, side in enumerate(sides):
            ring.append(face[corner])
            following = (corner + 1) % len(face)
            for name in uvs:
                uvs[name].append(mesh.uv_maps[name][index][corner])
            if side not in along:
                continue
            ahead = face[corner] == side[0]
            steps = along[side] if ahead else [(vertex, 1.0 - place) for vertex, place in reversed(along[side])]
            runs.append(range(len(ring), len(ring) + segments))
            for vertex, place in steps:
                ring.append(vertex)
                for name in uvs:
                    one, two = (mesh.uv_maps[name][index][item] for item in (corner, following))
                    uvs[name].append(tuple(one[axis] + (two[axis] - one[axis]) * place for axis in range(2)))
        if len(runs) == 2:
            cuts = list(zip(runs[0], reversed(runs[1])))
        else:  # new edges never cross, so each corner gets its own, as in 3ds Max
            cuts = [(one[-1 - step], two[step]) for one, two in zip(runs, runs[1:] + runs[:1])
                    for step in range((segments + 1) // 2)] if len(runs) > 2 else []
        pieces, done = _split([vertices[vertex] for vertex in ring], len(ring), cuts)
        made.update(_edge(ring[a], ring[b]) for a, b in done)
        for piece in pieces:
            faces.append(tuple(ring[item] for item in piece))
            sources.append(index)
            for name in uvs:
                uv_maps[name].append([uvs[name][item] for item in piece])
    if not made:
        raise SceneError("These edges cannot be connected inside their polygon")
    ends = {vertex for edge in made for vertex in edge}
    useful = [edge for edge in edges if edge in along and any(vertex in ends for vertex, _place in along[edge])]
    if len(useful) < len(along):  # leave no loose points on edges that could not be connected
        return connect_edges(mesh, useful, segments, pinch, slide)
    _rebuilt(mesh, vertices, faces, uv_maps, sources)
    return sorted(made)


def connect_vertices(mesh: MeshData, indices) -> list[tuple[int, int]]:
    """Put new edges between selected points of the same polygon. Returns the new edges."""
    chosen = set(_picked(len(mesh.vertices), indices, "points"))
    faces, sources, made = [], [], set()
    uv_maps = {name: [] for name in mesh.uv_maps}
    for index, face in enumerate(mesh.faces):
        own = [corner for corner, vertex in enumerate(face) if vertex in chosen]
        cuts = [(own[0], own[1])] if len(own) == 2 else list(zip(own, own[1:] + own[:1])) if len(own) > 2 else []
        cuts = [pair for pair in cuts if (pair[0] - pair[1]) % len(face) not in (1, len(face) - 1)]
        if len(own) == len(face) == 4:
            cuts = [(0, 2)]  # only one of the two diagonals, as they would cross
        pieces, done = _split([mesh.vertices[vertex] for vertex in face], len(face), cuts) if cuts else (
            [tuple(range(len(face)))], [])
        made.update(_edge(face[a], face[b]) for a, b in done)
        for piece in pieces:
            faces.append(tuple(face[item] for item in piece))
            sources.append(index)
            for name, corners in mesh.uv_maps.items():
                uv_maps[name].append([corners[index][item] for item in piece])
    if not made:
        raise SceneError("Select two points of the same polygon that have no edge between them yet")
    _rebuilt(mesh, mesh.vertices, faces, uv_maps, sources)
    return sorted(made)


# -- joining points -----------------------------------------------------------


def _join(mesh: MeshData, groups) -> list[int]:
    """Make one point of every ``(points, place)``. Polygons without room left disappear. Returns the new points."""
    target, places = {}, {}
    for members, place in groups:
        for index in members:
            target[index] = members[0]
        places[members[0]] = place
    before = {edge: len(pairs) for edge, pairs in _edge_uses(mesh).items()}
    faces, sources, uv_maps = [], [], {name: [] for name in mesh.uv_maps}
    for index, face in enumerate(mesh.faces):
        if target.keys().isdisjoint(face):
            runs = [[corner] for corner in range(len(face))]
        else:
            runs = []
            for corner, vertex in enumerate(face):
                if runs and target.get(face[runs[-1][0]], face[runs[-1][0]]) == target.get(vertex, vertex):
                    runs[-1].append(corner)
                else:
                    runs.append([corner])
            if len(runs) > 1 and target.get(face[runs[0][0]], face[runs[0][0]]) == target.get(
                    face[runs[-1][0]], face[runs[-1][0]]):
                runs[0] = runs.pop() + runs[0]
        if len(runs) < 3:
            continue
        joined = tuple(target.get(face[run[0]], face[run[0]]) for run in runs)
        if len(set(joined)) != len(joined):
            raise SceneError("That would pinch a polygon together in its middle. Use Connect first to divide it")
        faces.append(joined)
        sources.append(index)
        for name, corners in mesh.uv_maps.items():
            uv_maps[name].append([tuple(sum(corners[index][item][axis] for item in run) / len(run) for axis in range(2))
                                  if len(run) > 1 else corners[index][run[0]] for run in runs])
    if not faces:
        raise SceneError("Nothing would be left of this object. Delete it instead")
    uses, same = defaultdict(int), defaultdict(int)
    for face in faces:
        same[frozenset(face)] += 1
        for start, end in zip(face, face[1:] + face[:1]):
            uses[_edge(start, end)] += 1
    changed = set(places)
    if any(count > 2 and count > before.get(edge, 0) and changed & set(edge) for edge, count in uses.items()) or any(
            count > 1 and changed & corners for corners, count in same.items()):
        raise SceneError("That would press parts of the model flat against each other")
    used = {vertex for face in faces for vertex in face}
    once = {vertex for face in mesh.faces for vertex in face}
    keep = [index for index in range(len(mesh.vertices)) if index in used or index not in once and index not in target]
    number = {index: spot for spot, index in enumerate(keep)}
    vertices = [places.get(index, mesh.vertices[index]) for index in keep]
    _rebuilt(mesh, vertices, [tuple(number[index] for index in face) for face in faces], uv_maps, sources)
    return [number[index] for index in places if index in number]


def target_weld(mesh: MeshData, source: int, target: int) -> int:
    """Join one point to another, which stays in place. Returns the number of the point that is left."""
    _picked(len(mesh.vertices), [source, target], "points")
    if source == target:
        raise SceneError("Drag the point onto another point")
    uses = _edge_uses(mesh)
    if _edge(source, target) not in uses:
        open_ends = {index for edge, pairs in uses.items() if len(pairs) == 1 for index in edge}
        if not {source, target} <= open_ends:
            raise SceneError("These points have to be joined by an edge, or both lie on an open border")
    return _join(mesh, [([target, source], mesh.vertices[target])])[0]


def target_weld_edges(mesh: MeshData, source, target) -> tuple[int, int]:
    """Join one open border edge to another, which stays in place. Returns the edge that is left."""
    uses = _edge_uses(mesh)
    source, target = _picked_edges(uses, [source])[0], _picked_edges(uses, [target])[0]
    if source == target:
        raise SceneError("Drag the edge onto another edge")
    if len(uses[source]) != 1 or len(uses[target]) != 1:
        raise SceneError("Only edges at an open border can be joined: those with a polygon on one side only")
    a, b = uses[source][0][:2]
    c, d = uses[target][0][:2]
    spots = mesh.vertices
    # Beside each other the borders run in opposite directions, so a goes to d and b to c.
    if a == c or b == d or (math.dist(spots[a], spots[c]) + math.dist(spots[b], spots[d])
                            < (math.dist(spots[a], spots[d]) + math.dist(spots[b], spots[c])) * (1.0 - 1e-9)):
        raise SceneError("Joining these edges would twist the model. Choose edges that face each other. If one part is "
                         "inside out, flip its polygons first")
    left = _join(mesh, [([d] if a == d else [d, a], spots[d]), ([c] if b == c else [c, b], spots[c])])
    if len(left) != 2:
        raise SceneError("Nothing would be left of these edges")
    return _edge(*left)


def collapse(mesh: MeshData, mode: str, selected) -> list[int]:
    """Shrink every connected part of a selection to one point in its middle. Returns those points."""
    if mode == "vertex":
        chosen = set(_picked(len(mesh.vertices), selected, "points"))
        links = [edge for edge in mesh.edges if chosen >= set(edge)]
    elif mode == "edge":
        links = _picked_edges(_edge_uses(mesh), selected)
    elif mode == "face":
        links = [mesh.faces[index] for index in _picked(len(mesh.faces), selected, "polygons")]
    else:
        raise SceneError("Collapse works on points, edges and polygons")
    if not links:
        raise SceneError("These points are not joined by edges. Drag one onto the other with Target Weld instead")
    leader = {index: index for link in links for index in link}

    def find(index):
        while leader[index] != index:
            leader[index] = leader[leader[index]]
            index = leader[index]
        return index

    for link in links:
        for index in link[1:]:
            leader[find(index)] = find(link[0])
    groups = defaultdict(list)
    for index in sorted(leader):
        groups[find(index)].append(index)
    return _join(mesh, [(members, tuple(math.fsum(mesh.vertices[index][axis] for index in members) / len(members)
                                        for axis in range(3))) for members in groups.values()])


# -- moving points ------------------------------------------------------------


def points_of(mesh: MeshData, mode: str, selected) -> list[int]:
    if mode == "vertex":
        return _picked(len(mesh.vertices), selected, "points")
    if mode == "edge":
        return sorted({index for edge in _picked_edges(_edge_uses(mesh), selected) for index in edge})
    if mode == "face":
        return sorted({index for item in _picked(len(mesh.faces), selected, "polygons") for index in mesh.faces[item]})
    raise SceneError("This works on points, edges and polygons")


def planar(mesh: MeshData, mode: str, selected, axis: str | None = None) -> tuple[list[int], list]:
    """Where the selected points go to lie on one flat plane. ``axis`` x, y or z sets the way it faces."""
    indices = points_of(mesh, mode, selected)
    spots = np.array([mesh.vertices[index] for index in indices])
    middle = spots.mean(axis=0)
    if axis not in (None, "x", "y", "z"):
        raise SceneError("Make Planar can face X, Y or Z")
    if axis is not None:
        normal = np.eye(3)["xyz".index(axis)]
    else:
        if len(indices) < 4:
            raise SceneError("Three points are always flat. Select at least four points, or use X, Y or Z")
        normal = np.zeros(3)
        if mode == "face":
            for index in set(selected):
                normal += _area_normal([mesh.vertices[vertex] for vertex in mesh.faces[index]])
        size = float(np.abs(spots - middle).max())
        if np.linalg.norm(normal) <= 1e-9 * size * size:  # the plane closest to all points
            normal = np.linalg.svd(spots - middle)[2][2]
        normal /= np.linalg.norm(normal)
    moved = spots - np.outer((spots - middle) @ normal, normal)
    return indices, list(map(tuple, moved.tolist()))


def relaxed(mesh: MeshData, indices, amount: float = 0.5, iterations: int = 1, hold_boundary: bool = True
            ) -> tuple[list[int], list]:
    """Where points go when they move toward the average of their neighbors."""
    amount = _number(amount, "Relax amount")
    if not -1.0 <= amount <= 1.0 or amount == 0.0:
        raise SceneError("Relax amount must be from -1 to 1, and not zero")
    if type(iterations) is not int or not 1 <= iterations <= 200:
        raise SceneError("Relax iterations must be from 1 to 200")
    if type(hold_boundary) is not bool:
        raise SceneError("Hold Boundary Points must be on or off")
    chosen = _picked(len(mesh.vertices), indices, "points")
    uses = _edge_uses(mesh)
    pairs = np.array(list(uses), dtype=int).reshape(-1, 2)
    if hold_boundary:
        fixed = {index for edge, own in uses.items() if len(own) == 1 for index in edge}
        chosen = [index for index in chosen if index not in fixed]
    counts = np.bincount(pairs.reshape(-1), minlength=len(mesh.vertices))
    chosen = [index for index in chosen if counts[index]]
    if not chosen:
        raise SceneError("Only points on an open border are selected. Turn off Hold Boundary Points to move them")
    points = np.array(mesh.vertices, dtype=float)
    for _round in range(iterations):
        total = np.zeros_like(points)
        np.add.at(total, pairs[:, 0], points[pairs[:, 1]])
        np.add.at(total, pairs[:, 1], points[pairs[:, 0]])
        points[chosen] += amount * (total[chosen] / counts[chosen, None] - points[chosen])
    return chosen, list(map(tuple, points[chosen].tolist()))
