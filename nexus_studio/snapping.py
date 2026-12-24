# SPDX-License-Identifier: GPL-2.0-or-later
"""Find the point, edge or polygon near the pointer that a move should stick to.

Works on copies of the visible geometry in world space. Nothing here changes the scene.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .gpu_viewport import MeshDisplayCache, _surface_triangles
from .soft_selection import world_points
from .line_models import is_flat
from .splines import curve
from .viewport_render import _camera, _world_matrices, hidden_object_ids

REACH = 12.0  # pixels around the pointer
_TRIES = 24  # how many spots to check for being covered by a surface
POINTS = ("vertex", "midpoint", "center", "pivot")  # these win over edges, and edges over polygons


@dataclass(frozen=True)
class Snap:
    kind: str
    point: tuple[float, float, float]


class SnapGeometry:
    """Everything that can be snapped to, gathered once and reused while the scene stays the same."""

    def __init__(self, scene, cache: MeshDisplayCache | None = None, usable=None, *, whole_surfaces=False):
        """``usable`` maps object IDs to True or to one flag per vertex. Missing objects are skipped.

        ``None`` uses everything in sight. ``whole_surfaces`` keeps all surfaces as cover, so a
        point behind them is not offered, even where they cannot be snapped to.
        """
        cache = cache if cache is not None else MeshDisplayCache()
        hidden, matrices = hidden_object_ids(scene), _world_matrices(scene)
        spots: dict[str, list] = {kind: [] for kind in POINTS}
        edges, triangles, solid = [], [], []
        for obj in scene.objects.values():
            allowed = True if usable is None else usable.get(obj.id)
            if obj.id in hidden or allowed is None and not whole_surfaces:
                continue
            if obj.spline is not None:
                # While its own points move, a model made from a line only offers the line.
                evaluated, by_point = True, allowed is not None and allowed is not True
            else:
                evaluated, by_point = bool(obj.modifiers) and not (
                    scene.component_object_id == obj.id
                    and scene.selection_mode in {"vertex", "edge", "face"}), False
            mesh = cache.evaluated(obj) if evaluated else obj.mesh
            if is_flat(obj) or by_point:
                self._add_line(obj, matrices[obj.id], allowed, spots, edges)
                continue
            points = world_points(matrices[obj.id], mesh.vertices)
            if not np.isfinite(points).all():
                continue
            layout = cache.topology(obj.id, mesh.faces, evaluated)
            free = np.zeros(len(points), dtype=bool)
            if allowed is True:
                free[:] = True
                spots["pivot"].append(np.array([[row[3] for row in matrices[obj.id][:3]]]))
            elif allowed is not None:
                free[:] = allowed
            spots["vertex"].append(points[free])
            if len(layout.corners):
                lines = layout.edges[free[layout.edges].all(axis=1)]
                edges.append(points[lines])
                spots["midpoint"].append(points[lines].mean(axis=1))
                whole = np.logical_and.reduceat(free[layout.corners], layout.starts)
                middles = (np.add.reduceat(points[layout.corners], layout.starts)
                           / layout.counts[:, None])
                spots["center"].append(middles[whole])
                corners, owners, _normals = _surface_triangles(layout, points)
                keep = np.ones(len(owners), dtype=bool) if whole_surfaces else whole[owners]
                triangles.append(points[layout.corners[corners[keep]]])
                solid.append(whole[owners[keep]])
        self.spots = {kind: np.concatenate([np.zeros((0, 3)), *parts]) for kind, parts in spots.items()}
        self.edges = np.concatenate([np.zeros((0, 2, 3)), *edges])
        self.triangles = np.concatenate([np.zeros((0, 3, 3)), *triangles])
        self.solid = np.concatenate([np.zeros(0, dtype=bool), *solid])  # polygons that can be snapped to
        self._view = None
        self._flat: dict = {}

    @staticmethod
    def _add_line(obj, matrix, allowed, spots, edges):
        """A line offers its points, the middles between them, and every spot along it."""
        count = len(obj.spline["types"])
        free = np.ones(count, dtype=bool) if allowed is True else np.zeros(count, dtype=bool)
        if allowed is True:
            spots["pivot"].append(np.array([[row[3] for row in matrix[:3]]]))
        elif allowed is not None:
            free[:] = np.asarray(allowed)[::3]
        spots["vertex"].append(world_points(matrix, obj.mesh.vertices[::3])[free])
        line = curve(obj.mesh.vertices, obj.spline)
        points = world_points(matrix, line.points)
        whole = free[line.segments[:-1]] & free[(line.segments[:-1] + 1) % count]
        edges.append(np.stack((points[:-1], points[1:]), axis=1)[whole])
        middles = curve(obj.mesh.vertices, {**obj.spline, "steps": 1})
        for segment in range(int(line.segments[-1]) + 1):
            if free[segment] and free[(segment + 1) % count]:
                on = middles.points[:-1][middles.segments[:-1] == segment]
                spot = on[1] if len(on) == 2 else (on[0] + middles.points[
                    int(np.flatnonzero(middles.segments[:-1] == segment)[-1]) + 1]) / 2.0
                spots["midpoint"].append(world_points(matrix, [spot]))

    def _project(self, points, camera, size):
        relative = points - np.asarray(camera.position)
        depth = relative @ np.asarray(camera.forward)
        with np.errstate(all="ignore"):
            factor = camera.focal_pixels / depth if camera.perspective else camera.pixels_per_unit
            flat = np.stack((size[0] / 2 + relative @ np.asarray(camera.right) * factor,
                             size[1] / 2 - relative @ np.asarray(camera.up) * factor), axis=-1)
        if camera.perspective:
            flat[depth <= 1e-5] = np.nan  # behind the camera; never near the pointer
        return flat, depth

    def _shown(self, name, points):
        if name not in self._flat:
            self._flat[name] = self._project(points, *self._view)
        return self._flat[name]

    def find(self, state, width: int, height: int, x: float, y: float, kinds, *, reach: float = REACH,
             see_through: bool | None = None) -> Snap | None:
        """Return the best thing to snap to near a view pixel, or ``None``."""
        view = (_camera(state, width, height), (width, height))
        if view != self._view:
            self._view, self._flat = view, {}
        see_through = state.shading == "wireframe" if see_through is None else see_through
        pointer = np.array((x, y), dtype=float)
        cover = None if see_through and "face" not in kinds else self._cover(pointer, reach)
        margin = 1e-4 * state.distance

        def visible(spot, depth) -> bool:
            if see_through:
                return True
            front = self._surface(cover, spot)
            return front is None or front[0] >= depth - margin

        # Points first. Spots on top of each other on screen: the one closest to the viewer wins.
        found = []
        for rank, kind in enumerate(POINTS):
            if kind in kinds:
                flat, depth = self._shown(kind, self.spots[kind])
                with np.errstate(invalid="ignore"):
                    far = np.hypot(*(flat - pointer).T)
                    near = np.flatnonzero(far <= reach)
                found += [(int(far[i] // 2), round(depth[i] / margin), rank, i, kind) for i in near]
        for _far, _depth, _rank, index, kind in sorted(found)[:_TRIES]:
            flat, depth = self._shown(kind, self.spots[kind])
            if visible(flat[index], depth[index]):
                return Snap(kind, tuple(self.spots[kind][index].tolist()))

        if "edge" in kinds and len(self.edges):
            flat, depth = self._shown("edge", self.edges)
            start, along = flat[:, 0], flat[:, 1] - flat[:, 0]
            with np.errstate(all="ignore"):
                length = (along ** 2).sum(axis=1)
                share = np.clip(np.where(length > 1e-9, ((pointer - start) * along).sum(axis=1) / length, 0.0), 0, 1)
                spot = start + share[:, None] * along
                far = np.hypot(*(spot - pointer).T)
                near = np.flatnonzero(far <= reach)
            spot, share, ends = spot[near], share[near], depth[near]
            if self._view[0].perspective:  # equal steps on screen are not equal steps in depth
                share = share / ends[:, 1] / ((1 - share) / ends[:, 0] + share / ends[:, 1])
            deep = ends[:, 0] + share * (ends[:, 1] - ends[:, 0])
            for i in np.lexsort((deep, far[near] // 2))[:_TRIES]:
                if visible(spot[i], deep[i]):
                    first, second = self.edges[near[i]]
                    return Snap("edge", tuple((first + share[i] * (second - first)).tolist()))

        if "face" in kinds:
            front = self._surface(cover, pointer)
            if front is not None and self.solid[front[1]]:
                return Snap("face", tuple(front[2].tolist()))
        return None

    def _cover(self, pointer, reach):
        """Triangles whose outline comes near the pointer."""
        flat, depth = self._shown("triangle", self.triangles)
        with np.errstate(invalid="ignore"):
            near = np.flatnonzero(((flat.min(axis=1) <= pointer + reach) & (flat.max(axis=1) >= pointer - reach)).all(axis=1))
        return near, flat[near], depth[near]

    def _surface(self, cover, spot):
        """Return (depth, triangle, world point) of the front surface at a pixel."""
        which, flat, depth = cover
        a, b, c = flat[:, 0] - spot, flat[:, 1] - spot, flat[:, 2] - spot
        parts = np.stack([p[:, 0] * q[:, 1] - p[:, 1] * q[:, 0] for p, q in ((b, c), (c, a), (a, b))], axis=1)
        total = parts.sum(axis=1)
        with np.errstate(all="ignore"):
            parts = parts / total[:, None]
            inside = np.flatnonzero((np.abs(total) > 1e-9) & (parts >= -1e-9).all(axis=1))
        if not len(inside):
            return None
        parts, depth = parts[inside], depth[inside]
        if self._view[0].perspective:
            parts = parts / depth
            parts = parts / parts.sum(axis=1)[:, None]
        deep = (parts * depth).sum(axis=1)
        best = int(deep.argmin())
        triangle = int(which[inside[best]])
        return float(deep[best]), triangle, parts[best] @ self.triangles[triangle]
