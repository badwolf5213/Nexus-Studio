# SPDX-License-Identifier: GPL-2.0-or-later
"""Laying a model out flat, the way Unwrap UVW of 3ds Max does.

A model is cut into pieces, along its seams or by the direction its polygons face. Every piece is
laid flat with as little stretch as possible: first keeping the angles, then the sizes. All pieces
keep the same scale, are turned to take little room and are packed into the texture square.

Nothing here knows about the scene or the window, so it can run in the background.
"""

from __future__ import annotations

from collections import defaultdict
import heapq
import math

import numpy as np

from .smoothing import FaceLayout, _welded, face_normals

SAME_UV = 1e-7  # corners closer than this are joined in the UV map
MOST_FACES = 100_000


class UnwrapError(ValueError):
    """The model cannot be laid out."""


class Cancelled(Exception):
    """The user pressed Cancel."""


def _quiet(_share, _text):
    pass


# -- edges -------------------------------------------------------------------

def _key(one, two):
    return (one, two) if one < two else (two, one)


def touching(mesh):
    """(the polygons as they touch, the number of every vertex in them).

    Many files keep separate points for polygons that meet. Points at the same spot count as one here.
    """
    spots = _welded(np.array(mesh.vertices, dtype=float).reshape(-1, 3))
    _unique, first = np.unique(spots, return_index=True)
    if len(first) == len(spots):
        return mesh.faces, range(len(spots))
    number = first[spots].tolist()
    faces = []
    for face in mesh.faces:
        made = tuple(number[vertex] for vertex in face)
        faces.append(made if len(set(made)) == len(made) else face)  # a polygon folded shut keeps its own points
    return faces, number


def edge_uses(faces) -> dict:
    """Every edge with the (polygon, corner) places where it starts."""
    uses = defaultdict(list)
    for index, face in enumerate(faces):
        for corner, (one, two) in enumerate(zip(face, (*face[1:], face[0]))):
            uses[(one, two) if one < two else (two, one)].append((index, corner))
    return uses


def _joined(faces, pair) -> bool:
    """Whether two polygons run along their common edge in opposite directions, as neighbors should."""
    (one, first), (two, second) = pair
    return faces[one][first] != faces[two][second]


def split_edges(faces, uvs, uses=None) -> set:
    """Edges between two polygons that lie apart in the UV map."""
    found = set()
    for edge, places in (uses or edge_uses(faces)).items():
        if len(places) != 2:
            if len(places) > 2:
                found.add(edge)
            continue
        (one, first), (two, second) = places
        here = {faces[one][first]: uvs[one][first],
                faces[one][(first + 1) % len(faces[one])]: uvs[one][(first + 1) % len(faces[one])]}
        there = {faces[two][second]: uvs[two][second],
                 faces[two][(second + 1) % len(faces[two])]: uvs[two][(second + 1) % len(faces[two])]}
        if any(abs(here[v][0] - there[v][0]) > SAME_UV or abs(here[v][1] - there[v][1]) > SAME_UV for v in edge):
            found.add(edge)
    return found


def pieces_of(faces, cuts, uses=None, only=None) -> list[list[int]]:
    """Groups of polygons that hang together without crossing a cut."""
    uses = uses or edge_uses(faces)
    near = defaultdict(list)
    for edge, places in uses.items():
        if len(places) == 2 and edge not in cuts and _joined(faces, places):
            one, two = places[0][0], places[1][0]
            near[one].append(two)
            near[two].append(one)
    left = [False] * len(faces)
    for index in (range(len(faces)) if only is None else only):
        left[index] = True
    groups = []
    for seed in range(len(faces)):
        if not left[seed]:
            continue
        left[seed], group, at = False, [seed], 0
        while at < len(group):
            for other in near[group[at]]:
                if left[other]:
                    left[other] = False
                    group.append(other)
            at += 1
        groups.append(sorted(group))
    return groups


# -- one piece ---------------------------------------------------------------

class Piece:
    """Some polygons as a surface of their own. A point on a cut is there once for each side."""

    def __init__(self, points, faces, group, cuts):
        self.group = group
        self.corners = [(index, corner) for index in group for corner in range(len(faces[index]))]
        number = {place: slot for slot, place in enumerate(self.corners)}
        parent = list(range(len(self.corners)))

        def root(item):
            while parent[item] != item:
                parent[item] = parent[parent[item]]
                item = parent[item]
            return item

        self.uses = edge_uses([faces[index] for index in group])
        self.inner = []  # (edge, one polygon, the other), counted inside the piece
        for edge, places in self.uses.items():
            if len(places) != 2 or edge in cuts or not _joined(
                    faces, [(group[index], corner) for index, corner in places]):
                continue
            (one, first), (two, second) = places
            face, other = faces[group[one]], faces[group[two]]
            a, b = number[group[one], first], number[group[one], (first + 1) % len(face)]
            c, d = number[group[two], (second + 1) % len(other)], number[group[two], second]
            parent[root(a)] = root(c)
            parent[root(b)] = root(d)
            self.inner.append((edge, one, two))
        roots = np.fromiter(map(root, range(len(parent))), np.intp, len(parent))
        _unique, first, self.spot = np.unique(roots, return_index=True, return_inverse=True)
        self.spot = self.spot.reshape(-1)
        self.count = len(first)
        self.vertex = np.array([faces[self.corners[slot][0]][self.corners[slot][1]] for slot in first], dtype=np.intp)
        self.points = points[self.vertex]
        starts, at = [], 0
        for index in group:
            starts.append(at)
            at += len(faces[index])
        self.starts = starts
        self.faces = [self.spot[start:start + len(faces[index])].tolist() for start, index in zip(starts, group)]
        borders = sum(map(len, self.faces)) - 2 * len(self.inner)
        edges = len(self.inner) + borders
        self.is_disk = borders > 0 and self.count - edges + len(group) == 1

    def triangles(self) -> np.ndarray:
        from .gpu_viewport import _polygon_triangles
        found = []
        for face in self.faces:
            if len(face) == 3:
                found.append(face)
            else:
                found += [[face[a], face[b], face[c]] for a, b, c in
                          _polygon_triangles(self.points[face])]
        return np.array(found, dtype=np.intp).reshape(-1, 3)


def _extra_cuts(points, faces, piece, normals) -> set:
    """More cuts for a piece that is closed, or has a hole or a tunnel, so that it can lie flat."""
    group, near = piece.group, defaultdict(list)
    middles = np.array([points[list(faces[index])].mean(axis=0) for index in group])
    for edge, one, two in piece.inner:
        bend = 1.0 - float(normals[group[one]] @ normals[group[two]])
        away = float(np.linalg.norm(middles[one] - middles[two]))
        near[one].append((two, edge, away * (1.0 + 4.0 * bend)))
        near[two].append((one, edge, away * (1.0 + 4.0 * bend)))
    # The shortest ways from the first polygon to all others stay whole. What they never cross can be cut.
    reached, whole, queue = {}, set(), [(0.0, 0, 0, None)]
    while queue:
        far, _tie, index, edge = heapq.heappop(queue)
        if index in reached:
            continue
        reached[index] = far
        if edge is not None:
            whole.add(edge)
        for other, crossed, step in near[index]:
            if other not in reached:
                heapq.heappush(queue, (far + step, other, other, crossed))
    cut = {edge for edge, _one, _two in piece.inner} - whole
    ends = defaultdict(set)
    for edge in cut:
        for vertex in edge:
            ends[vertex].add(edge)
    inside = {edge for edge, _one, _two in piece.inner}
    rim = {vertex for edge in piece.uses if edge not in inside for vertex in edge}
    loose = [vertex for vertex, edges in ends.items() if len(edges) == 1 and vertex not in rim]
    while loose:  # a cut that ends in the middle of the surface is not needed
        vertex = loose.pop()
        if len(ends[vertex]) != 1:
            continue
        edge = ends[vertex].pop()
        cut.discard(edge)
        other = edge[0] if edge[1] == vertex else edge[1]
        ends[other].discard(edge)
        if len(ends[other]) == 1 and other not in rim:
            loose.append(other)
    if cut or rim:
        return cut
    return _slit(points, piece)


def _slit(points, piece) -> set:
    """One cut across a closed surface, between two points far apart."""
    near = defaultdict(list)
    for one, two in piece.uses:
        size = float(np.linalg.norm(points[one] - points[two]))
        near[one].append((two, size))
        near[two].append((one, size))

    def ways(start):
        reached, queue = {}, [(0.0, start, None)]
        while queue:
            far, vertex, before = heapq.heappop(queue)
            if vertex in reached:
                continue
            reached[vertex] = far, before
            for other, size in near[vertex]:
                if other not in reached:
                    heapq.heappush(queue, (far + size, other, vertex))
        return reached

    first = ways(int(piece.vertex[0]))
    start = max(first, key=lambda vertex: (first[vertex][0], -vertex))
    found = ways(start)
    vertex = max(found, key=lambda item: (found[item][0], -item))
    cut = set()
    while found[vertex][1] is not None:
        cut.add(_key(vertex, found[vertex][1]))
        vertex = found[vertex][1]
    return cut


# -- laying flat ---------------------------------------------------------------

class _Solver:
    """Solves the equations of a surface exactly, for as many right sides as needed.

    The points are put in rings around one of them. A ring only touches the one before and the one
    after it, so the work is a chain of small full matrices.
    """

    def __init__(self, count, rows, columns, values, diagonal, free):
        self.free = np.flatnonzero(free)
        number = np.full(count, -1)
        number[self.free] = np.arange(len(self.free))
        rows, columns, inside = number[rows], number[columns], free[rows] & free[columns]
        rows, columns, values = rows[inside], columns[inside], values[inside]
        ring = self._rings(len(self.free), rows, columns)
        sizes, blocks, block, size = np.bincount(ring), np.zeros(int(ring.max()) + 1, dtype=np.intp), 0, 0
        for index, here in enumerate(sizes.tolist()):
            if size and size + here > 48:
                block, size = block + 1, 0
            blocks[index], size = block, size + here
        owner = blocks[ring]
        self.order = np.argsort(owner, kind="stable")
        self.bounds = np.concatenate(([0], np.cumsum(np.bincount(owner))))
        place = np.empty(len(owner), dtype=np.intp)
        place[self.order] = np.arange(len(owner)) - self.bounds[owner[self.order]]
        rows = np.concatenate((rows, np.arange(len(owner))))
        columns = np.concatenate((columns, np.arange(len(owner))))
        values = np.concatenate((values, diagonal[self.free]))
        keep = owner[rows] >= owner[columns]
        rows, columns, values = rows[keep], columns[keep], values[keep]
        kind = 2 * owner[rows] + (owner[rows] == owner[columns])  # what links a block to the one before comes first
        turn = np.argsort(kind, kind="stable")
        rows, columns, values = rows[turn], columns[turn], values[turn]
        ends = np.searchsorted(kind[turn], np.arange(2 * (block + 1) + 1))
        widths = np.diff(self.bounds)
        self.inverse, self.link = [], []
        for index, width in enumerate(widths.tolist()):
            part = slice(ends[2 * index + 1], ends[2 * index + 2])
            own = np.zeros((width, width), dtype=values.dtype)
            np.add.at(own, (place[rows[part]], place[columns[part]]), values[part])
            link = None
            if index:
                part = slice(ends[2 * index], ends[2 * index + 1])
                link = np.zeros((width, int(widths[index - 1])), dtype=values.dtype)
                np.add.at(link, (place[rows[part]], place[columns[part]]), values[part])
                own -= link @ self.inverse[-1] @ link.conj().T
            self.link.append(link)
            self.inverse.append(np.linalg.inv(own))

    @staticmethod
    def _rings(count, rows, columns) -> np.ndarray:
        turn = np.argsort(rows, kind="stable")
        near, starts = columns[turn], np.searchsorted(rows[turn], np.arange(count + 1))
        near, starts = near.tolist(), starts.tolist()

        def around(first, ring):
            ring[first], queue = 0, [first]
            for item in queue:
                for other in near[starts[item]:starts[item + 1]]:
                    if ring[other] < 0:
                        ring[other] = ring[item] + 1
                        queue.append(other)
            return queue

        ring, trial = [-1] * count, [-1] * count
        for item in range(count):
            if ring[item] < 0:
                around(around(item, trial)[-1], ring)  # from one end to the other the rings are narrow
        return np.array(ring, dtype=np.intp)

    def __call__(self, right) -> np.ndarray:
        right, bounds = right[self.free][self.order], self.bounds
        parts = [right[one:two] for one, two in zip(bounds, bounds[1:])]
        for index in range(1, len(parts)):
            parts[index] = parts[index] - self.link[index] @ (self.inverse[index - 1] @ parts[index - 1])
        parts[-1] = self.inverse[-1] @ parts[-1]
        for index in range(len(parts) - 2, -1, -1):
            parts[index] = self.inverse[index] @ (parts[index] - self.link[index + 1].conj().T @ parts[index + 1])
        result = np.empty(len(right), dtype=complex)
        result[self.order] = np.concatenate(parts)
        return result


class _Flat:
    """The equations of one piece. Places in the UV map are complex numbers."""

    def __init__(self, points, triangles):
        self.count, self.triangles = len(points), triangles
        a, b, c = (points[triangles[:, index]] for index in range(3))
        size = max(float(np.ptp(points, axis=0).max()), 1e-12)
        long = np.maximum(np.linalg.norm(b - a, axis=1), 1e-9 * size)
        along = (b - a) / long[:, None]
        x = np.einsum("ij,ij->i", c - a, along)
        y = np.linalg.norm(c - a - x[:, None] * along, axis=1)
        y = np.maximum(y, 1e-6 * long)  # a sliver still needs a height
        rest = np.column_stack((np.zeros_like(long), long, x + 1j * y))
        self.area = 0.5 * long * y
        # For the edge from corner i to corner i + 1: its rest form, and the cotangent of the corner across.
        self.edges = np.column_stack([rest[:, (i + 1) % 3] - rest[:, i] for i in range(3)])
        weights = []
        for i in range(3):
            across = rest[:, (i + 2) % 3]
            one, two = rest[:, i] - across, rest[:, (i + 1) % 3] - across
            weights.append((one * two.conj()).real / (2.0 * self.area))
        self.weights = np.clip(0.5 * np.column_stack(weights), -50.0, 50.0)
        self.start = np.concatenate([triangles[:, i] for i in range(3)])
        self.end = np.concatenate([triangles[:, (i + 1) % 3] for i in range(3)])
        self.flat_weights = self.weights.T.reshape(-1)

    def _sum(self, places, values):
        return (np.bincount(places, values.real, self.count) + 1j * np.bincount(places, values.imag, self.count))

    def _solver(self, free, weights, turn=0.0):
        """The equations with some places held. ``turn`` rewards area, so the angles count and not the size."""
        rows, columns = np.concatenate((self.start, self.end)), np.concatenate((self.end, self.start))
        values = np.concatenate((-weights + turn, -weights - turn) if turn else (-weights, -weights))
        diagonal = np.bincount(rows, np.concatenate((weights, weights)), self.count)
        solve = _Solver(self.count, rows, columns, values, diagonal, free)

        def solved(z, right=None):
            """``z`` with new places for the free points."""
            pull = -self._sum(rows, values * np.where(free, 0.0, z)[columns])
            made = z.copy()
            made[free] = solve(pull if right is None else pull + right)
            return made
        return solved

    def keep_angles(self, pins) -> np.ndarray:
        """Least squares conformal maps: the shape of every triangle, held at two points."""
        one, two, apart = pins
        z = np.zeros(self.count, dtype=complex)
        z[two] = apart
        free = np.ones(self.count, dtype=bool)
        free[[one, two]] = False
        return self._solver(free, self.flat_weights, 0.5j)(z)

    def on_a_circle(self, rim) -> np.ndarray:
        """Never folds, however odd the piece is, but stretches it: the rim goes on a circle."""
        order, sizes = rim
        turn = np.concatenate(([0.0], np.cumsum(sizes)[:-1])) / max(float(np.sum(sizes)), 1e-12)
        z = np.zeros(self.count, dtype=complex)
        z[order] = math.sqrt(float(self.area.sum()) / math.pi) * np.exp(2j * math.pi * turn)
        free = np.ones(self.count, dtype=bool)
        free[order] = False
        return self._solver(free, np.ones_like(self.flat_weights))(z) if free.any() else z

    def signed(self, z) -> np.ndarray:
        a, b, c = (z[self.triangles[:, index]] for index in range(3))
        return 0.5 * ((b - a).conj() * (c - a)).imag

    def even_out(self, z, rounds, held=None, check=lambda: None) -> np.ndarray:
        """As rigid as possible: turn every triangle to where it is, then let them agree on the sizes."""
        free = np.ones(self.count, dtype=bool)
        if held is not None and held.any():
            free &= ~held
        else:
            free[int(np.argmin(np.abs(z - z.mean())))] = False
        if not free.any():
            return z
        solved = self._solver(free, self.flat_weights)
        for _ in range(rounds):
            check()
            now = np.column_stack([z[self.triangles[:, (i + 1) % 3]] - z[self.triangles[:, i]] for i in range(3)])
            turn = (self.weights * now * self.edges.conj()).sum(axis=1)
            size = np.abs(turn)
            turn = np.where(size > 1e-15, turn / np.where(size > 1e-15, size, 1.0), 1.0)
            flow = (self.weights * turn[:, None] * self.edges).T.reshape(-1)
            right = self._sum(self.end, flow) - self._sum(self.start, flow)
            new = solved(z, right)
            moved = float(np.abs(new - z).max())
            z = new
            if moved < 1e-5 * max(float(np.abs(z - z.mean()).max()), 1e-12):
                break
        return z


def _border(piece) -> tuple[np.ndarray, np.ndarray]:
    """The edges around a piece: (where they start, where they end)."""
    start = np.array([spot for face in piece.faces for spot in face], dtype=np.intp)
    end = np.array([spot for face in piece.faces for spot in face[1:] + face[:1]], dtype=np.intp)
    keys = np.minimum(start, end) * piece.count + np.maximum(start, end)
    _unique, back, uses = np.unique(keys, return_inverse=True, return_counts=True)
    alone = uses[back.reshape(-1)] == 1
    return start[alone], end[alone]


def _rim(piece):
    """The border of a piece in order: (its points, the length of the edge after each)."""
    start, end = _border(piece)
    after = dict(zip(start.tolist(), end.tolist()))
    if not after or len(after) != len(start):
        return None
    first = min(after)
    order, at = [first], after[first]
    while at != first and at in after and len(order) <= len(after):
        order.append(at)
        at = after[at]
    if at != first or len(order) != len(after):
        return None
    spots = piece.points[order]
    return np.array(order, dtype=np.intp), np.linalg.norm(np.roll(spots, -1, axis=0) - spots, axis=1)


def _laid(piece, normals, check) -> tuple[np.ndarray, bool]:
    """A piece laid flat in the size it has: (a complex number for every point, whether it came out clean)."""
    points = piece.points
    own = normals[piece.group]
    middle = own.mean(axis=0)
    size = float(np.linalg.norm(middle))
    if size > 1e-6 and float((own @ (middle / size)).min()) > 1.0 - 1e-9:
        return _projected(points, middle / size), True
    triangles = piece.triangles()
    flat = _Flat(points, triangles)
    if not piece.is_disk:
        return _projected(points, middle / size if size > 1e-6 else np.array((0.0, 0.0, 1.0))), False
    rim = _rim(piece)
    ring = rim[0] if rim is not None else np.arange(len(points))
    centered = points[ring] - points[ring].mean(axis=0)
    one = int(ring[np.argmax((centered ** 2).sum(axis=1))])
    gaps = np.linalg.norm(points[ring] - points[one], axis=1)
    two = int(ring[np.argmax(gaps)])
    whole = float(flat.area.sum())

    def sized(z):
        now = float(np.abs(flat.signed(z)).sum())
        return z * math.sqrt(whole / now) if now > 1e-15 else z

    best, drafts = None, []

    def clean(made):
        nonlocal best
        if not np.isfinite(made).all():
            return False
        wrong = float(np.abs(np.minimum(flat.signed(made), 0.0)).sum()) / max(whole, 1e-15)
        if best is None or wrong < best[1] - 1e-9:
            best = made, wrong
        return wrong <= 1e-9

    for name in ("angles", "circle"):
        check()
        if name == "circle" and rim is None:
            continue
        try:
            z = sized(flat.keep_angles((one, two, float(gaps.max()))) if name == "angles" else flat.on_a_circle(rim))
            made = flat.even_out(z, 60, check=check)
        except np.linalg.LinAlgError:
            continue
        drafts.append(z)
        if clean(made):
            return made, _even(flat, made)
    if best is None or best[1] > 1e-4:  # a draft is stretched more, but may not fold
        for z in drafts:
            if clean(z):
                return z, _even(flat, z)
    if best is None:
        return _projected(points, middle / size if size > 1e-6 else np.array((0.0, 0.0, 1.0))), False
    return best[0], best[1] < 1e-4 and _even(flat, best[0])


def _even(flat, z) -> bool:
    """Whether the polygons kept about the size they have on the model."""
    return float(np.abs(np.abs(flat.signed(z)) - flat.area).sum()) < 0.6 * float(flat.area.sum())


def _projected(points, normal) -> np.ndarray:
    """Seen straight from the front."""
    side = np.eye(3)[int(np.argmin(np.abs(normal)))]
    across = np.cross(side, normal)
    across /= np.linalg.norm(across)
    return points @ across + 1j * (points @ np.cross(normal, across))


# -- choosing the pieces ---------------------------------------------------------

def by_direction(points, faces, normals, areas, angle, seams, uses, check=lambda: None) -> list[list[int]]:
    """Flatten Mapping: polygons that face about the same way and touch become one piece."""
    near = defaultdict(list)
    for edge, places in uses.items():
        if len(places) == 2 and edge not in seams and _joined(faces, places):
            size = float(np.linalg.norm(points[edge[0]] - points[edge[1]]))
            near[places[0][0]].append((places[1][0], size))
            near[places[1][0]].append((places[0][0], size))
    limit = math.cos(math.radians(angle)) - 1e-9
    owner = np.full(len(faces), -1)
    ways, sizes = [], []
    for seed in np.argsort(-areas, kind="stable").tolist():
        if owner[seed] >= 0:
            continue
        check()
        number, way = len(ways), normals[seed]
        owner[seed], queue, at = number, [seed], 0
        while at < len(queue):
            for other, _size in near[queue[at]]:
                if owner[other] < 0 and float(normals[other] @ way) >= limit:
                    owner[other] = number
                    queue.append(other)
            at += 1
        total = (normals[queue] * areas[queue, None]).sum(axis=0)
        length = float(np.linalg.norm(total))
        ways.append(total / length if length > 1e-15 else way)
        sizes.append(float(areas[queue].sum()))
    # Crumbs join the neighbor they share the longest border with, if they do not face away from it.
    members = defaultdict(list)
    for index, number in enumerate(owner.tolist()):
        members[number].append(index)
    small = 0.004 * max(sum(sizes), 1e-15)
    for number in sorted(range(len(sizes)), key=lambda item: sizes[item]):
        if sizes[number] >= small:
            break
        border = defaultdict(float)
        for index in members[number]:
            for other, size in near[index]:
                if owner[other] != number:
                    border[int(owner[other])] += size
        for other in sorted(border, key=lambda item: -border[item]):
            if min(float(normals[index] @ ways[other]) for index in members[number]) > 0.2:
                for index in members[number]:
                    owner[index] = other
                members[other] += members.pop(number)
                sizes[other] += sizes[number]
                break
    return [sorted(group) for _number, group in sorted(members.items())]


# -- packing -------------------------------------------------------------------

def pack_boxes(sizes, padding: float, allow_rotation: bool = True):
    """Fit boxes into the unit square at one common scale: (scale, [(x, y, turned)]), or ``None``."""
    order = sorted(range(len(sizes)), key=lambda item: (-sizes[item][1], -sizes[item][0], item))
    inner = 1.0 - 2.0 * padding
    if inner <= 0.0:
        return None

    def place(scale):
        x, y, row = padding, padding, 0.0
        places = [None] * len(sizes)
        for item in order:
            width, height = sizes[item]
            choices = [(width, height, False)]
            if allow_rotation and abs(width - height) > 1e-12:
                choices.append((height, width, True))
            fitting = [choice for choice in choices if x + choice[0] * scale <= 1.0 - padding + 1e-12
                       and y + max(row, choice[1] * scale) <= 1.0 - padding + 1e-12]
            if fitting:
                wide, high, turned = min(fitting, key=lambda choice: (max(row, choice[1] * scale),
                                                                       x + choice[0] * scale, choice[2]))
            else:
                x, y, row = padding, y + row + padding, 0.0
                fitting = [choice for choice in choices if x + choice[0] * scale <= 1.0 - padding + 1e-12
                           and y + choice[1] * scale <= 1.0 - padding + 1e-12]
                if not fitting:
                    return None
                wide, high, turned = min(fitting, key=lambda choice: (choice[1], choice[0], choice[2]))
            places[item] = x, y, turned
            x += wide * scale + padding
            row = max(row, high * scale)
        return places

    low, best = 0.0, None
    high = min(inner / max(size[0] for size in sizes), inner / max(size[1] for size in sizes))
    for _ in range(48):
        middle = (low + high) * 0.5
        places = place(middle)
        if places is None:
            high = middle
        else:
            low, best = middle, places
    return None if best is None or low <= 1e-12 else (low, best)


def _upright(z, edges) -> np.ndarray:
    """Turned so that its box is as small as possible, and lying down."""
    sizes = np.abs(edges)
    long = edges[np.argsort(-sizes)[:48]]
    long = long[np.abs(long) > 1e-12]
    angles = np.concatenate((np.angle(long), np.radians(np.arange(0.0, 90.0, 5.0)))) % (math.pi / 2)
    if len(z) > 3000:  # only the outer points count
        ways = np.exp(1j * np.radians(np.arange(0.0, 360.0, 2.0)))
        z_far = z[np.unique(np.argmax((z[:, None] * ways[None].conj()).real, axis=0))]
    else:
        z_far = z
    turned = z_far[None] * np.exp(-1j * angles)[:, None]
    boxes = np.ptp(turned.real, axis=1) * np.ptp(turned.imag, axis=1)
    z = z * np.exp(-1j * angles[int(np.argmin(boxes * (1.0 + 1e-9 * np.arange(len(boxes)))))])
    return z if np.ptp(z.real) >= np.ptp(z.imag) else z * 1j


_COLUMNS = 512


def _pack_outlines(shapes, padding):
    """Drop the pieces onto each other by their outlines: (scale, [(turn, x, y)]), or ``None``.

    Long and bent pieces fit together much better this way than as boxes.
    """
    gap = max(1, math.ceil(padding * _COLUMNS))
    turned = [[z * turn for turn in (1, 1j, -1, -1j)] for z in shapes]
    turned = [[z - z.real.min() - 1j * z.imag.min() for z in ways] for ways in turned]
    order = sorted(range(len(shapes)), key=lambda item: -max(np.ptp(shapes[item].real), np.ptp(shapes[item].imag)))
    room = _COLUMNS - gap  # the gap on the right of every piece is the border on the left of the next

    def place(scale):
        top = np.full(room, float(gap))
        places = [None] * len(shapes)
        for item in order:
            best = None
            for way, z in enumerate(turned[item]):
                spot = z * scale * _COLUMNS
                wide = int(spot.real.max()) + 1 + gap
                if wide > room or float(spot.imag.max()) + 2 * gap > _COLUMNS:
                    continue
                column = spot.real.astype(np.intp)
                low, high = np.full(wide, np.inf), np.full(wide, -np.inf)
                np.minimum.at(low, column, spot.imag)
                np.maximum.at(high, column, spot.imag)
                for _step in range(gap):  # the empty border on the right
                    low[1:], high[1:] = np.minimum(low[1:], low[:-1]), np.maximum(high[1:], high[:-1])
                rest = np.lib.stride_tricks.sliding_window_view(top, wide)
                lift = (rest - low).max(axis=1)
                peak = lift + float(high.max())
                empty = (lift[:, None] + low - rest).sum(axis=1)
                cost = np.maximum(peak - _COLUMNS * 0.02, 0.0) * wide * 0.5 + empty
                cost[peak + gap > _COLUMNS] = np.inf
                x = int(np.argmin(cost))
                if np.isfinite(cost[x]) and (best is None or cost[x] < best[0]):
                    best = float(cost[x]), way, x, float(lift[x]), wide, high
            if best is None:
                return None
            _cost, way, x, lift, wide, high = best
            top[x:x + wide] = np.maximum(top[x:x + wide], lift + high + gap)
            places[item] = way, (x + gap) / _COLUMNS, lift / _COLUMNS
        return places

    whole = max(max(float(np.ptp(z.real)), float(np.ptp(z.imag))) for z in shapes)
    low, high, best = 0.0, 1.0 / whole, None
    for _ in range(11):
        middle = (low + high) * 0.5
        places = place(middle)
        if places is None:
            high = middle
        else:
            low, best = middle, places
    return None if best is None else (low, best)


def _packed(laid, borders, padding) -> list[np.ndarray]:
    """All pieces in the texture square, at one scale. ``borders`` are the (start, end) points of their outlines."""
    padding = min(padding, 0.2 / math.sqrt(len(laid)))  # many small pieces need the room themselves
    whole = max(max(float(np.ptp(z.real)), float(np.ptp(z.imag))) for z in laid)
    if whole <= 1e-15:
        raise UnwrapError("This model has no surface to lay flat")
    sizes = [(max(float(np.ptp(z.real)), 1e-7 * whole), max(float(np.ptp(z.imag)), 1e-7 * whole)) for z in laid]
    found = pack_boxes(sizes, padding)
    if len(laid) <= 400:
        outlines = []
        for z, (start, end) in zip(laid, borders):
            steps = np.ceil(np.abs(z[end] - z[start]) / whole * 2.0 * _COLUMNS).astype(np.intp) + 1
            first = np.repeat(np.cumsum(steps) - steps, steps)
            share = (np.arange(int(steps.sum())) - first) / np.repeat(steps, steps)
            outlines.append(np.repeat(z[start], steps) + share * np.repeat(z[end] - z[start], steps))
        better = _pack_outlines(outlines, padding)
        if better is not None and (found is None or better[0] > 1.02 * found[0]):
            scale, places = better
            result = []
            for z, line, (way, x, y) in zip(laid, outlines, places):
                z, line = z * 1j ** way, line * 1j ** way
                result.append((z - line.real.min() - 1j * line.imag.min()) * scale + x + 1j * y)
            return result
    if found is None:
        raise UnwrapError("The pieces do not fit into the texture square")
    scale, places = found
    result = []
    for z, (_width, height), (x, y, turned) in zip(laid, sizes, places):
        z = (z - z.real.min() - 1j * z.imag.min()) * scale
        if turned:
            z = z * 1j + height * scale
        result.append(z + x + 1j * y)
    return result


# -- the tools -----------------------------------------------------------------

def unwrap(mesh, seams=(), *, automatic: bool, angle: float = 60.0, padding: float = 0.01, progress=_quiet,
           cancelled=lambda: False):
    """Lay the whole model out: (UV corners of every polygon, {"pieces", "added", "folded"}).

    ``automatic`` cuts by direction and also along the seams. Otherwise only the seams count, and a
    piece that cannot lie flat gets the extra cuts it needs.
    """
    if not mesh.faces:
        raise UnwrapError("This model has no polygons to lay flat")
    if len(mesh.faces) > MOST_FACES:
        raise UnwrapError(f"Unwrapping works on models with up to {MOST_FACES:,} polygons. "
                          f"This one has {len(mesh.faces):,}")

    def check():
        if cancelled():
            raise Cancelled()

    progress(0.02, "Looking at the model")
    points = np.array(mesh.vertices, dtype=float).reshape(-1, 3)
    faces, number = touching(mesh)
    layout, uses = FaceLayout(faces), edge_uses(faces)
    seams = {_key(number[one], number[two]) for one, two in seams}
    normals = face_normals(points, layout)
    areas = _areas(points, layout)
    check()
    if automatic:
        groups = by_direction(points, faces, normals, areas, angle, seams, uses, check)
    else:
        groups = pieces_of(faces, seams, uses)
    todo, laid, borders, kept, added, folded = [(group, seams) for group in groups], [], [], [], 0, 0
    total, done = len(faces), 0
    while todo:
        check()
        group, cuts = todo.pop(0)
        progress(0.1 + 0.8 * done / total, "Laying the pieces flat")
        piece = Piece(points, faces, group, cuts)
        if not piece.is_disk:
            extra = _extra_cuts(points, faces, piece, normals)
            if extra:
                piece = Piece(points, faces, group, cuts | extra)
                added += 1
        z, clean = _laid(piece, normals, check)
        folded += not clean
        edges = np.concatenate([np.roll(z[face], -1) - z[face] for face in piece.faces])
        laid.append(_upright(z, edges))
        borders.append(_border(piece))
        kept.append(piece)
        done += len(group)
    progress(0.92, "Packing the pieces")
    result = [None] * len(faces)
    for piece, z in zip(kept, _packed(laid, borders, padding)):
        for index, face in zip(piece.group, piece.faces):
            result[index] = [(float(z[spot].real), float(z[spot].imag)) for spot in face]
    progress(1.0, "Done")
    return result, {"pieces": len(kept), "added": added, "folded": folded}


def _areas(points, layout) -> np.ndarray:
    corner = points[layout.corners]
    first = np.repeat(corner[layout.starts], layout.counts, axis=0)
    after = np.arange(1, len(corner) + 1)
    after[layout.starts + layout.counts - 1] = layout.starts
    parts = np.cross(corner - first, corner[after] - first)
    return 0.5 * np.linalg.norm(np.add.reduceat(parts, layout.starts, axis=0), axis=1)


def relax(mesh, uvs, chosen=None, *, rounds: int = 10, hold_border: bool = False, progress=_quiet,
          cancelled=lambda: False):
    """Relax Tool: take the stretch out of the UV map, for the chosen polygons or for all of them.

    Points shared with polygons that were not chosen stay where they are. Every piece keeps its
    place and its size.
    """
    faces = touching(mesh)[0]
    uses = edge_uses(faces)
    cuts = split_edges(faces, uvs, uses)
    chosen = set(range(len(faces)) if chosen is None else chosen)
    if not chosen:
        raise UnwrapError("Select some polygons in the UV Editor first")

    def check():
        if cancelled():
            raise Cancelled()

    points = np.array(mesh.vertices, dtype=float).reshape(-1, 3)
    result = [list(corners) for corners in uvs]
    groups = [group for group in pieces_of(faces, cuts, uses) if chosen.intersection(group)]
    for number, whole in enumerate(groups):
        progress(number / len(groups), "Relaxing")
        check()
        group = [index for index in whole if index in chosen]
        piece = Piece(points, faces, group, cuts)
        z = np.zeros(piece.count, dtype=complex)
        z[piece.spot] = [complex(*uvs[index][corner]) for index, corner in piece.corners]
        held = np.zeros(piece.count, dtype=bool)
        if len(group) < len(whole):
            others = {(faces[index][corner], uvs[index][corner]) for index in whole if index not in chosen
                      for corner in range(len(faces[index]))}
            for slot, (index, corner) in zip(piece.spot, piece.corners):
                held[slot] |= (faces[index][corner], uvs[index][corner]) in others
        if hold_border:
            inner = {edge for edge, _one, _two in piece.inner}
            for index in group:
                for one, two in zip(faces[index], (*faces[index][1:], faces[index][0])):
                    if _key(one, two) not in inner:
                        held |= np.isin(piece.vertex, (one, two))
        triangles = piece.triangles()
        flat = _Flat(piece.points, triangles)
        now = flat.signed(z)
        size, real = float(np.abs(now).sum()), float(flat.area.sum())
        if size <= 1e-15 or real <= 1e-15:
            continue  # squashed to a line: only a new unwrap helps
        back = float(now.sum()) < 0.0  # a mirrored piece stays mirrored
        scale = math.sqrt(size / real)
        w = (z.conj() if back else z) / scale
        made = flat.even_out(w, rounds, held, check)
        if not held.any():
            made = made + (w.mean() - made.mean())
        made = made * scale
        made = made.conj() if back else made
        if not np.isfinite(made).all():
            continue
        for slot, (index, corner) in zip(piece.spot, piece.corners):
            if not held[slot]:
                result[index][corner] = float(made[slot].real), float(made[slot].imag)
    return result


def stitch(mesh, uvs, edge):
    """Join two pieces along an edge they share: (new UV corners, the edges that are joined now).

    The smaller piece moves, turns and changes size until its edge lies on the other one.
    """
    faces, number = touching(mesh)
    uses, edge = edge_uses(faces), _key(number[edge[0]], number[edge[1]])
    places = uses.get(edge, ())
    if len(places) != 2:
        raise UnwrapError("Only one polygon uses that edge, so there is nothing to join it to")
    if not _joined(faces, places):
        raise UnwrapError("One of the polygons at that edge is inside out. Flip it first")
    cuts = split_edges(faces, uvs, uses)
    if edge not in cuts:
        raise UnwrapError("Those polygons are joined already")
    groups = pieces_of(faces, cuts, uses)
    owner = {index: number for number, group in enumerate(groups) for index in group}
    one, two = places
    if owner[one[0]] == owner[two[0]]:
        raise UnwrapError("Both sides of that edge belong to the same piece. Joining them would fold it over itself")

    def extent(group):
        spots = np.array([spot for index in group for spot in uvs[index]])
        return float(np.prod(np.ptp(spots, axis=0))), len(group)

    if extent(groups[owner[one[0]]]) < extent(groups[owner[two[0]]]):
        one, two = two, one  # ``two`` moves

    def ends(place):
        index, corner = place
        after = (corner + 1) % len(faces[index])
        return {faces[index][corner]: complex(*uvs[index][corner]), faces[index][after]: complex(*uvs[index][after])}

    here, there = ends(one), ends(two)
    first, second = edge
    span = there[second] - there[first]
    if abs(span) < 1e-12 or abs(here[second] - here[first]) < 1e-12:
        raise UnwrapError("That edge has no length in the UV map")
    turn = (here[second] - here[first]) / span
    result = [list(corners) for corners in uvs]
    moving, staying = groups[owner[two[0]]], owner[one[0]]
    for index in moving:
        made = [(complex(*spot) - there[first]) * turn + here[first] for spot in uvs[index]]
        result[index] = [(float(spot.real), float(spot.imag)) for spot in made]
    # Everything along the common border that now lies in the same place is joined too.
    close, moved, joined = 1e-3 * abs(here[second] - here[first]), {}, {edge}
    for other, spots in uses.items():
        if len(spots) != 2 or other not in cuts or {owner[spots[0][0]], owner[spots[1][0]]} != {staying, owner[two[0]]}:
            continue
        still, mover = spots if owner[spots[0][0]] == staying else spots[::-1]
        pairs = []
        for vertex in other:
            goal = result[still[0]][faces[still[0]].index(vertex)]
            corner = faces[mover[0]].index(vertex)
            pairs.append((vertex, result[mover[0]][corner], goal))
        if other == edge or all(math.dist(spot, goal) <= close for _vertex, spot, goal in pairs):
            joined.add(other)
            for vertex, spot, goal in pairs:
                moved[vertex, spot] = goal
    for index in moving:
        result[index] = [moved.get((vertex, spot), spot) for vertex, spot in zip(faces[index], result[index])]
    return result, sorted(joined)


# -- seams -----------------------------------------------------------------------

def real_seams(mesh) -> list:
    """The seams that lie on an edge of the model."""
    if not mesh.seams:
        return []
    edges = mesh.edges
    return sorted({_key(*edge) for edge in mesh.seams} & edges)


def carried_seams(points, faces, seams, mesh) -> list:
    """The seams of a model after its polygons changed: every edge that lies on an old seam."""
    if faces == mesh.faces and len(points) == len(mesh.vertices):
        return list(seams)
    return sorted(carried_edges(points, faces, seams, mesh))


def carried_edges(points, faces, seams, mesh) -> dict:
    """{edge of the changed model: the old edge it lies on}, for some edges of the model before."""
    if not seams or not mesh.vertices:
        return {}
    seams = [edge for edge in seams if max(edge) < len(points)]
    spots = _welded(np.array([*points, *mesh.vertices], dtype=float))
    before, after = spots[:len(points)], spots[len(points):]
    wanted = {_key(int(before[one]), int(before[two])): (one, two) for one, two in seams}
    found, missing = {}, dict(wanted)
    edges = sorted(mesh.edges)
    for one, two in edges:
        key = _key(int(after[one]), int(after[two]))
        if key in wanted:
            found[one, two] = wanted[key]
            missing.pop(key, None)
    if missing:  # split into shorter edges, perhaps
        new = np.array(mesh.vertices, dtype=float)
        ends = np.array(edges, dtype=np.intp).reshape(-1, 2)
        close = 1e-5 * max(float(np.ptp(new, axis=0).max()), 1e-9)
        for one, two in missing.values():
            start, way = np.array(points[one], dtype=float), np.array(points[two], dtype=float) - points[one]
            long = float(way @ way)
            if long <= 0.0:
                continue
            along = (new - start) @ way / long
            off = np.linalg.norm(new - start - np.clip(along, 0.0, 1.0)[:, None] * way, axis=1)
            on = off <= close
            for edge in map(tuple, ends[on[ends].all(axis=1)].tolist()):
                found.setdefault(edge, (one, two))
    return found
