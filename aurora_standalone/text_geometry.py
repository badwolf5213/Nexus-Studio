# SPDX-License-Identifier: GPL-2.0-or-later
"""Convert user-selected font outlines into validated extruded Aurora mesh data."""

from __future__ import annotations

import math
from pathlib import Path

from .scene import MeshData, SceneError


def _area(ring: list[tuple[float, float]]) -> float:
    return sum(
        current[0] * following[1] - following[0] * current[1]
        for current, following in zip(ring, ring[1:] + ring[:1])
    ) * 0.5


def _inside(point: tuple[float, float], ring: list[tuple[float, float]]) -> bool:
    x, y = point
    inside = False
    previous = ring[-1]
    for current in ring:
        if (current[1] > y) != (previous[1] > y):
            crossing = (previous[0] - current[0]) * (y - current[1]) / (previous[1] - current[1]) + current[0]
            if x < crossing:
                inside = not inside
        previous = current
    return inside


def _contours(path) -> list[list[tuple[float, float]]]:
    rings: list[list[tuple[float, float]]] = []
    for polygon in path.toSubpathPolygons():
        ring: list[tuple[float, float]] = []
        for point in polygon:
            value = (float(point.x()), float(point.y()))
            if not all(math.isfinite(component) for component in value):
                raise SceneError("Font outline contains a non-finite coordinate")
            if not ring or math.dist(ring[-1], value) > 1e-7:
                ring.append(value)
        if len(ring) > 2 and math.dist(ring[0], ring[-1]) <= 1e-7:
            ring.pop()
        if len(ring) >= 3 and abs(_area(ring)) > 1e-8:
            rings.append(ring)
    return rings


def _ring_groups(rings: list[list[tuple[float, float]]]):
    areas = [abs(_area(ring)) for ring in rings]
    parents: list[int | None] = [None] * len(rings)
    for child, ring in enumerate(rings):
        point = ring[0]
        containing = [index for index, candidate in enumerate(rings)
                      if index != child and areas[index] > areas[child] and _inside(point, candidate)]
        if containing:
            parents[child] = min(containing, key=lambda index: areas[index])

    depths: list[int] = [-1] * len(rings)

    def depth(index: int, visiting: set[int]) -> int:
        if depths[index] >= 0:
            return depths[index]
        if index in visiting:
            raise SceneError("Font outline contours contain a nesting cycle")
        parent = parents[index]
        depths[index] = 0 if parent is None else depth(parent, visiting | {index}) + 1
        return depths[index]

    for index in range(len(rings)):
        depth(index, set())
    for outer, outer_depth in enumerate(depths):
        if outer_depth % 2:
            continue
        holes = [index for index, parent in enumerate(parents)
                 if parent == outer and depths[index] == outer_depth + 1]
        yield outer, holes


def _cap_triangle_faces(pair_base: int, triangle: tuple[int, int, int]):
    a, b, c = triangle
    return (
        ((pair_base + a) * 2, (pair_base + b) * 2, (pair_base + c) * 2),
        ((pair_base + c) * 2 + 1, (pair_base + b) * 2 + 1, (pair_base + a) * 2 + 1),
    )


def create_text_mesh(font_path: str | Path, text: str, height: float, depth: float, name: str) -> MeshData:
    """Create a closed extruded text mesh using an explicitly chosen local font."""
    if not isinstance(text, str) or not text.strip() or len(text) > 256:
        raise SceneError("Text must contain 1-256 visible characters")
    if not isinstance(name, str) or not name.strip() or len(name) > 512:
        raise SceneError("Text object name must contain 1-512 characters")
    if isinstance(height, bool) or not isinstance(height, (int, float)) or not math.isfinite(height) or height <= 0:
        raise SceneError("Text height must be finite and greater than zero")
    if isinstance(depth, bool) or not isinstance(depth, (int, float)) or not math.isfinite(depth) or depth <= 0:
        raise SceneError("Text extrusion depth must be finite and greater than zero")

    source = Path(font_path).expanduser()
    if not source.is_file() or source.suffix.casefold() not in {".ttf", ".otf"}:
        raise SceneError("Choose an existing TrueType (.ttf) or OpenType (.otf) font file")
    try:
        from PySide6.QtCore import QPointF, Qt
        from PySide6.QtGui import QFont, QFontDatabase, QPainterPath
        import mapbox_earcut as earcut
        import numpy as np
    except ImportError as exc:
        raise SceneError("3D text needs the optional Qt font and polygon triangulation components") from exc

    font_id = QFontDatabase.addApplicationFont(str(source.resolve()))
    if font_id < 0:
        raise SceneError("Qt could not load the selected font file")
    try:
        families = QFontDatabase.applicationFontFamilies(font_id)
        if not families:
            raise SceneError("The selected font contains no usable family")
        font = QFont(families[0])
        font.setPixelSize(1024)
        outline = QPainterPath()
        outline.setFillRule(Qt.FillRule.OddEvenFill)
        outline.addText(QPointF(0.0, 0.0), font, text)
        bounds = outline.boundingRect()
        if bounds.width() <= 0 or bounds.height() <= 0:
            raise SceneError("Selected text has no visible glyph outlines in this font")
        rings = _contours(outline)
        if not rings:
            raise SceneError("Selected text did not produce polygon contours")

        scale = float(height) / bounds.height()
        thickness = float(depth)
        half = thickness * 0.5
        vertices: list[tuple[float, float, float]] = []
        faces: list[tuple[int, ...]] = []
        uv_faces: list[list[tuple[float, float]]] = []
        for outer, holes in _ring_groups(rings):
            contour_indices = [outer, *holes]
            flat = [point for ring_index in contour_indices for point in rings[ring_index]]
            ends = np.asarray(np.cumsum([len(rings[index]) for index in contour_indices]), dtype=np.uint32)
            coordinates = np.asarray(flat, dtype=np.float64)
            triangles = earcut.triangulate_float64(coordinates, ends)
            base = len(vertices) // 2
            for x, y in flat:
                planar = ((x - bounds.left()) * scale, (bounds.bottom() - y) * scale)
                vertices.append((planar[0], -half, planar[1]))
                vertices.append((planar[0], half, planar[1]))
            for offset in range(0, len(triangles), 3):
                a, b, c = (int(triangles[offset + index]) for index in range(3))
                faces.extend(_cap_triangle_faces(base, (a, b, c)))
                for cap_face in _cap_triangle_faces(base, (a, b, c)):
                    uv_faces.append([
                        ((vertices[index][0]) / (bounds.width() * scale),
                         vertices[index][2] / height)
                        for index in cap_face
                    ])
            ring_start = 0
            for ring_index in contour_indices:
                count = len(rings[ring_index])
                contour = [((x - bounds.left()) * scale, (bounds.bottom() - y) * scale)
                           for x, y in rings[ring_index]]
                lengths = [0.0]
                for current, following in zip(contour, contour[1:] + contour[:1]):
                    lengths.append(lengths[-1] + math.dist(current, following))
                perimeter = max(lengths[-1], 1e-12)
                for index in range(count):
                    current = base + ring_start + index
                    following = base + ring_start + (index + 1) % count
                    faces.append((current * 2, following * 2,
                                  following * 2 + 1, current * 2 + 1))
                    u0, u1 = lengths[index] / perimeter, lengths[index + 1] / perimeter
                    uv_faces.append([(u0, 0.0), (u1, 0.0), (u1, 1.0), (u0, 1.0)])
                ring_start += count
        if not vertices or not faces:
            raise SceneError("Font outlines could not be triangulated into text geometry")
        if len(vertices) > 100_000 or len(faces) > 100_000:
            raise SceneError("Generated text exceeds the standalone geometry safety limit")
        mesh = MeshData(vertices, faces, {"UVMap": uv_faces}, "UVMap")
        mesh.validate()
        return mesh
    finally:
        QFontDatabase.removeApplicationFont(font_id)
