# SPDX-License-Identifier: GPL-2.0-or-later
"""Closed pieces that doors, windows, stairs and railings are put together from."""

from __future__ import annotations

from dataclasses import dataclass, field
import math

GLASS = "glass"


@dataclass
class Piece:
    hinge: tuple = (0.0, 0.0, 0.0)
    points: list = field(default_factory=list)
    faces: list = field(default_factory=list)
    uvs: list = field(default_factory=list)
    parts: list = field(default_factory=list)
    groups: list = field(default_factory=list)
    known: dict = field(default_factory=dict)

    def add(self, spots, part, layer=0, group=0, uv=None):
        """Add a polygon, counterclockwise from outside. Pieces of one ``layer`` share their points.

        A list of layers gives every corner its own. ``uv`` replaces the texture corners in meters."""
        numbers = []
        for spot, own in zip(spots, layer if isinstance(layer, list) else [layer] * len(spots)):
            key = (own, *(round(value, 9) for value in spot))
            if key not in self.known:
                self.known[key] = len(self.points)
                self.points.append(tuple(map(float, spot)))
            numbers.append(self.known[key])
        a, b, c = spots[0], spots[1], spots[2]
        u, v = [b[i] - a[i] for i in range(3)], [c[i] - a[i] for i in range(3)]
        normal = [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]]
        main = max(range(3), key=lambda axis: abs(normal[axis]))
        way = math.copysign(1.0, normal[main])
        self.faces.append(tuple(numbers))
        self.uvs.append([tuple(map(float, spot)) for spot in uv] if uv else [((way * y, z), (-way * x, z), (x, way * y))[main] for x, y, z in
                         (tuple(map(float, spot)) for spot in spots)])
        self.parts.append(part)
        self.groups.append(group)

    def box(self, low, high, part, layer=0):
        (a, b, c), (x, y, z) = low, high
        for ring in (((a, b, c), (x, b, c), (x, b, z), (a, b, z)), ((x, y, c), (a, y, c), (a, y, z), (x, y, z)),
                     ((a, y, c), (a, b, c), (a, b, z), (a, y, z)), ((x, b, c), (x, y, c), (x, y, z), (x, b, z)),
                     ((a, b, z), (x, b, z), (x, y, z), (a, y, z)), ((a, y, c), (x, y, c), (x, b, c), (a, b, c))):
            self.add(ring, part, layer)

    def placed(self, move, flipped=False):
        """The same piece somewhere else. ``flipped`` when ``move`` mirrors it."""
        step = -1 if flipped else 1
        return Piece(tuple(map(float, move(0.0, 0.0, 0.0))), [tuple(map(float, move(*spot))) for spot in self.points],
                     [face[::step] for face in self.faces], [uv[::step] for uv in self.uvs], list(self.parts),
                     list(self.groups))


def joined(pieces):
    """(points, faces, texture corners, part and smoothing groups of every polygon) of several pieces."""
    points, faces, uvs, parts, groups = [], [], [], [], []
    for piece in pieces:
        start = len(points)
        points += piece.points
        faces += [tuple(start + index for index in face) for face in piece.faces]
        uvs += piece.uvs
        parts += piece.parts
        groups += piece.groups
    return points, faces, uvs, parts, groups
