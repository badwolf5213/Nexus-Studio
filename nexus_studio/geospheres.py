# SPDX-License-Identifier: GPL-2.0-or-later
"""Balls without poles, the GeoSphere of 3ds Max: triangles, honeycomb or squares, whole or as a dome."""

from __future__ import annotations

from collections import defaultdict
import math

import numpy as np

TYPES = (("Triangles, most even (Icosa)", "icosa"), ("Triangles, 8 sides (Octa)", "octa"),
         ("Triangles, 4 sides (Tetra)", "tetra"), ("Honeycomb", "honeycomb"), ("Squares", "squares"))
_SIDES = {"icosa": 20, "octa": 8, "tetra": 4}


def face_count(kind: str, segments: int) -> int:
    if kind == "honeycomb":
        return 10 * segments ** 2 + 2
    return (6 if kind == "squares" else _SIDES[kind]) * segments ** 2


def _solid(kind: str):
    """The solid each ball grows from, with a corner at the top."""
    if kind == "octa":
        points = [(0, 0, 1), (1, 0, 0), (0, 1, 0), (-1, 0, 0), (0, -1, 0), (0, 0, -1)]
        return points, [face for i in range(4) for face in ((0, 1 + i, 1 + (i + 1) % 4), (5, 1 + (i + 1) % 4, 1 + i))]
    if kind == "tetra":
        points = [(0, 0, 1)] + [(math.sqrt(8) / 3 * math.cos(math.tau * i / 3), math.sqrt(8) / 3 * math.sin(math.tau * i / 3),
                                 -1 / 3) for i in range(3)]
        return points, [(0, 1, 2), (0, 2, 3), (0, 3, 1), (3, 2, 1)]
    level, wide = 1 / math.sqrt(5), 2 / math.sqrt(5)
    rings = [[(wide * math.cos(math.tau * (i + shift) / 5), wide * math.sin(math.tau * (i + shift) / 5), z)
              for i in range(5)] for shift, z in ((0.0, level), (0.5, -level))]
    faces = []
    for i in range(5):
        after = (i + 1) % 5
        faces += [(0, 1 + i, 1 + after), (1 + i, 6 + i, 1 + after), (1 + after, 6 + i, 6 + after), (11, 6 + after, 6 + i)]
    return [(0, 0, 1), *rings[0], *rings[1], (0, 0, -1)], faces


def _triangles(kind: str, n: int):
    corners, sides = _solid(kind)
    points, faces, index_of = [], [], {}

    def point(weights):
        """``weights`` says how much of each corner; points on a shared side are made only once."""
        key = tuple(sorted((corner, weight) for corner, weight in weights if weight))
        if key not in index_of:
            spot = [sum(corners[corner][axis] * weight for corner, weight in key) for axis in range(3)]
            length = math.hypot(*spot)
            index_of[key] = len(points)
            points.append(tuple(value / length for value in spot))
        return index_of[key]

    for a, b, c in sides:
        rows = [[point(((a, n - i), (b, i - j), (c, j))) for j in range(i + 1)] for i in range(n + 1)]
        for i in range(n):
            faces += [(rows[i][j], rows[i + 1][j], rows[i + 1][j + 1]) for j in range(i + 1)]
            faces += [(rows[i][j], rows[i + 1][j + 1], rows[i][j + 1]) for j in range(i)]
    return points, faces


def _honeycomb(n: int):
    """One flat polygon around every point of the triangle ball: 12 with five corners, the others with six."""
    centers, triangles = _triangles("icosa", n)
    spots = np.array(centers)
    a, b, c = (spots[[face[k] for face in triangles]] for k in range(3))
    # Where the three flat polygons that touch the ball at a, b and c meet.
    normal = np.cross(b - a, c - a)
    corners = normal / np.einsum("ij,ij->i", normal, a)[:, None]
    corners /= np.linalg.norm(corners, axis=1).max()
    after = defaultdict(dict)  # around each center: from one triangle to the next
    owner = {}
    for number, face in enumerate(triangles):
        for k in range(3):
            owner[face[k], face[(k + 1) % 3]] = number
    for number, face in enumerate(triangles):
        for k in range(3):
            after[face[k]][number] = owner[face[k], face[(k + 2) % 3]]
    faces = []
    for center in range(len(centers)):
        following = after[center]
        first = now = next(iter(following))
        ring = []
        while True:
            ring.append(now)
            now = following[now]
            if now == first:
                break
        faces.append(tuple(ring))
    return [tuple(spot) for spot in corners.tolist()], faces


def _squares(n: int):
    from .shapes import box_geometry

    def place(spot):
        way = [math.tan(math.pi / 4.0 * (2.0 * index / n - 1.0)) for index in spot]  # even angles
        length = math.hypot(*way)
        return tuple(value / length for value in way)

    return box_geometry(2.0, 2.0, 2.0, n, n, n, place)


def _dome(points, faces, near: float):
    """The upper half with a flat, closed bottom. Points closer than ``near`` to the cut move onto it."""
    points = list(points)
    for index, (x, y, z) in enumerate(points):
        if abs(z) < near:
            length, away = math.hypot(x, y), math.hypot(x, y, z)
            points[index] = (x * away / length, y * away / length, 0.0)
    cuts, kept = {}, []

    def cut(a, b):
        key = (min(a, b), max(a, b))
        if key not in cuts:
            (ax, ay, az), (bx, by, bz) = points[key[0]], points[key[1]]
            part = az / (az - bz)
            cuts[key] = len(points)
            points.append((ax + (bx - ax) * part, ay + (by - ay) * part, 0.0))
        return cuts[key]

    for face in faces:
        if all(points[index][2] <= 0.0 for index in face):
            continue
        part = []
        for a, b in zip(face, face[1:] + face[:1]):
            if points[a][2] >= 0.0:
                part.append(a)
            if points[a][2] * points[b][2] < 0.0:
                part.append(cut(a, b))
        kept.append(tuple(part))
    edges = {(a, b) for face in kept for a, b in zip(face, face[1:] + face[:1])}
    following = {b: a for a, b in edges if (b, a) not in edges}  # the open border, the other way round
    first = now = next(iter(following))
    bottom = []
    while True:
        bottom.append(now)
        now = following[now]
        if now == first:
            break
    kept.append(tuple(bottom))
    used = {index: new for new, index in enumerate(sorted({index for face in kept for index in face}))}
    return [points[index] for index in used], [tuple(used[index] for index in face) for face in kept]


def geometry(radius: float, type: str, segments: int, dome: bool):
    if type == "honeycomb":
        points, faces = _honeycomb(segments)
    elif type == "squares":
        points, faces = _squares(segments)
    else:
        points, faces = _triangles(type, segments)
    if dome:  # flat honeycomb cells must stay flat, so there only rounding errors are moved
        points, faces = _dome(points, faces, 1e-9 if type == "honeycomb" else 0.2 / segments)
    return [tuple(radius * value for value in point) for point in points], faces
