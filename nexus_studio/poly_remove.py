# SPDX-License-Identifier: GPL-2.0-or-later
"""Remove, as in 3ds Max: take points or edges away without leaving a hole.

The polygons around them become one. This is not Delete, which takes the polygons along.
"""

from __future__ import annotations

from collections import defaultdict
import math

from .mesh_ops import _add, _area_normal, _cross, _dot3, _edge, _edge_uses, _sub
from .poly_tools import _picked, _picked_edges, _rebuilt
from .scene import MeshData, SceneError

_HOLE = ("That would leave a polygon with a hole in it. Remove fewer at a time, "
         "or use Ring and Loop to pick a whole row of edges")
_STRAIGHT = 1e-6  # the sine of the bend up to which three points count as one straight line


class _Outlines:
    """The polygons while they are being joined, with the corner of the old mesh behind every corner."""

    def __init__(self, mesh: MeshData, uses):
        self.mesh, self.uses = mesh, uses
        self.leader = list(range(len(mesh.faces)))

    def find(self, index: int) -> int:
        while self.leader[index] != index:
            self.leader[index] = self.leader[self.leader[index]]
            index = self.leader[index]
        return index

    def join(self, edge) -> None:
        pair = self.uses[edge]
        if len(pair) > 2:
            raise SceneError("Three or more polygons share one of these edges")
        if pair[0][:2] != pair[1][1::-1]:
            raise SceneError("Two of these polygons face opposite ways. Use Flip on the odd one first")
        first, second = self.find(pair[0][2]), self.find(pair[1][2])
        self.leader[max(first, second)] = min(first, second)

    def merged(self) -> dict[int, tuple[list, list[int]]]:
        """Per group of joined polygons: the corners around it, as (old polygon, old corner), and its polygons."""
        groups = defaultdict(list)
        for index in range(len(self.leader)):
            groups[self.find(index)].append(index)
        result = {}
        for lead, members in groups.items():
            if len(members) == 1:
                result[lead] = [(lead, corner) for corner in range(len(self.mesh.faces[lead]))], members
            else:
                result[lead] = self._around(members), members
        return result

    def _around(self, members) -> list:
        """Walk around polygons that belong together. Edges between them are gone."""
        inside, following = set(members), {}
        for index in members:
            face = self.mesh.faces[index]
            for corner, start in enumerate(face):
                end = face[(corner + 1) % len(face)]
                if sum(other in inside for *_ends, other in self.uses[_edge(start, end)]) > 1:
                    continue
                if start in following:
                    raise SceneError(_HOLE)  # the outline would touch itself
                following[start] = end, (index, corner)
        if not following:
            raise SceneError("Nothing would be left of this part. Delete it instead")
        start = vertex = next(iter(following))
        ring = []
        while True:
            vertex, corner = following.get(vertex, (None, None))
            if corner is None:
                raise SceneError(_HOLE)
            ring.append(corner)
            if vertex == start:
                break
            if len(ring) > len(following):
                raise SceneError(_HOLE)
        if len(ring) != len(following):
            raise SceneError(_HOLE)
        return ring


def _straight(points, before: int, vertex: int, after: int) -> bool:
    one, two = _sub(points[vertex], points[before]), _sub(points[after], points[vertex])
    bend = _cross(one, two)
    return (_dot3(bend, bend) <= _STRAIGHT ** 2 * _dot3(one, one) * _dot3(two, two)
            and _dot3(one, two) > 0.0)


def _drop(rings: dict, faces: dict, vertices, wanted, strict: bool) -> None:
    """Take points that only join two edges out of the outlines. ``wanted`` are the points to look at."""
    around = defaultdict(set)
    for key, face in faces.items():
        for vertex in face:
            around[vertex].add(key)
    edges = {_edge(a, b) for face in faces.values() for a, b in zip(face, face[1:] + face[:1])}
    for vertex in wanted:
        keys = around.get(vertex, ())
        beside = {other for key in keys for spot, item in enumerate(faces[key]) if item == vertex
                  for other in (faces[key][spot - 1], faces[key][(spot + 1) % len(faces[key])])}
        if not keys:
            continue
        fits = len(beside) == 2 and all(len(faces[key]) > 3 for key in keys) and _edge(*beside) not in edges
        if fits:
            for key in keys:  # the polygon keeps facing the same way
                old = _area_normal([vertices[item] for item in faces[key]])
                new = _area_normal([vertices[item] for item in faces[key] if item != vertex])
                fits = fits and _dot3(old, new) > 1e-9 * _dot3(old, old)
        if not fits:
            if strict:
                raise SceneError("Without that point a polygon would have no room left. Delete the polygon instead")
            continue
        edges -= {_edge(vertex, other) for other in beside}
        edges.add(_edge(*beside))
        for key in keys:
            spot = faces[key].index(vertex)
            del faces[key][spot], rings[key][spot]


def _finish(mesh: MeshData, merged: dict, rings: dict, faces: dict, once) -> None:
    """``once`` are the points that polygons used before; loose points stay."""
    keys = sorted(rings)
    sources = []
    for key in keys:  # the largest polygon passes on its material and smoothing
        members = merged[key][1]
        sources.append(key if len(members) == 1 else max(members, key=lambda index: _size(mesh, index)))
    same = defaultdict(int)
    for key in keys:
        same[frozenset(faces[key])] += 1
        if len(merged[key][1]) > 1:
            total = (0.0, 0.0, 0.0)
            spread = 0.0
            for index in merged[key][1]:
                own = _area_normal([mesh.vertices[item] for item in mesh.faces[index]])
                total, spread = _add(total, own), spread + math.sqrt(_dot3(own, own))
            if math.sqrt(_dot3(total, total)) <= 1e-6 * spread:
                raise SceneError("Those polygons fold back onto each other, so they cannot become one")
    if any(count > 1 for count in same.values()):
        raise SceneError("That would press parts of the model flat against each other")
    used = {vertex for face in faces.values() for vertex in face}
    keep = [index for index in range(len(mesh.vertices)) if index in used or index not in once]
    number = {index: spot for spot, index in enumerate(keep)}
    uv_maps = {name: [[corners[index][corner] for index, corner in rings[key]] for key in keys]
               for name, corners in mesh.uv_maps.items()}
    _rebuilt(mesh, [mesh.vertices[index] for index in keep],
             [tuple(number[item] for item in faces[key]) for key in keys], uv_maps, sources)


def _size(mesh: MeshData, index: int) -> float:
    normal = _area_normal([mesh.vertices[item] for item in mesh.faces[index]])
    return _dot3(normal, normal)


def remove(mesh: MeshData, mode: str, selected, keep_points: bool = False) -> int:
    """Take the selected points or edges away and close the surface. Returns how many went.

    Points that a removed row of edges ran through go too, and so do leftover points on a
    straight line. ``keep_points`` leaves all of them, as plain Remove does in 3ds Max.
    """
    if type(keep_points) is not bool:
        raise SceneError("Keep Points must be on or off")
    if mode not in ("vertex", "edge"):
        raise SceneError("Remove works on points and edges. Use Delete Polygons for polygons")
    uses = _edge_uses(mesh)
    outlines = _Outlines(mesh, uses)
    spokes = defaultdict(list)
    for edge in uses:
        for vertex in edge:
            spokes[vertex].append(edge)
    if mode == "edge":
        chosen = _picked_edges(uses, selected)
        inner = [edge for edge in chosen if len(uses[edge]) > 1]
        if not inner:
            raise SceneError("These edges lie on an open border. Delete their polygons instead")
        for edge in inner:
            outlines.join(edge)
        count = len(inner)
    else:
        chosen = _picked(len(mesh.vertices), selected, "points")
        for vertex in chosen:
            if len(spokes[vertex]) > 2:
                for edge in spokes[vertex]:
                    if len(uses[edge]) > 1:
                        outlines.join(edge)
        count = len(chosen)
    merged = outlines.merged()
    rings = {key: list(ring) for key, (ring, _members) in merged.items()}
    faces = {key: [mesh.faces[index][corner] for index, corner in ring] for key, ring in rings.items()}
    if mode == "vertex":
        _drop(rings, faces, mesh.vertices, chosen, True)
    else:
        if not keep_points:
            left = defaultdict(set)
            for face in faces.values():
                for a, b in zip(face, face[1:] + face[:1]):
                    left[a].add(b)
                    left[b].add(a)
            touched = {vertex for edge in inner for vertex in edge}
            wanted = []
            for vertex in sorted(touched):
                if len(left[vertex]) == 2:
                    before, after = left[vertex]
                    if len(spokes[vertex]) > 3 or _straight(mesh.vertices, before, vertex, after):
                        wanted.append(vertex)
            _drop(rings, faces, mesh.vertices, wanted, False)
    _finish(mesh, merged, rings, faces, set(spokes))
    return count
