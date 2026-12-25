# SPDX-License-Identifier: GPL-2.0-or-later
"""Preserve UVs, as in 3ds Max: a picture stays where it is while the points below it move.

A moved point reads its new UV from the polygons that were around it before the move. Past their rim the
picture simply goes on. No Qt in here.
"""

from __future__ import annotations

from collections import defaultdict
from contextlib import contextmanager

import numpy as np

from .constraints import _nearest

TIP = ("On: a picture on the model stays in place while you move points, edges or polygons. "
       "Off: it stretches along with them")
# Changes that only move points. Each takes ``preserve_uvs``.
MOVES = frozenset({"set_component_positions", "move_vertices", "move_edges", "transform_vertices", "transform_edges",
                   "make_planar", "relax_mesh", "adjust_loops"})
_SAME = 1e-9


class KeptUvs:
    """Built once from the model as it was, then asked for the UVs of any new places."""

    def __init__(self, points, faces, uv_maps, indices):
        """``points`` are in world space. ``indices`` are the points that may move."""
        points = np.asarray(points, dtype=float).reshape(-1, 3)
        indices = np.asarray(indices, dtype=np.int64)
        self.start, self.maps = points[indices], uv_maps
        slot = np.full(len(points), -1, dtype=np.int64)
        slot[indices] = np.arange(len(indices))
        moving = set(indices.tolist())
        self.corners, rows = [], []  # (polygon, corner), and triangles (its number here, two other corners)
        number = {}
        for index, face in enumerate(faces) if uv_maps else ():
            if moving.isdisjoint(face):
                continue
            count = len(face)
            for corner, vertex in enumerate(face):
                if vertex in moving:
                    own = number[index, corner] = len(self.corners)
                    self.corners.append((index, corner))
                    rows += [(own, index, (corner + step) % count, (corner + step + 1) % count)
                             for step in range(1, count - 1)]
        self.rows = np.array([row[0] for row in rows], dtype=np.int64)
        at = [faces[index][corner] for index, corner in self.corners]
        self.slot = slot[at] if at else np.zeros(0, dtype=np.int64)
        base = points[[at[row[0]] for row in rows]].reshape(-1, 3)
        self.a = points[[faces[index][one] for _own, index, one, _two in rows]].reshape(-1, 3) - base
        self.b = points[[faces[index][two] for _own, index, _one, two in rows]].reshape(-1, 3) - base
        aa, ab, bb = (np.einsum("ij,ij->i", one, two) for one, two in (
            (self.a, self.a), (self.a, self.b), (self.b, self.b)))
        room = aa * bb - ab * ab
        self.flat = room <= 1e-10 * aa * bb
        self.sizes = aa, ab, bb, np.where(self.flat, 1.0, room)
        self.layers = {name: self._layer(corners, faces, rows, number) for name, corners in uv_maps.items()}

    def _layer(self, uvs, faces, rows, number):
        """The pieces of a UV map: polygons around a point that hang together there get the same answer."""
        leader = list(range(len(self.corners)))

        def find(item):
            while leader[item] != item:
                leader[item] = leader[leader[item]]
                item = leader[item]
            return item

        beside = defaultdict(list)
        for own, (index, corner) in enumerate(self.corners):
            face, spots = faces[index], uvs[index]
            for other in ((corner + 1) % len(face), corner - 1):
                key = face[corner], face[other]
                spot = (*spots[corner], *spots[other])
                for before, place in beside[key]:
                    if max(abs(one - two) for one, two in zip(spot, place)) <= _SAME:
                        leader[find(own)] = find(before)
                beside[key].append((own, spot))
        piece = np.array([find(item) for item in leader], dtype=np.int64)
        start = np.array([uvs[index][corner] for index, corner in self.corners], dtype=float).reshape(-1, 2)
        to_a = np.array([uvs[index][one] for _own, index, one, _two in rows], dtype=float).reshape(-1, 2)
        to_b = np.array([uvs[index][two] for _own, index, _one, two in rows], dtype=float).reshape(-1, 2)
        return piece, start, to_a - start[self.rows], to_b - start[self.rows]

    def after(self, moved) -> dict:
        """All UV maps for the points at ``moved``. Polygons that keep their corners are shared, not copied."""
        if not self.corners:
            return self.maps
        offsets = (np.asarray(moved, dtype=float).reshape(-1, 3) - self.start)[self.slot[self.rows]]
        aa, ab, bb, room = self.sizes
        pa, pb = np.einsum("ij,ij->i", offsets, self.a), np.einsum("ij,ij->i", offsets, self.b)
        u, v = (bb * pa - ab * pb) / room, (aa * pb - ab * pa) / room
        _spots, away = _nearest(offsets, self.a, self.b)
        far = np.einsum("ij,ij->i", offsets, offsets)
        still = far <= 0.0
        # The polygon the point landed on decides. Beside all of them, the closest ones share the answer.
        weight = np.where(self.flat | still, 0.0, 1.0 / (away / np.where(still, 1.0, far) + 1e-6) ** 2)
        result = {}
        for name, (piece, start, to_a, to_b) in self.layers.items():
            step = (u[:, None] * to_a + v[:, None] * to_b) * weight[:, None]
            group = piece[self.rows]
            total = np.bincount(group, weight, len(start))
            change = np.stack([np.bincount(group, step[:, axis], len(start)) for axis in (0, 1)], axis=1)
            change = np.where(total[:, None] > 0.0, change / np.where(total > 0.0, total, 1.0)[:, None], 0.0)[piece]
            made, copied = list(self.maps[name]), set()
            for own in np.flatnonzero(change.any(axis=1)).tolist():
                index, corner = self.corners[own]
                if index not in copied:
                    copied.add(index)
                    made[index] = list(made[index])
                made[index][corner] = tuple((start[own] + change[own]).tolist())
            result[name] = made
        return result


@contextmanager
def preserved(scene, object_id: str, on: bool = True):
    """Around a change that only moves points: afterwards its UV maps fit the new places."""
    mesh = scene.objects[object_id].mesh if on and object_id in scene.objects else None
    if mesh is None or not mesh.uv_maps:
        yield
        return
    before, faces = list(mesh.vertices), mesh.faces
    yield
    mesh = scene.objects[object_id].mesh
    moved = [index for index, (old, new) in enumerate(zip(before, mesh.vertices)) if tuple(old) != tuple(new)]
    if not moved or len(before) != len(mesh.vertices) or mesh.faces != faces:
        return
    from .soft_selection import world_points
    from .viewport_render import object_world_matrix
    matrix = object_world_matrix(scene, object_id)
    kept = KeptUvs(world_points(matrix, before), faces, mesh.uv_maps, moved)
    mesh.uv_maps = kept.after(world_points(matrix, [mesh.vertices[index] for index in moved]))
