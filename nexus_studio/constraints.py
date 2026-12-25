# SPDX-License-Identifier: GPL-2.0-or-later
"""Constraints, as in 3ds Max: points that are moved stay on their edges, on their polygons, or on their normal.

No Qt in here. Everything is in world space, so a stretched object behaves like it looks.
"""

from __future__ import annotations

import numpy as np

KINDS = (("none", "None", "Move freely"),
         ("edge", "Edge", "Points slide along the edges they are on, up to the next point. Good for moving a row of "
                          "edges without changing the form of the model"),
         ("face", "Face", "Points stay on the polygons around them"),
         ("normal", "Normal", "Points only go straight out of the surface, or into it"))
WORDS = {"edge": "along edges", "face": "on the surface", "normal": "along the normal"}
_NEARLY = 0.99  # stop just before the next point, so no polygon loses its size


def _nearest(offsets, a, b):
    """The spot closest to every offset in the triangle between zero, ``a`` and ``b``."""
    def on_line(start, along):
        size = np.einsum("ij,ij->i", along, along)
        place = np.einsum("ij,ij->i", offsets - start, along) / np.where(size > 0.0, size, 1.0)
        return start + np.clip(place, 0.0, 1.0)[:, None] * along

    spots = [on_line(np.zeros_like(a), a), on_line(np.zeros_like(b), b), on_line(a, b - a)]
    aa, ab, bb = (np.einsum("ij,ij->i", one, two) for one, two in ((a, a), (a, b), (b, b)))
    pa, pb = np.einsum("ij,ij->i", offsets, a), np.einsum("ij,ij->i", offsets, b)
    room = aa * bb - ab * ab
    flat = room <= 1e-12 * aa * bb
    room = np.where(flat, 1.0, room)
    u, v = (bb * pa - ab * pb) / room, (aa * pb - ab * pa) / room
    best = u[:, None] * a + v[:, None] * b
    far = np.einsum("ij,ij->i", best - offsets, best - offsets)
    far[flat | (u < 0.0) | (v < 0.0) | (u + v > 1.0)] = np.inf
    for spot in spots:
        away = np.einsum("ij,ij->i", spot - offsets, spot - offsets)
        closer = away < far
        best[closer], far[closer] = spot[closer], away[closer]
    return best, far


def _first_of_each(owners, score):
    """The row with the lowest score for every owner."""
    order = np.lexsort((score, owners))
    lead = np.ones(len(order), dtype=bool)
    lead[1:] = owners[order][1:] != owners[order][:-1]
    return order[lead]


class Constraint:
    """What the points of one drag may do. Built once, when the drag starts."""

    def __init__(self, kind: str, points, faces, indices, picked):
        """``points`` are in world space, ``indices`` move, and ``picked`` are the selected ones among them."""
        if kind not in WORDS:
            raise ValueError("Constraints are Edge, Face or Normal")
        self.kind = kind
        self.start = np.asarray(points, dtype=float)[indices]
        slot = np.full(len(points), -1, dtype=np.int64)
        slot[indices] = np.arange(len(indices))
        points = np.asarray(points, dtype=float)
        around = [face for face in faces if any(slot[item] >= 0 for item in face)]
        getattr(self, f"_{kind}s")(points, around, slot, set(picked))

    def _edges(self, points, faces, slot, picked):
        rows = {(vertex, other) for face in faces for a, b in zip(face, face[1:] + face[:1])
                for vertex, other in ((a, b), (b, a)) if slot[vertex] >= 0}
        rows = np.array(sorted(rows), dtype=np.int64).reshape(-1, 2)
        # A row of edges slides sideways: the edges inside the selection are only used when there are no others.
        inside = np.array([a in picked and b in picked for a, b in rows.tolist()], dtype=bool)
        free = np.zeros(len(slot), dtype=bool)
        free[rows[~inside, 0]] = True
        rows = rows[~inside | ~free[rows[:, 0]]]
        way = points[rows[:, 1]] - points[rows[:, 0]]
        length = np.linalg.norm(way, axis=1)
        good = length > 1e-12
        self.owners, self.length = slot[rows[good, 0]], length[good]
        self.way = way[good] / length[good, None]

    def _faces(self, points, faces, slot, picked):
        rows = []
        for face in faces:
            for corner, vertex in enumerate(face):
                if slot[vertex] >= 0:
                    rest = face[corner + 1:] + face[:corner]
                    rows += [(vertex, a, b) for a, b in zip(rest, rest[1:])]
        rows = np.array(rows, dtype=np.int64).reshape(-1, 3)
        self.owners = slot[rows[:, 0]]
        self.a = (points[rows[:, 1]] - points[rows[:, 0]]) * _NEARLY
        self.b = (points[rows[:, 2]] - points[rows[:, 0]]) * _NEARLY

    def _normals(self, points, faces, slot, picked):
        total = np.zeros_like(self.start)
        for face in faces:
            spots = points[list(face)] - points[face[0]]
            normal = np.cross(spots[1:-1], spots[2:]).sum(axis=0)
            size = np.linalg.norm(normal)
            if size > 0.0:
                for vertex in face:
                    if slot[vertex] >= 0:
                        total[slot[vertex]] += normal / size
        size = np.linalg.norm(total, axis=1)
        self.normal = np.where(size[:, None] > 1e-9, total / np.where(size > 1e-9, size, 1.0)[:, None], 0.0)

    def apply(self, moved):
        """Where the points really go when somebody drags them to ``moved``."""
        offsets = np.asarray(moved, dtype=float) - self.start
        if self.kind == "normal":
            return self.start + self.normal * np.einsum("ij,ij->i", offsets, self.normal)[:, None]
        result = self.start.copy()
        if not len(self.owners):
            return result
        if self.kind == "edge":
            reach = np.einsum("ij,ij->i", offsets[self.owners], self.way)
            best = _first_of_each(self.owners, -reach)
            far = np.clip(reach[best], 0.0, self.length[best] * _NEARLY)
            result[self.owners[best]] += self.way[best] * far[:, None]
        else:
            spots, away = _nearest(offsets[self.owners], self.a, self.b)
            best = _first_of_each(self.owners, away)
            result[self.owners[best]] += spots[best]
        return result
