# SPDX-License-Identifier: GPL-2.0-or-later
"""Simpler versions of a model with fewer triangles, for LOD models and physics shapes.

Points are only ever moved onto a neighbor, never to a new place, so a simpler model uses points,
UV corners and bone weights the full model already has. Every round measures how far each such move
would bend the surface (the quadric error of Garland and Heckbert) and makes the cheapest ones that
do not touch each other, which NumPy can do for many points at once.
"""

from __future__ import annotations

from itertools import chain

import numpy as np

from .smoothing import _welded
from .uv_unwrap import Cancelled

_BORDER, _SEAM = 10.0, 1.0  # how strongly open edges, and edges in the UV map, keep their line


class SimplifyError(ValueError):
    pass


def triangles_of(mesh, points=None):
    """(vertex triples, the polygon of each, the corner of the whole mesh for each triangle corner)."""
    from .gpu_viewport import _polygon_triangles
    points = np.asarray(mesh.vertices if points is None else points, dtype=float).reshape(-1, 3)
    counts = np.fromiter(map(len, mesh.faces), np.intp, len(mesh.faces))
    flat = np.fromiter(chain.from_iterable(mesh.faces), np.intp, int(counts.sum()))
    starts = np.cumsum(counts) - counts
    threes = np.flatnonzero(counts == 3)
    corners, owners = [starts[threes][:, None] + np.arange(3)], [threes]
    for index in np.flatnonzero(counts != 3).tolist():
        start = starts[index]
        cut = _polygon_triangles(points[flat[start:start + counts[index]]])
        corners.append(np.array(cut, dtype=np.intp).reshape(-1, 3) + start)
        owners.append(np.full(len(corners[-1]), index, dtype=np.intp))
    corners, owners = np.concatenate(corners), np.concatenate(owners)
    order = np.argsort(owners, kind="stable")
    corners, owners = corners[order], owners[order]
    return flat[corners], owners, corners


def count_triangles(mesh) -> int:
    return sum(map(len, mesh.faces)) - 2 * len(mesh.faces)


def _planes(normals, spots, weights):
    """Ten numbers per plane: the weighted square of the distance to it."""
    away = -(normals * spots).sum(axis=1)
    a, b, c = normals.T
    return np.column_stack((a * a, a * b, a * c, a * away, b * b, b * c, b * away, c * c, c * away, away * away)) * weights[:, None]


def _error(quadrics, spots):
    x, y, z = spots.T
    q = quadrics.T
    return np.maximum(0.0, q[0] * x * x + 2 * q[1] * x * y + 2 * q[2] * x * z + 2 * q[3] * x + q[4] * y * y
                      + 2 * q[5] * y * z + 2 * q[6] * y + q[7] * z * z + 2 * q[8] * z + q[9])


def _expand(starts, counts):
    """Every index of several runs in one list, and which run each belongs to."""
    owner = np.repeat(np.arange(len(starts)), counts)
    return np.arange(len(owner)) - np.repeat(np.cumsum(counts) - counts, counts) + starts[owner], owner


class Simplifier:
    """Takes triangles out of one model step by step; ``result`` can be asked for in between."""

    def __init__(self, mesh, points=None, cancelled=None, every_map=False):
        """``points`` are the vertices in the world, so a stretched object is judged by what is seen.

        LOD models only need the active UV map; with ``every_map`` the seams of all of them count.
        """
        if not mesh.faces:
            raise SimplifyError("This object has no polygons")
        self.mesh, self.cancelled = mesh, cancelled or (lambda: False)
        points = np.asarray(mesh.vertices if points is None else points, dtype=float).reshape(-1, 3)
        size = float(np.ptp(points, axis=0).max())
        if not np.isfinite(size) or size <= 0.0:
            raise SimplifyError("This object has no size")
        vertices, self.owner, corners = triangles_of(mesh, points)
        spots = _welded(points)
        _all, first = np.unique(spots, return_index=True)
        self.first = first
        self.points = (points[first] - points.min(axis=0)) / size
        tri = spots[vertices]
        self.maps = {
            name: np.array(list(chain.from_iterable(uv_faces)), dtype=float).reshape(-1, 2)[corners]
            for name, uv_faces in mesh.uv_maps.items() if every_map or name == mesh.active_uv_map}
        names = mesh.face_material_ids
        slots = {name: slot for slot, name in enumerate(dict.fromkeys(names))}
        slot = np.array([slots[name] for name in names], dtype=np.intp) if names else np.zeros(len(mesh.faces), np.intp)
        self.slot = slot[self.owner]
        # A wedge is one side of a point: the polygons there share their UV corner and material.
        keys = [tri.reshape(-1), np.repeat(self.slot, 3)]
        for uvs in self.maps.values():
            keys += list(np.rint(uvs.reshape(-1, 2) * 1e6).astype(np.int64).T)
        _unique, self.example, wedge = np.unique(np.column_stack(keys), axis=0, return_index=True, return_inverse=True)
        wedge = wedge.reshape(-1, 3)
        self.wedge_spot = tri.reshape(-1)[self.example]
        solid = (tri[:, 0] != tri[:, 1]) & (tri[:, 1] != tri[:, 2]) & (tri[:, 2] != tri[:, 0])
        # Two polygons on the same three points count once: the second would block every step there.
        kept = np.flatnonzero(solid)
        _same, one = np.unique(np.sort(tri[kept], axis=1), axis=0, return_index=True)
        kept = kept[np.sort(one)]
        if not len(kept):
            raise SimplifyError("This object has no surface")
        self.tri, self.wedge, self.owner, self.slot = tri[kept], wedge[kept], self.owner[kept], self.slot[kept]
        self.maps = {name: uvs.reshape(-1, 2)[self.example] for name, uvs in self.maps.items()}
        self.fixed = np.zeros(len(self.points), dtype=bool)
        used = np.unique(self.tri)
        for axis in range(3):  # viewers stretch every version to the size of the full model
            along = self.points[used, axis]
            self.fixed[used[[along.argmin(), along.argmax()]]] = True
        self.quadrics, self.weight = self._start_quadrics()
        self.random = np.random.default_rng(7)
        self.piece = self._pieces()

    def _normals(self, tri):
        a, b, c = (self.points[tri[:, index]] for index in range(3))
        return np.cross(b - a, c - a)

    def _sides(self):
        """Every triangle side as (from, to), sorted into undirected edges."""
        one = self.tri.reshape(-1)
        two = self.tri[:, [1, 2, 0]].reshape(-1)
        low, high = np.minimum(one, two), np.maximum(one, two)
        return one, two, low * len(self.points) + high

    def _start_quadrics(self):
        found, weight_at = np.zeros((len(self.points), 10)), np.zeros(len(self.points))
        normals = self._normals(self.tri)
        long = np.linalg.norm(normals, axis=1)
        flat = long <= 1e-18
        unit = normals / np.where(flat, 1.0, long)[:, None]
        planes = _planes(unit, self.points[self.tri[:, 0]], np.where(flat, 0.0, long / 2))
        for index in range(3):
            np.add.at(found, self.tri[:, index], planes)
            np.add.at(weight_at, self.tri[:, index], long / 2)
        one, two, key = self._sides()
        _keys, inverse, uses = np.unique(key, return_inverse=True, return_counts=True)
        inverse = inverse.reshape(-1)
        wedge_one, wedge_two = self.wedge.reshape(-1), self.wedge[:, [1, 2, 0]].reshape(-1)
        low_wedge = np.where(one < two, wedge_one, wedge_two)
        high_wedge = np.where(one < two, wedge_two, wedge_one)
        cut = np.zeros(len(uses), dtype=bool)
        for wedges in (low_wedge, high_wedge):
            least = np.full(len(uses), np.iinfo(np.intp).max)
            most = np.full(len(uses), -1)
            np.minimum.at(least, inverse, wedges)
            np.maximum.at(most, inverse, wedges)
            cut |= least != most
        weight = np.where(uses == 1, _BORDER, np.where(cut, _SEAM, 0.0))[inverse]
        some = np.flatnonzero(weight)
        along = self.points[two[some]] - self.points[one[some]]
        wall = np.cross(along, unit[some // 3])
        size = np.linalg.norm(wall, axis=1)
        good = size > 1e-12
        some, wall, size = some[good], wall[good], size[good]
        planes = _planes(wall / size[:, None], self.points[one[some]], weight[some] * size * size)
        np.add.at(found, one[some], planes)
        np.add.at(found, two[some], planes)
        return found, weight_at

    def _pieces(self):
        """The number of the loose piece of every point."""
        label = np.arange(len(self.points))
        while True:
            least = label[self.tri].min(axis=1)
            made = label.copy()
            for index in range(3):
                np.minimum.at(made, self.tri[:, index], least)
            made = made[made]
            if np.array_equal(made, label):
                return label
            label = made

    @property
    def count(self) -> int:
        return len(self.tri)

    def reduce(self, target: int, small: float = 0.0, bend: float = 1.0, progress=None):
        """Go down to about ``target`` triangles, or as far as the form allows.

        The surface may move by about ``bend``, and loose pieces below ``small`` may go. Both are
        shares of the size of the model.
        """
        target, start, share = max(1, int(target)), self.count, 0.25
        while self.count > target:
            if self.cancelled():
                raise Cancelled
            if progress is not None:
                progress(min(1.0, (start - self.count) / max(1, start - target)))
            if self._round(target, share, bend):
                continue
            if share < 1.0:
                share = min(1.0, share * 2.5)
                continue
            if not self._drop_piece(small):
                break

    def _round(self, target, share, bend) -> bool:
        points, tri = self.points, self.tri
        total = len(points)
        one, two, key = self._sides()
        keys, first, inverse, uses = np.unique(key, return_index=True, return_inverse=True, return_counts=True)
        inverse = inverse.reshape(-1)
        low, high = keys // total, keys % total
        around = np.bincount(tri.reshape(-1), minlength=total)
        edges_at = np.bincount(low, minlength=total) + np.bincount(high, minlength=total)
        border = np.zeros(total, dtype=bool)
        single = uses == 1
        border[low[single]] = border[high[single]] = True
        borders_at = np.bincount(low[single], minlength=total) + np.bincount(high[single], minlength=total)
        fixed = self.fixed.copy()
        odd = uses > 2
        fixed[low[odd]] = fixed[high[odd]] = True
        turned = np.bincount(inverse, weights=np.where(one < two, 1.0, -1.0), minlength=len(keys))
        odd = (uses == 2) & (turned != 0)  # neighbors that face opposite ways
        fixed[low[odd]] = fixed[high[odd]] = True
        fixed |= np.where(border, (edges_at != around + 1) | (borders_at != 2), edges_at != around)
        few = np.bincount(self.slot)
        rare = tri[few[self.slot] <= 8]  # no material may vanish
        fixed[rare.reshape(-1)] = True

        # Both directions of every edge, with the wedges at both ends on each of its (at most two) sides.
        wedge_one, wedge_two = self.wedge.reshape(-1), self.wedge[:, [1, 2, 0]].reshape(-1)
        low_wedge = np.where(one < two, wedge_one, wedge_two)
        high_wedge = np.where(one < two, wedge_two, wedge_one)
        order = np.argsort(inverse, kind="stable")
        begin = np.cumsum(uses) - uses
        left, right = order[begin], order[begin + np.minimum(uses, 2) - 1]
        wedges_at = np.bincount(self.wedge_spot[np.unique(self.wedge)], minlength=total)
        moves = []
        for gone, stay, gone_wedge, stay_wedge in ((low, high, low_wedge, high_wedge), (high, low, high_wedge, low_wedge)):
            a, b, c, d = gone_wedge[left], gone_wedge[right], stay_wedge[left], stay_wedge[right]
            fits = np.where(a == b, (c == d) & (wedges_at[gone] == 1), wedges_at[gone] == 2)
            left_over = around[gone] + around[stay] - 2 * uses
            fits &= ~fixed[gone] & (~border[gone] | single) & (left_over >= np.where(border[stay], 1, 3))
            some = np.flatnonzero(fits)
            moves.append(np.column_stack((gone[some], stay[some], a[some], c[some], b[some], d[some], uses[some])))
        moves = np.concatenate(moves)
        if not len(moves):
            return False
        cost = _error(self.quadrics[moves[:, 0]] + self.quadrics[moves[:, 1]], points[moves[:, 1]])
        near = cost <= bend * bend * (self.weight[moves[:, 0]] + self.weight[moves[:, 1]])
        moves, cost = moves[near], cost[near]
        if not len(moves):
            return False
        cost += 1e-9 * ((points[moves[:, 0]] - points[moves[:, 1]]) ** 2).sum(axis=1)  # on flat ground, short steps first
        best = np.full(total, np.inf)
        np.minimum.at(best, moves[:, 0], cost)
        ready = np.sort(best[np.isfinite(best)])
        limit = ready[min(len(ready) - 1, int(share * len(ready)))]
        cheap = cost <= limit
        moves, cost = moves[cheap], cost[cheap]

        # Triangles around the point that goes: none may flip over or fold shut.
        at = np.argsort(tri.reshape(-1), kind="stable") // 3
        begin = np.cumsum(around) - around
        index, move = _expand(begin[moves[:, 0]], around[moves[:, 0]])
        near = tri[at[index]]
        stay = moves[move, 1]
        keeps = (near != stay[:, None]).all(axis=1)
        near, move, stay = near[keeps], move[keeps], stay[keeps]
        before = self._normals(near)
        after = self._normals(np.where(near == moves[move, 0][:, None], stay[:, None], near))
        size_before, size_after = np.linalg.norm(before, axis=1), np.linalg.norm(after, axis=1)
        bad = ((before * after).sum(axis=1) < 0.2 * size_before * size_after) | (size_after < 1e-14)
        bad &= size_before > 1e-14
        wrong = np.zeros(len(moves), dtype=bool)
        wrong[move[bad]] = True
        # Both ends may share no more neighbors than the triangles between them, or the surface would pinch.
        ends = np.concatenate((np.column_stack((low, high)), np.column_stack((high, low))))
        ends = ends[np.argsort(ends[:, 0], kind="stable")]
        begin = np.cumsum(edges_at) - edges_at
        index, move = _expand(begin[moves[:, 0]], edges_at[moves[:, 0]])
        other, stay = ends[index, 1], moves[move, 1]
        wanted = np.minimum(other, stay) * total + np.maximum(other, stay)
        place = np.minimum(np.searchsorted(keys, wanted), len(keys) - 1)
        shared = np.bincount(move[(keys[place] == wanted) & (other != stay)], minlength=len(moves))
        wrong |= shared != moves[:, 6]
        moves, cost = moves[~wrong], cost[~wrong]
        if not len(moves):
            return False

        # One move for each point, then those whose surroundings do not touch a better one's.
        rank = np.lexsort((self.random.random(len(moves)), np.floor(np.log2(cost + 1e-30))))
        moves = moves[rank]
        _points, one_each = np.unique(moves[:, 0], return_index=True)
        moves = moves[np.sort(one_each)]
        index, move = _expand(begin[moves[:, 0]], edges_at[moves[:, 0]])
        ring, owner = np.concatenate((ends[index, 1], moves[:, 0])), np.concatenate((move, np.arange(len(moves))))
        leader = np.full(total, len(moves))
        np.minimum.at(leader, ring, owner)
        beaten = np.zeros(len(moves), dtype=bool)
        beaten[owner[leader[ring] != owner]] = True
        moves = moves[~beaten]
        gone = np.cumsum(moves[:, 6])
        moves = moves[:max(1, int(np.searchsorted(gone, self.count - target, side="left")) + 1)]

        while True:
            spot, wedge = np.arange(total), np.arange(len(self.wedge_spot))
            spot[moves[:, 0]] = moves[:, 1]
            wedge[moves[:, 2]] = moves[:, 3]
            wedge[moves[:, 4]] = moves[:, 5]
            made = spot[tri]
            keep = (made[:, 0] != made[:, 1]) & (made[:, 1] != made[:, 2]) & (made[:, 2] != made[:, 0])
            if len(moves) == 1 or (np.bincount(self.slot[keep], minlength=len(few)) > 0)[few > 0].all():
                break
            moves = moves[:1]
        self.quadrics[moves[:, 1]] += self.quadrics[moves[:, 0]]
        self.weight[moves[:, 1]] += self.weight[moves[:, 0]]
        self.tri, self.wedge = made[keep], wedge[self.wedge][keep]
        self.owner, self.slot = self.owner[keep], self.slot[keep]
        return True

    def _drop_piece(self, small) -> bool:
        """Leave out the smallest loose piece, when it is small enough to miss."""
        if small <= 0.0:
            return False
        piece = self.piece[self.tri[:, 0]]
        names, piece = np.unique(piece, return_inverse=True)
        if len(names) < 2:
            return False
        spots = self.points[self.tri]
        low, high = np.full((len(names), 3), np.inf), np.full((len(names), 3), -np.inf)
        np.minimum.at(low, piece, spots.min(axis=1))
        np.maximum.at(high, piece, spots.max(axis=1))
        size = np.linalg.norm(high - low, axis=1)
        held = np.zeros(len(names), dtype=bool)
        held[piece[self.fixed[self.tri].any(axis=1)]] = True
        for index in np.argsort(size, kind="stable").tolist():
            if size[index] > small:
                return False
            keep = piece != index
            if held[index] or len(np.unique(self.slot[keep])) < len(np.unique(self.slot)):
                continue
            self.tri, self.wedge, self.owner, self.slot = self.tri[keep], self.wedge[keep], self.owner[keep], self.slot[keep]
            return True
        return False

    def result(self):
        """(the model as it is now, for each of its vertices the vertex of the full model)."""
        from .scene import MeshData
        used, number = np.unique(self.tri, return_inverse=True)
        origins = self.first[used].tolist()
        mesh, owner = self.mesh, self.owner.tolist()
        uv_maps = {name: [[tuple(spot) for spot in face] for face in uvs[self.wedge].tolist()]
                   for name, uvs in self.maps.items()}
        made = MeshData([tuple(mesh.vertices[index]) for index in origins],
                        [tuple(face) for face in number.reshape(-1, 3).tolist()],
                        uv_maps, mesh.active_uv_map if uv_maps else None,
                        [mesh.face_material_ids[index] for index in owner] if mesh.face_material_ids else [],
                        [mesh.face_smoothing[index] for index in owner] if mesh.face_smoothing else [])
        return made, origins
