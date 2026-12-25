# SPDX-License-Identifier: GPL-2.0-or-later
"""Paint Deformation of 3ds Max: the math of a round brush that pulls, pushes and smooths points.

Everything is measured in the world, so the brush stays round on a stretched object.
"""

from __future__ import annotations

import numpy as np

MODES = ("pull", "push", "smooth", "revert")
STEP = 0.25  # a stroke works again after this part of the brush size
_RISE = 0.12  # what one touch at full strength adds, as part of the brush size


class Stroke:
    """The points of a mesh while a brush goes over them."""

    def __init__(self, points, faces, mask=None, original=None, mirrored: bool = False):
        """``mask`` says per point how much it may change; ``original`` is where Put Back leads to.
        ``mirrored`` is for an object that is scaled inside out, so that Pull still goes outward."""
        self.points = np.array(points, dtype=float).reshape(-1, 3)
        self.start = self.points.copy()
        self.original = self.start if original is None else np.asarray(original, dtype=float).reshape(-1, 3)
        self.mask = np.ones(len(self.points)) if mask is None else np.asarray(mask, dtype=float)
        counts = np.fromiter(map(len, faces), np.intp, len(faces))
        self.corners = np.fromiter((index for face in faces for index in face), np.intp, int(counts.sum()))
        ends = np.cumsum(counts)
        self.after = np.arange(1, len(self.corners) + 1)
        self.after[ends - 1] = ends - counts
        self.owner = np.repeat(np.arange(len(faces)), counts)
        low = np.minimum(self.corners, self.corners[self.after])
        high = np.maximum(self.corners, self.corners[self.after])
        pairs, uses = np.unique(np.stack((low, high), axis=1), axis=0, return_counts=True)
        self.pairs = pairs
        rim = np.zeros(len(self.points), dtype=bool)
        rim[pairs[uses == 1].reshape(-1)] = True
        self.rim = rim
        # A point on an open border only follows its neighbors on that border, so the outline keeps its form.
        own = pairs[(uses == 1) | ~rim[pairs].any(axis=1)]
        mixed = pairs[(uses != 1) & rim[pairs].any(axis=1)]
        to, of = [own[:, 0], own[:, 1]], [own[:, 1], own[:, 0]]
        for one, two in ((0, 1), (1, 0)):
            inside = ~rim[mixed[:, one]]
            to.append(mixed[inside, one])
            of.append(mixed[inside, two])
        self.to, self.of = np.concatenate(to), np.concatenate(of)
        self.count = np.bincount(self.to, minlength=len(self.points))
        self.normals = self._normals() * (-1.0 if mirrored else 1.0)

    def _normals(self) -> np.ndarray:
        """Which way every point faces, as unit vectors."""
        near = self.points - (self.points.mean(axis=0) if len(self.points) else 0.0)  # exact far from the middle too
        start, end = near[self.corners], near[self.corners[self.after]]
        faces = np.zeros((int(self.owner[-1]) + 1 if len(self.owner) else 0, 3))
        np.add.at(faces, self.owner, np.cross(start, end))
        found = np.zeros_like(self.points)
        np.add.at(found, self.corners, faces[self.owner])
        size = np.linalg.norm(found, axis=1)
        return found / np.where(size > 1e-30, size, 1.0)[:, None]

    def touch(self, mode: str, center, facing, radius: float, strength: float) -> int:
        """Put the brush on one place. ``facing`` is the way the surface looks there. Returns how many points it reached."""
        away = self.points - np.asarray(center, dtype=float)
        square = (away * away).sum(axis=1) / (radius * radius)
        near = np.flatnonzero((square < 1.0) & (self.mask > 0.0) & (self.normals @ np.asarray(facing, dtype=float) > -0.1))
        if not len(near):  # the back of a thin wall is left alone
            return 0
        share = ((1.0 - square[near]) ** 2 * self.mask[near] * strength)[:, None]
        if mode in ("pull", "push"):
            self.points[near] += share * self.normals[near] * (_RISE * radius * (1.0 if mode == "pull" else -1.0))
        elif mode == "revert":
            self.points[near] += share * (self.original[near] - self.points[near])
        else:
            linked = self.count[near] > 0
            near, share = near[linked], share[linked]
            wanted = np.zeros(len(self.points), dtype=bool)
            wanted[near] = True
            use = wanted[self.to]
            total = np.zeros_like(self.points)
            np.add.at(total, self.to[use], self.points[self.of[use]])
            self.points[near] += share * (total[near] / self.count[near, None] - self.points[near])
        return len(near)

    def changed(self) -> np.ndarray:
        return np.flatnonzero((self.points != self.start).any(axis=1))
