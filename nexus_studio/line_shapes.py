# SPDX-License-Identifier: GPL-2.0-or-later
"""The points of the line shapes Ellipse, Polygon, Star, Helix and Text. See shapes.py for their settings."""

from __future__ import annotations

from functools import lru_cache
import math
from typing import Any, Mapping

import numpy as np

from .line_corners import bend_type, corners, round_corners
from .splines import MAX_PARTS, MAX_POINTS, _arc, record


def polygon_corners(s: Mapping[str, Any]) -> list[tuple[float, float]]:
    """Counterclockwise from the right end of the bottom side."""
    first, step = -math.pi / 2.0 + math.pi / s["sides"], math.tau / s["sides"]
    return [(s["radius"] * math.cos(first + step * i), s["radius"] * math.sin(first + step * i))
            for i in range(s["sides"])]


def star_corners(s: Mapping[str, Any]) -> list[tuple[float, float]]:
    """Tips and inner corners in turn, counterclockwise from the tip at the top."""
    found = []
    for i in range(2 * s["points"]):
        angle = math.pi / 2.0 + math.pi * i / s["points"] + (math.radians(s["twist"]) if i % 2 else 0.0)
        radius = s["inner_radius"] if i % 2 else s["radius"]
        found.append((radius * math.cos(angle), radius * math.sin(angle)))
    return found


def _outline(spots) -> tuple[np.ndarray, dict]:
    points = np.array([[(x, y, 0.0)] * 3 for x, y in spots])
    return points, record(["corner"] * len(spots), True)


def fit_rounding(kind: str, s: dict[str, Any]) -> None:
    """Make the rounding settings of a Polygon or Star no larger than its sides allow."""
    keys = ("corner_radius",) if kind == "polygon" else ("tip_rounding", "inner_rounding")
    if not any(s[key] for key in keys):
        return
    points, spline = _outline(polygon_corners(s) if kind == "polygon" else star_corners(s))
    wanted = [i for i in range(len(points)) if s[keys[i % len(keys)]] > 0.0]
    found = corners(points, spline, wanted)
    for index, key in enumerate(keys):
        most = [corner.most for number, corner in found.items() if number % len(keys) == index]
        if s[key] > 0.0 and most:
            s[key] = min(s[key], *most)


def _helix(s: Mapping[str, Any]) -> np.ndarray:
    """Points a quarter turn or less apart. Bias crowds the turns together at one end, as in 3ds Max."""
    count = math.ceil(4.0 * s["turns"] - 1e-9)
    sweep = math.tau * s["turns"] * (-1.0 if s["clockwise"] else 1.0)
    power = 1.0 + 9.0 * abs(s["bias"]) / 100.0
    step = 1.0 / count
    pull = 4.0 * math.tan(abs(sweep) * step / 4.0) / (abs(sweep) * step)  # so that it follows a circle
    found = []
    for i in range(count + 1):
        part = i * step
        away = 1.0 - part if s["bias"] > 0.0 else part
        climb = away ** power if s["bias"] <= 0.0 else 1.0 - away ** power
        radius, wider = s["radius"] + (s["top_radius"] - s["radius"]) * part, s["top_radius"] - s["radius"]
        x, y = math.cos(sweep * part), math.sin(sweep * part)
        spot = np.array([radius * x, radius * y, s["height"] * (climb - 0.5)])
        way = np.array([pull * (wider * x - sweep * radius * y), pull * (wider * y + sweep * radius * x),
                        s["height"] * power * away ** (power - 1.0)]) * step / 3.0
        found.append([spot, spot - way if i else spot, spot + way if i < count else spot])
    points = np.array(found)  # with much Bias the handles could dip below the point before
    points[1:, 1, 2] = np.maximum(points[1:, 1, 2], points[:-1, 0, 2])
    points[:-1, 2, 2] = np.minimum(points[:-1, 2, 2], points[1:, 0, 2])
    return points


def usual_font() -> str:
    """The font of the program itself, for text that names none."""
    _need_fonts()
    from PySide6.QtGui import QFont, QFontDatabase, QFontInfo
    from .scene import SceneError
    families, own = QFontDatabase.families(), QFontInfo(QFont()).family()
    if not families:
        raise SceneError("No fonts were found on this computer")
    return own if own in families else families[0]


def _need_fonts():
    from .scene import SceneError
    try:
        from PySide6.QtGui import QGuiApplication
    except ImportError as exc:
        raise SceneError("Text needs the Qt desktop component") from exc
    if QGuiApplication.instance() is None:
        raise SceneError("Text can only be made while the Nexus window is open")


@lru_cache(maxsize=64)
def _letters(text: str, font: str, bold: bool, italic: bool, spacing: float):
    """([[points with handles]] per closed line, width) of text whose capital letters are 1 high."""
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QFont, QFontDatabase, QFontMetricsF, QPainterPath
    from .scene import SceneError
    if font not in QFontDatabase.families():
        raise SceneError(f"The font {font} is not on this computer. Choose another one")
    face = QFont(font)
    face.setPixelSize(1000)
    face.setBold(bold)
    face.setItalic(italic)
    face.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    face.setLetterSpacing(QFont.SpacingType.PercentageSpacing, spacing)
    path = QPainterPath()
    path.addText(QPointF(0.0, 0.0), face, text)
    bounds, tall = path.boundingRect(), QFontMetricsF(face).capHeight()
    if bounds.width() <= 0.0 or bounds.height() <= 0.0:
        raise SceneError("This font has no letters for that text. Choose another font or other text")
    if not tall > 0.0:
        tall = bounds.height()

    def spot(item):
        return np.array([(item.x - bounds.center().x()) / tall, -item.y / tall - 0.5, 0.0])

    lines: list[list] = []
    index, kinds = 0, QPainterPath.ElementType
    while index < path.elementCount():
        item = path.elementAt(index)
        here = spot(item)
        if item.type == kinds.MoveToElement:
            lines.append([[here, here, here]])
        elif item.type == kinds.CurveToElement:  # followed by its second handle and its end
            into, end = spot(path.elementAt(index + 1)), spot(path.elementAt(index + 2))
            lines[-1][-1][2] = here
            lines[-1].append([end, into, end])
            index += 2
        elif np.linalg.norm(here - lines[-1][-1][0]) > 1e-6:
            lines[-1].append([here, here, here])
        index += 1
    found = []
    for line in lines:
        if len(line) > 1 and np.linalg.norm(line[0][0] - line[-1][0]) <= 1e-6:  # it ends where it starts
            line[0][1] = line.pop()[1]
        spots = np.array(line)
        x, y = spots[:, 0, 0], spots[:, 0, 1]
        if len(line) > 2 or len(line) == 2 and np.ptp(spots.reshape(-1, 3)[:, :2], axis=0).min() > 1e-6:
            if len(line) == 2 or abs(x @ np.roll(y, -1) - y @ np.roll(x, -1)) > 1e-9:
                found.append(spots)
    if not found:
        raise SceneError("This font has no letters for that text. Choose another font or other text")
    if len(found) > MAX_PARTS or sum(map(len, found)) > MAX_POINTS:
        raise SceneError("That is too much text for one object. Split it into shorter pieces")
    return found, bounds.width() / tall


def _text(s: Mapping[str, Any]):
    _need_fonts()
    return _letters(s["text"], s["font"], s["bold"], s["italic"], s["spacing"])


def text_width(s: Mapping[str, Any]) -> float:
    """How wide the text is when its capital letters are 1 high."""
    return _text({**s, "font": s["font"] or usual_font()})[1]


def points_of(kind: str, s: Mapping[str, Any]) -> tuple[np.ndarray, dict[str, Any]]:
    """Return (points with handles, line data), around the middle of the shape."""
    if kind == "ellipse":
        found = _arc(1.0, 0.0, math.tau)
        found = [(found[0][0], found[-1][1], found[0][2]), *found[1:-1]]
        points = np.array([[(x * s["width"] / 2.0, y * s["depth"] / 2.0, 0.0) for x, y in item] for item in found])
        return points, record(["bezier"] * 4, True)
    if kind == "helix":
        points = _helix(s)
        return points, record(["bezier"] * len(points), False)
    if kind == "text":
        lines = _text(s)[0]
        points = np.concatenate(lines) * s["size"]
        return points, record([bend_type(point) for point in points], True, parts=[[len(line), True] for line in lines])
    if kind == "polygon":
        points, spline = _outline(polygon_corners(s))
        radii = dict.fromkeys(range(s["sides"]), s["corner_radius"])
    else:
        points, spline = _outline(star_corners(s))
        radii = {i: s["inner_rounding" if i % 2 else "tip_rounding"] for i in range(len(points))}
    if any(radii.values()):
        points, types, parts, _fresh = round_corners(points, spline, radii)
        spline = record(types, parts=parts)
    return points, spline
