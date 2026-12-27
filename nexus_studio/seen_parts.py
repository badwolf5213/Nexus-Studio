# SPDX-License-Identifier: GPL-2.0-or-later
"""Which points and edges can be seen, so a click never takes one from the back of a model."""

from __future__ import annotations

import numpy as np

MARGIN = 3.0  # pixels; a spot this little behind a surface still counts as lying on it


class Spots:
    """Where the corners of one mesh are for the viewer: to the right, up, and away."""

    def __init__(self, vertices, matrix, camera, width: int, height: int):
        matrix = np.asarray(matrix, dtype=np.float64)
        world = np.asarray(vertices, dtype=np.float64).reshape(-1, 3) @ matrix[:3, :3].T + matrix[:3, 3]
        self.places = (world - np.asarray(camera.position)) @ np.array((camera.right, camera.up, camera.forward)).T
        self.camera, self.width, self.height = camera, width, height
        self.depths = self.places[:, 2]
        self.usable = self.depths > 1e-5 if camera.perspective else np.ones(len(self.depths), dtype=bool)
        factor = camera.focal_pixels / np.where(self.usable, self.depths, 1.0) if camera.perspective else camera.pixels_per_unit
        self.screen = np.column_stack((width * 0.5 + self.places[:, 0] * factor, height * 0.5 - self.places[:, 1] * factor))

    def rays(self, points):
        """For places on the screen, a start and a direction that gets one meter deeper with every step."""
        right, up = points[:, 0] - self.width * 0.5, self.height * 0.5 - points[:, 1]
        if self.camera.perspective:
            way = np.column_stack((right, up, np.full(len(points), self.camera.focal_pixels))) / self.camera.focal_pixels
            return np.zeros_like(way), way
        unit = self.camera.pixels_per_unit
        return (np.column_stack((right / unit, up / unit, np.zeros(len(points)))),
                np.tile((0.0, 0.0, 1.0), (len(points), 1)))

    def margin(self, depths):
        """How deep a few pixels are at these depths."""
        return MARGIN * (depths / self.camera.focal_pixels if self.camera.perspective else
                         np.full(len(depths), 1.0 / self.camera.pixels_per_unit))


def depth_at(corners, start, way):
    """How far away polygons are where a line of sight meets them. ``corners`` is (polygons, corners, 3)."""
    after = np.roll(corners, -1, axis=1)
    normal = np.cross(corners - corners[:, :1], after - corners[:, :1]).sum(axis=1)
    slope = normal @ way if way.ndim == 1 else (normal * way).sum(axis=1)
    lift = ((corners.mean(axis=1) - start) * normal).sum(axis=1)
    near, far = corners[:, :, 2].min(axis=1), corners[:, :, 2].max(axis=1)
    flat = np.abs(slope) > 1e-12 * np.linalg.norm(normal, axis=1)
    # A bent polygon has no exact plane, but it never reaches past its own corners.
    return np.clip(np.where(flat, lift / np.where(flat, slope, 1.0), near), near, far)


def _inside(polygons, point):
    x, y = point
    inside, previous = np.zeros(len(polygons), dtype=bool), polygons[:, -1]
    for corner in range(polygons.shape[1]):
        current = polygons[:, corner]
        crosses = (previous[:, 1] > y) != (current[:, 1] > y)
        rise = np.where(crosses, current[:, 1] - previous[:, 1], 1.0)
        inside ^= crosses & (x < (current[:, 0] - previous[:, 0]) * (y - previous[:, 1]) / rise + previous[:, 0])
        previous = current
    return inside


def in_sight(points, depths, own, blockers):
    """Which of these places no polygon hides.

    ``points`` are on the screen, ``own`` names for each of them the corners it lies on.
    ``blockers`` are (spots, polygons, whether these are the polygons the corners belong to):
    a polygon never hides its own corners and edges.
    """
    points, depths = np.asarray(points, dtype=np.float64).reshape(-1, 2), np.asarray(depths, dtype=np.float64)
    seen = np.ones(len(points), dtype=bool)
    if not len(points):
        return seen
    low, high = points.min(axis=0), points.max(axis=0)
    for spots, faces, same in blockers:
        by_size: dict[int, list] = {}
        for face in faces:
            by_size.setdefault(len(face), []).append(face)
        starts, ways = spots.rays(points)
        limits = depths - spots.margin(depths)
        for size, group in by_size.items():
            if size < 3:
                continue
            indices = np.asarray(group, dtype=np.intp)
            flat = spots.screen[indices]
            least, most = flat.min(axis=1), flat.max(axis=1)
            around = spots.usable[indices].all(axis=1) & (least <= high).all(axis=1) & (most >= low).all(axis=1)
            around &= spots.depths[indices].min(axis=1) < limits.max()
            indices, flat, least, most = indices[around], flat[around], least[around], most[around]
            if not len(indices):
                continue
            for number in np.flatnonzero(seen):
                point = points[number]
                over = np.flatnonzero((least <= point).all(axis=1) & (most >= point).all(axis=1))
                if same and len(over):
                    mine = np.ones(len(over), dtype=bool)
                    for corner in own[number]:
                        mine &= (indices[over] == corner).any(axis=1)
                    over = over[~mine]
                if len(over):
                    over = over[_inside(flat[over], point)]
                if len(over) and (depth_at(spots.places[indices[over]], starts[number], ways[number]) < limits[number]).any():
                    seen[number] = False
    return seen
