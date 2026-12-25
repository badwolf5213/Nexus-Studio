# SPDX-License-Identifier: GPL-2.0-or-later
"""Convert user-selected font outlines into validated extruded Nexus mesh data."""

from __future__ import annotations

import math
from pathlib import Path

from .scene import MeshData, SceneError
from .smoothing import auto_groups


_THIN = 0.002  # how far the outline may move, as a part of the height of the text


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


def _joined(triangles, points, limit: int = 1000) -> list[tuple[int, ...]]:
    """Join the triangles of flat letters into as few whole polygons as possible.

    A letter with a hole needs at least two, because a polygon cannot go around a hole. The cuts
    that stay are the ones with the most room around them, so Bevel can move their ends.
    """
    beside = {(face[i], face[(i + 1) % 3]): number for number, face in enumerate(triangles) for i in range(3)}

    def room(a, b, tip):
        (ax, ay), (bx, by), (x, y) = points[a], points[b], points[tip]
        along = (bx - ax) ** 2 + (by - ay) ** 2
        share = min(1.0, max(0.0, ((x - ax) * (bx - ax) + (y - ay) * (by - ay)) / along)) if along else 0.0
        return math.dist((x, y), (ax + share * (bx - ax), ay + share * (by - ay)))

    cuts = []
    for (a, b), one in beside.items():
        two = beside.get((b, a))
        if two is not None and one < two:
            tips = [next(corner for corner in triangles[number] if corner not in (a, b)) for number in (one, two)]
            cuts.append((min(room(a, b, tip) for tip in tips), a, b, one, two))
    owner = list(range(len(triangles)))
    loops = {number: list(face) for number, face in enumerate(triangles)}
    corners = {number: set(face) for number, face in enumerate(triangles)}

    def find(number):
        while owner[number] != number:
            owner[number] = number = owner[owner[number]]
        return number

    for _room, a, b, one, two in sorted(cuts):
        one, two = find(one), find(two)
        if (one == two or len(corners[one]) + len(corners[two]) - 2 > limit
                or corners[one] & corners[two] != {a, b}):
            continue
        first, second = loops[one], loops.pop(two)
        start, other = first.index(b), second.index(a)
        loops[one] = first[start:] + first[:start] + (second[other:] + second[:other])[1:-1]
        corners[one] |= corners.pop(two)
        owner[two] = one
    return [tuple(loop) for loop in loops.values()]


def whole_polygons(faces, points) -> list[tuple[int, ...]]:
    """The same flat surface with its triangles joined. Larger polygons stay as they are."""
    return [face for face in faces if len(face) > 3] + _joined([face for face in faces if len(face) == 3], points)


def _thinned(ring, tolerance: float):
    """The outline without points that hardly change it. Tiny steps stop Bevel and waste polygons."""
    import numpy as np
    points = np.asarray(ring)
    if len(points) < 5:
        return ring
    first = int(np.argmin(points.sum(axis=1)))
    points = np.roll(points, -first, axis=0)
    far = int(np.argmax(((points - points[0]) ** 2).sum(axis=1)))
    loop, keep = np.concatenate((points, points[:1])), {0, far}
    waiting = [(0, far), (far, len(points))]
    while waiting:
        a, b = waiting.pop()
        if b - a < 2:
            continue
        along = loop[b] - loop[a]
        away = loop[a + 1:b] - loop[a]
        share = np.clip(away @ along / max(float(along @ along), 1e-30), 0.0, 1.0)
        gaps = np.linalg.norm(away - share[:, None] * along, axis=1)
        worst = int(np.argmax(gaps))
        if gaps[worst] > tolerance:
            keep.add(a + 1 + worst)
            waiting += [(a, a + 1 + worst), (a + 1 + worst, b)]
    kept = []
    for index in sorted(keep):
        if not kept or math.dist(points[kept[-1]], points[index]) > 2.0 * tolerance:
            kept.append(index)
    while len(kept) > 3 and math.dist(points[kept[-1]], points[0]) <= 2.0 * tolerance:
        kept.pop()
    return [tuple(points[index].tolist()) for index in kept] if len(kept) > 2 else ring


def _letter_crosses(rings) -> bool:
    import numpy as np
    from .line_models import _crosses
    return sum(map(len, rings)) <= 3000 and _crosses([np.asarray(ring) for ring in rings])


def _letter_faces(rings) -> list[tuple[int, ...]]:
    """Polygons that fill one letter. The first ring runs counterclockwise and its holes the other way."""
    import numpy as np
    from .line_models import _triangles
    corners = [point for ring in rings for point in ring]
    starts = np.cumsum([0, *map(len, rings)])
    crosses = _letter_crosses(rings)
    if len(rings) == 1 and len(corners) <= 1000 and not crosses:
        return [tuple(range(len(corners)))]
    triangles = None
    if len(corners) <= 1000 and not crosses:
        triangles = _triangles(np.asarray(corners), [list(range(a, b)) for a, b in zip(starts, starts[1:])])
    if triangles is None:
        import mapbox_earcut as earcut
        numbers = earcut.triangulate_float64(np.asarray(corners, dtype=np.float64), starts[1:].astype(np.uint32))
        triangles = []
        for a, b, c in np.asarray(numbers).reshape(-1, 3).tolist():
            (ax, ay), (bx, by), (cx, cy) = corners[a], corners[b], corners[c]
            triangles.append((a, b, c) if (bx - ax) * (cy - ay) - (by - ay) * (cx - ax) > 0.0 else (c, b, a))
    return _joined(triangles, corners)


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
        import mapbox_earcut  # noqa: F401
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
        tolerance = _THIN * bounds.height()
        rings = [_thinned(ring, tolerance) for ring in rings]
        letters = [[rings[index] for index in (outer, *holes)] for outer, holes in _ring_groups(rings)]
        if any(map(_letter_crosses, letters)):  # strokes that overlap: use only their common outline
            outline.setFillRule(Qt.FillRule.WindingFill)
            rings = [_thinned(ring, tolerance) for ring in _contours(outline.simplified())] or rings
            letters = [[rings[index] for index in (outer, *holes)] for outer, holes in _ring_groups(rings)]
        for letter in letters:
            # Seen from the front, the outer line runs counterclockwise and holes the other way.
            placed = []
            for number, ring in enumerate(letter):
                ring = [((x - bounds.left()) * scale, (bounds.bottom() - y) * scale) for x, y in ring]
                placed.append(ring if (_area(ring) > 0.0) == (number == 0) else ring[::-1])
            base = len(vertices)
            for x, z in (point for ring in placed for point in ring):
                vertices += [(x, -half, z), (x, half, z)]
            for polygon in _letter_faces(placed):
                faces.append(tuple(base + 2 * corner for corner in polygon))
                faces.append(tuple(base + 2 * corner + 1 for corner in reversed(polygon)))
            for ring in placed:
                count = len(ring)
                for index in range(count):
                    here, following = base + 2 * index, base + 2 * ((index + 1) % count)
                    faces.append((following, here, here + 1, following + 1))
                base += 2 * count
        if not vertices or not faces:
            raise SceneError("Font outlines could not be triangulated into text geometry")
        if len(vertices) > 100_000 or len(faces) > 100_000:
            raise SceneError("Generated text exceeds the standalone geometry safety limit")
        mesh = MeshData(vertices, faces)
        mesh.validate()
        mesh.face_smoothing = auto_groups(vertices, faces)
        return mesh
    finally:
        QFontDatabase.removeApplicationFont(font_id)
