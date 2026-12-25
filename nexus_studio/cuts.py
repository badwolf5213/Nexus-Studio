# SPDX-License-Identifier: GPL-2.0-or-later
"""Cut of 3ds Max: a line of clicked spots that divides every polygon it runs over.

A spot is ``("point", index)``, ``("edge", low, high, part)`` or ``("face", index, x, y, z)``. ``part``
goes from 0 at the lower point number to 1 at the higher one. ``Surface`` follows a straight line on the
screen from one spot to the next over the surface; ``cut`` then divides the polygons, without a view.
"""

from __future__ import annotations

from collections import defaultdict
import math

import numpy as np

from .mesh_ops import _area_normal, _edge
from .poly_tools import _rebuilt
from .scene import MeshData, SceneError, _number

NEAR = 0.5  # a line this close to a point goes through it, in pixels
MAX_SPOTS = 100_000
CROSSES = "The cut crosses itself. Take back the last point, or start again"


def position(mesh: MeshData, spot) -> tuple[float, float, float]:
    if spot[0] == "point":
        return tuple(mesh.vertices[spot[1]])
    if spot[0] == "edge":
        a, b = mesh.vertices[spot[1]], mesh.vertices[spot[2]]
        return tuple(a[axis] + (b[axis] - a[axis]) * spot[3] for axis in range(3))
    return tuple(spot[2:])


def same_place(mesh: MeshData, first, second) -> bool:
    return first[:2] == second[:2] and first[0] == "point" or (
        first[0] == second[0] != "point" and first[1:3 if first[0] == "edge" else 2] == second[1:3 if first[0] == "edge" else 2]
        and math.dist(position(mesh, first), position(mesh, second)) < 1e-9)


# -- following a line over the surface -------------------------------------------


def _inside(outline, x: float, y: float) -> bool:
    found = False
    for (ax, ay), (bx, by) in zip(outline, outline[1:] + outline[:1]):
        if (ay > y) != (by > y) and x < ax + (y - ay) / (by - ay) * (bx - ax):
            found = not found
    return found


def place_on(mesh: MeshData, matrix, index: int, x: float, y: float) -> np.ndarray | None:
    """Where a polygon is under a place on the screen, in the object's space."""
    points = [mesh.vertices[corner] for corner in mesh.faces[index]]
    normal, center = np.array(_area_normal(points)), np.mean(points, axis=0)
    size = np.linalg.norm(normal)
    if size <= 1e-30:
        return None
    normal /= size  # so tiny polygons count as much as large ones
    rows = np.array([matrix[0] - x * matrix[2], matrix[1] - y * matrix[2]])
    try:
        place = np.linalg.solve(np.vstack((rows[:, :3], normal)), np.append(-rows[:, 3], normal @ center))
    except np.linalg.LinAlgError:
        return None
    return place if np.isfinite(place).all() else None


class Surface:
    """A mesh as one view shows it. ``matrix`` has three rows of four and turns a place in the object's
    space into (x * w, y * w, w) on the screen."""

    def __init__(self, mesh: MeshData, matrix, links=None):
        self.mesh, self.matrix = mesh, np.asarray(matrix, dtype=float)
        if links is None:
            at_edge, at_point = defaultdict(list), defaultdict(list)
            for index, face in enumerate(mesh.faces):
                for start, end in zip(face, face[1:] + face[:1]):
                    at_edge[_edge(start, end)].append(index)
                    at_point[start].append(index)
            links = at_edge, at_point
        self.links = self.at_edge, self.at_point = links
        points = np.asarray(mesh.vertices, dtype=float).reshape(-1, 3)
        made = points @ self.matrix[:, :3].T + self.matrix[:, 3]
        self.depth = made[:, 2]
        with np.errstate(divide="ignore", invalid="ignore"):
            self.flat = np.where(self.depth[:, None] > 1e-9, made[:, :2] / self.depth[:, None], np.nan)

    def on_screen(self, place) -> tuple[float, float] | None:
        x, y, w = self.matrix[:, :3] @ np.asarray(place, dtype=float) + self.matrix[:, 3]
        return (float(x / w), float(y / w)) if w > 1e-9 else None

    def faces_of(self, spot) -> list[int]:
        if spot[0] == "face":
            return [spot[1]]
        return self.at_point[spot[1]] if spot[0] == "point" else self.at_edge[_edge(spot[1], spot[2])]

    def spot_at(self, index: int, x: float, y: float, reach: float = 9.0, middle: bool = False):
        """What is under the mouse on this polygon: a corner, a place on an edge, or a place inside."""
        face = self.mesh.faces[index]
        flat = [tuple(map(float, self.flat[corner])) for corner in face]
        if any(not math.isfinite(value) for spot in flat for value in spot):
            return None
        away, corner = min((math.dist(spot, (x, y)), corner) for corner, spot in zip(face, flat))
        if away <= reach:
            return "point", corner
        away, start, end, part = self._on_edge(face, flat, x, y)
        if away <= reach:
            if middle and math.dist((x, y), self.on_screen(position(self.mesh, ("edge", start, end, 0.5)))) <= 1.5 * reach:
                part = 0.5
            return ("edge", start, end, part) if 1e-6 < part < 1.0 - 1e-6 else ("point", start if part < 0.5 else end)
        place = place_on(self.mesh, self.matrix, index, x, y)
        return ("face", index, *map(float, place)) if place is not None else None

    def _on_edge(self, face, flat, x: float, y: float):
        """(distance on the screen, start, end, part) of the closest place on the sides of a polygon."""
        found = []
        for number in range(len(face)):
            (ax, ay), (bx, by) = flat[number], flat[(number + 1) % len(face)]
            length = (bx - ax) ** 2 + (by - ay) ** 2
            part = min(1.0, max(0.0, ((x - ax) * (bx - ax) + (y - ay) * (by - ay)) / length)) if length > 1e-12 else 0.0
            found.append((math.dist((x, y), (ax + part * (bx - ax), ay + part * (by - ay))), number, part))
        away, number, part = min(found)
        start, end = face[number], face[(number + 1) % len(face)]
        near, far = self.depth[start], self.depth[end]  # what is halfway on the screen is not halfway in space
        part = float(part * near / (part * near + (1.0 - part) * far))
        return (away, start, end, part) if start < end else (away, end, start, 1.0 - part)

    def nearest_edge(self, index: int, x: float, y: float, middle: bool = False, reach: float = 14.0):
        """The closest place on any side of a polygon, however far. ``middle`` sticks to the middle of the side."""
        face = self.mesh.faces[index]
        flat = [tuple(map(float, self.flat[corner])) for corner in face]
        if any(not math.isfinite(value) for spot in flat for value in spot):
            return None
        _away, start, end, part = self._on_edge(face, flat, x, y)
        if middle:
            places = [self.on_screen(position(self.mesh, ("edge", start, end, value))) for value in (part, 0.5)]
            part = 0.5 if None not in places and math.dist(*places) <= reach else part
        return "edge", start, end, part

    def _ways(self, index: int, start, way):
        """Where a line on the screen meets the sides of a polygon: [(distance along it, spot)], nearest first."""
        face, found = self.mesh.faces[index], []
        flat = [(float(self.flat[corner][0]) - start[0], float(self.flat[corner][1]) - start[1]) for corner in face]
        side = [way[0] * y - way[1] * x for x, y in flat]
        along = [way[0] * x + way[1] * y for x, y in flat]
        if not all(map(math.isfinite, side)):
            return []
        for number, corner in enumerate(face):
            if abs(side[number]) <= NEAR:
                found.append((along[number], ("point", corner)))
                continue
            after = (number + 1) % len(face)
            if abs(side[after]) <= NEAR or side[number] * side[after] > 0.0:
                continue
            on_screen = side[number] / (side[number] - side[after])
            one, two = side[number] * float(self.depth[corner]), side[after] * float(self.depth[face[after]])
            part, other = one / (one - two), face[after]
            found.append((along[number] + on_screen * (along[after] - along[number]),
                          ("edge", corner, other, part) if corner < other else ("edge", other, corner, 1.0 - part)))
        return sorted(found, key=lambda item: item[0])

    def _beside(self, index: int, first, second) -> bool:
        """Whether both spots lie on the same side of the polygon, so there is nothing to cut."""
        return any(_on_side(first, pair) and _on_side(second, pair) for pair in
                   zip(self.mesh.faces[index], self.mesh.faces[index][1:] + self.mesh.faces[index][:1]))

    def follow(self, first, last) -> tuple[list, bool]:
        """The spots from ``first`` to ``last``, without the first one, and whether the line got there."""
        start, end = (self.on_screen(position(self.mesh, spot)) for spot in (first, last))
        if start is None or end is None:
            return [], False
        length = math.dist(start, end)
        if length < 1e-6:
            return [], False
        way = (end[0] - start[0]) / length, (end[1] - start[1]) / length
        goal, now, here, before, made = set(self.faces_of(last)), first, 0.0, None, []
        for _step in range(len(self.mesh.faces) + 2):
            best = None
            for index in self.faces_of(now):
                if index == before and now[0] != "face":
                    continue
                options = [item for item in self._ways(index, start, way) if item[0] > here + 1e-6 and item[1] != now]
                if index in goal:
                    options = [item for item in options if item[0] < length - 1e-6 and item[1] != last] + [(length, last)]
                outline = None
                for place, spot in options:
                    if not self._beside(index, now, spot):
                        outline = outline or [tuple(map(float, self.flat[corner])) for corner in self.mesh.faces[index]]
                        middle = (here + place) / 2.0
                        if not _inside(outline, start[0] + way[0] * middle, start[1] + way[1] * middle):
                            continue
                    if best is None or spot == last or best[1] != last and self._beside(index, now, spot):
                        best = place, spot, index
                    break
            if best is None or best[0] > length + 1e-6:
                return made, False
            here, now, before = best
            made.append(now)
            if now == last:
                return made, True
            if now[0] == "point":
                before = None  # the line may go on along an edge of the same polygon
        return made, False


# -- dividing the polygons --------------------------------------------------------


def _on_side(spot, pair) -> bool:
    return spot[1] in pair if spot[0] == "point" else spot[0] == "edge" and _edge(*pair) == _edge(spot[1], spot[2])


def _checked(mesh: MeshData, path) -> list[tuple]:
    if not isinstance(path, (list, tuple)) or not 2 <= len(path) <= MAX_SPOTS:
        raise SceneError("Click at least two spots on the model to cut")
    edges, made = mesh.edges, []
    for spot in path:
        kind = spot[0] if isinstance(spot, (list, tuple)) and spot else None
        size, whole = {"point": (2, 1), "edge": (4, 2), "face": (5, 1)}.get(kind, (0, 0))
        if not size or len(spot) != size or any(type(value) is not int for value in spot[1:1 + whole]):
            raise SceneError("A spot of the cut is damaged")
        numbers = [_number(value, "Spot of the cut") for value in spot[1 + whole:]]
        fits = (0 <= spot[1] < len(mesh.vertices) if kind == "point" else 0 <= spot[1] < len(mesh.faces) if kind == "face"
                else spot[1] < spot[2] and (spot[1], spot[2]) in edges and 0.0 < numbers[0] < 1.0)
        if not fits:
            raise SceneError("A spot of the cut is not on this object")
        spot = (*spot[:1 + whole], *numbers)
        if not made or not same_place(mesh, made[-1], spot):
            made.append(spot)
    return made


def _flat(points) -> np.ndarray:
    normal = np.array(_area_normal(points))
    size = np.linalg.norm(normal)
    if size <= 1e-18:
        raise SceneError("One of these polygons has no surface, so it cannot be cut")
    normal /= size
    right = np.cross(normal, np.eye(3)[int(np.argmin(np.abs(normal)))])
    right /= np.linalg.norm(right)
    spots = np.array(points, dtype=float)
    flat = np.stack((spots @ right, spots @ np.cross(normal, right)), axis=1)
    return flat, right, np.cross(normal, right)


def _size(flat, piece) -> float:
    x, y = flat[piece, 0], flat[piece, 1]
    x, y = x - x[0], y - y[0]
    return float((x * np.roll(y, -1) - y * np.roll(x, -1)).sum() / 2.0)


def _crossing(p, q, a, b) -> bool:
    def side(one, two, three):
        return (two[0] - one[0]) * (three[1] - one[1]) - (two[1] - one[1]) * (three[0] - one[0])
    return side(p, q, a) * side(p, q, b) <= 0.0 and side(a, b, p) * side(a, b, q) <= 0.0


def _clear(flat, piece, chain) -> bool:
    """Whether a chain of corners runs through the inside of a piece without touching it on the way."""
    spots = [tuple(spot) for spot in flat.tolist()]
    outline = [spots[item] for item in piece]
    sides = list(zip(piece, piece[1:] + piece[:1]))
    steps = list(zip(chain, chain[1:]))
    for number, (one, two) in enumerate(steps):
        if any(not {one, two} & {a, b} and _crossing(spots[one], spots[two], spots[a], spots[b])
               for a, b in (*sides, *steps[:number])):
            return False
        if not _inside(outline, (spots[one][0] + spots[two][0]) / 2.0, (spots[one][1] + spots[two][1]) / 2.0):
            return False
    return True


def _shares(flat, corner_count: int, spot) -> np.ndarray:
    """How much every corner counts at a place inside (mean value coordinates)."""
    away = flat[:corner_count] - spot
    far = np.linalg.norm(away, axis=1)
    if far.min() <= 1e-12:
        return (np.arange(corner_count) == far.argmin()).astype(float)
    after = np.roll(away, -1, axis=0)
    angle = np.arctan2(away[:, 0] * after[:, 1] - away[:, 1] * after[:, 0], (away * after).sum(axis=1))
    half = np.tan(angle / 2.0)
    share = (np.roll(half, 1) + half) / far
    return share / share.sum()


def _window(flat, count: int, loop) -> list[list[int]]:
    """Divide a polygon around a closed line inside it. A polygon cannot have a hole, so two edges lead to it."""
    outer = list(range(count))
    if _size(flat, loop) < 0.0:
        loop = loop[::-1]
    if not _clear(flat, outer, [*loop, loop[0]]) or len(loop) < 3:
        raise SceneError(CROSSES)

    def bridges(inner):
        for a, b in sorted(((a, b) for a in inner for b in outer),
                           key=lambda pair: math.dist(flat[loop[pair[0]]], flat[pair[1]])):
            if _clear(flat, outer, [loop[a], b]) and not any(
                    loop[a] not in side and _crossing(flat[loop[a]], flat[b], flat[side[0]], flat[side[1]])
                    for side in zip(loop, loop[1:] + loop[:1])):
                yield a, b

    size = len(loop)
    for first, corner in bridges(range(size)):
        for second, other in bridges(sorted((item for item in range(size) if item != first),
                                            key=lambda item: abs((item - first) % size - size / 2.0))[:8]):
            if other == corner or _crossing(flat[loop[first]], flat[corner], flat[loop[second]], flat[other]):
                continue
            pieces = [list(loop)]
            for a, b, p, q in ((first, second, corner, other), (second, first, other, corner)):
                pieces.append([(p + step) % count for step in range((q - p) % count + 1)]
                              + [loop[(b - step) % size] for step in range((b - a) % size + 1)])
            if min(_size(flat, piece) for piece in pieces) > 0.0:
                return pieces
    raise SceneError("There is no room for this cut. Draw it a little further from the edges")


def cut(mesh: MeshData, path, closed: bool = False) -> list[tuple[int, int]]:
    """Divide the polygons along the path. Returns the new edges. A loose end inside a polygon is left out."""
    if type(closed) is not bool:
        raise SceneError("Closed must be on or off")
    path = _checked(mesh, path)
    if closed and len(path) > 2 and same_place(mesh, path[0], path[-1]):
        path.pop()
    firm = [number for number, spot in enumerate(path) if spot[0] != "face"]
    if closed and firm:
        path = path[firm[0]:] + path[:firm[0] + 1]
    elif not closed:
        path = path[firm[0]:firm[-1] + 1] if firm else []
    if closed and not firm:
        if len(path) < 3 or len({spot[1] for spot in path}) > 1:
            raise SceneError("A closed cut needs at least three spots")
    elif len(path) < 2:
        raise SceneError("The cut has to run from one edge of a polygon to another")

    at_edge, at_point = defaultdict(list), defaultdict(list)
    for index, face in enumerate(mesh.faces):
        for start, end in zip(face, face[1:] + face[:1]):
            at_edge[_edge(start, end)].append(index)
            at_point[start].append(index)
    vertices, added, names = list(mesh.vertices), defaultdict(dict), []
    for spot in path:  # a spot used twice, such as the first one of a closed line, is one point
        if spot[0] == "point":
            names.append(spot[1])
            continue
        if spot[0] == "edge":
            own = added[spot[1], spot[2]]
            known = next((name for part, name in own.items() if abs(part - spot[3]) < 1e-9), None)
            if known is not None:
                names.append(known)
                continue
            own[spot[3]] = len(vertices)
        names.append(len(vertices))
        vertices.append(position(mesh, spot))
    if len(vertices) > 2_000_000:
        raise SceneError("Cut would make more than two million points")

    chains = defaultdict(list)  # polygon -> [names of the points across it]
    if not firm:
        chains[path[0][1]].append(names)
    else:
        begin = 0
        for number in range(1, len(path)):
            if path[number][0] == "face":
                continue
            first, last, between = path[begin], path[number], path[begin + 1:number]
            shared = [index for index in (at_point[first[1]] if first[0] == "point" else at_edge[first[1:3]])
                      if index in (at_point[last[1]] if last[0] == "point" else at_edge[last[1:3]])]
            if between:
                shared = [index for index in shared if all(spot[1] == index for spot in between)]
            elif any(_on_side(first, pair) and _on_side(last, pair) for index in shared for pair in
                     zip(mesh.faces[index], mesh.faces[index][1:] + mesh.faces[index][:1])):
                begin = number  # it runs along an edge that is there already
                continue
            if not shared:
                raise SceneError("The cut leaves the surface between two spots")
            chains[shared[0]].append(names[begin:number + 1])
            begin = number
    if not chains:
        raise SceneError("There is an edge along this line already")

    faces, sources, made = [], [], set()
    uv_maps = {name: [] for name in mesh.uv_maps}
    grown = {index for edge in added for index in at_edge[edge]} | set(chains)
    for index, face in enumerate(mesh.faces):
        if index not in grown:
            faces.append(face)
            sources.append(index)
            for name in uv_maps:
                uv_maps[name].append(list(mesh.uv_maps[name][index]))
            continue
        ring, uvs = [], {name: [] for name in mesh.uv_maps}
        for corner, start in enumerate(face):
            after = (corner + 1) % len(face)
            end = face[after]
            steps = [(0.0, start), *sorted((part if start < end else 1.0 - part, name)
                                           for part, name in added.get(_edge(start, end), {}).items())]
            for part, name in steps:
                ring.append(name)
                for label, own in uvs.items():
                    one, two = mesh.uv_maps[label][index][corner], mesh.uv_maps[label][index][after]
                    own.append(tuple(one[axis] + (two[axis] - one[axis]) * part for axis in range(2)))
        count, pieces = len(ring), [list(range(len(ring)))]
        if index in chains:
            flat, right, up = _flat([vertices[name] for name in ring])
            local = {name: number for number, name in enumerate(ring)}
            inner = [name for chain in chains[index] for name in chain if name not in local]
            for name in inner:
                if name in local:
                    raise SceneError(CROSSES)
                local[name] = len(ring)
                ring.append(name)
                spot = np.array(vertices[name]) @ np.stack((right, up), axis=1)
                share = _shares(flat, count, spot)
                flat = np.vstack((flat, spot))
                for own in uvs.values():
                    own.append(tuple(float(value) for value in share @ np.array(own[:count], dtype=float)))
            if not firm:
                loop = [local[name] for name in names]
                pieces = _window(flat, count, loop)
                made.update(_edge(ring[a], ring[b]) for a, b in zip(loop, loop[1:] + loop[:1]))
            else:
                for chain in chains[index]:
                    pieces = _across(flat, pieces, [local[name] for name in chain])
                    made.update(_edge(a, b) for a, b in zip(chain, chain[1:]))
        for piece in pieces:
            faces.append(tuple(ring[item] for item in piece))
            sources.append(index)
            for name, own in uvs.items():
                uv_maps[name].append([own[item] for item in piece])
    _rebuilt(mesh, vertices, faces, uv_maps, sources)
    return sorted(made)


def _across(flat, pieces, chain) -> list[list[int]]:
    """Divide the piece a chain runs through."""
    if chain[0] == chain[-1]:
        raise SceneError("Start and end a cut inside one polygon at different spots, or keep it off the edges")
    for number, piece in enumerate(pieces):
        if chain[0] not in piece or chain[-1] not in piece:
            continue
        if len(chain) == 2 and (piece.index(chain[0]) - piece.index(chain[1])) % len(piece) in (1, len(piece) - 1):
            return pieces  # cut here before
        if not _clear(flat, piece, chain):
            continue
        a, b = piece.index(chain[0]), piece.index(chain[-1])
        turned = piece[a:] + piece[:a]
        split = (b - a) % len(piece)
        parts = turned[:split + 1] + chain[-2:0:-1], turned[split:] + chain[:-1]
        if min(_size(flat, part) for part in parts) > 1e-12 * _size(flat, piece):
            return pieces[:number] + list(parts) + pieces[number + 1:]
    raise SceneError(CROSSES)
