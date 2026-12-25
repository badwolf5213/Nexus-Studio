# SPDX-License-Identifier: GPL-2.0-or-later
"""Extrude, inset, bevel and chamfer for polygon meshes.

Every function builds a new mesh and checks it before the given one changes, and never
edits a list in place. A drag preview can therefore share lists with the original mesh.
"""

from __future__ import annotations

from collections import defaultdict
import math

from .scene import MeshData, SceneError, _number
from .smoothing import auto_groups

_BEVEL_BLEND = 60.0  # a two-step bevel turns 53 degrees at a time
_FLAT = math.cos(math.radians(0.5))  # polygons this close to one plane have no edge between them
_LIMIT = 2_000_000
TOO_FAR = "That is too far: edges would cross each other. Use a smaller amount"


# -- small vector helpers -------------------------------------------------

def _dot3(left, right) -> float:
    return left[0] * right[0] + left[1] * right[1] + left[2] * right[2]


def _sub(left, right):
    return left[0] - right[0], left[1] - right[1], left[2] - right[2]


def _add(point, direction, amount=1.0):
    return (point[0] + direction[0] * amount, point[1] + direction[1] * amount, point[2] + direction[2] * amount)


def _cross(a, b):
    return a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]


def _unit(vector):
    length = math.sqrt(_dot3(vector, vector))
    if not math.isfinite(length) or length <= 1e-12:
        raise SceneError("This works only on edges and polygons that have a size")
    return vector[0] / length, vector[1] / length, vector[2] / length


def _area_normal(points):
    """Return the normal of a polygon, twice as long as its area."""
    origin = points[0]
    total = (0.0, 0.0, 0.0)
    for index in range(1, len(points) - 1):
        total = _add(total, _cross(_sub(points[index], origin), _sub(points[index + 1], origin)))
    return total


def _edge(a: int, b: int) -> tuple[int, int]:
    return (a, b) if a < b else (b, a)


def _inward(first, second, amount: float):
    """Return the shortest move that ends ``amount`` away from both edges."""
    together = 1.0 + _dot3(first, second)
    if together < 1e-4:
        raise SceneError("Two of these edges meet in a corner that is too sharp")
    return tuple(amount * (first[i] + second[i]) / together for i in range(3))


def _moved_uv(points, uvs, corner: int, move):
    """Return the texture spot ``move`` away from a corner, in the plane of its polygon."""
    before, after = corner - 1, (corner + 1) % len(points)
    a, b = _sub(points[before], points[corner]), _sub(points[after], points[corner])
    aa, bb, ab = _dot3(a, a), _dot3(b, b), _dot3(a, b)
    determinant = aa * bb - ab * ab
    if determinant <= 1e-12 * aa * bb:  # a point on a straight side
        along = _dot3(move, b) / bb if bb > 0.0 else 0.0
        first, second = 0.0, along
    else:
        ma, mb = _dot3(move, a), _dot3(move, b)
        first, second = (ma * bb - mb * ab) / determinant, (mb * aa - ma * ab) / determinant
    here = uvs[corner]
    return tuple(here[i] + first * (uvs[before][i] - here[i]) + second * (uvs[after][i] - here[i]) for i in range(2))


def _flat_uvs(points):
    """Lay one polygon flat into the 0-1 square."""
    normal = _unit(_area_normal(points))
    axis_u = _unit(_cross((1.0, 0.0, 0.0) if abs(normal[0]) < 0.9 else (0.0, 1.0, 0.0), normal))
    axis_v = _cross(normal, axis_u)
    flat = [(_dot3(point, axis_u), _dot3(point, axis_v)) for point in points]
    lows = [min(point[i] for point in flat) for i in range(2)]
    spans = [max(point[i] for point in flat) - lows[i] for i in range(2)]
    return [tuple((point[i] - lows[i]) / spans[i] if spans[i] > 1e-12 else 0.5 for i in range(2)) for point in flat]


def _check_outline(points, normal):
    """Refuse a polygon that turned over or whose sides cross. ``normal`` is the one it had."""
    count = len(points)
    if _dot3(_area_normal(points), normal) <= 1e-14:
        raise SceneError(TOO_FAR)
    if not 4 <= count <= 256:
        return
    drop = max(range(3), key=lambda axis: abs(normal[axis]))
    u, v = [axis for axis in range(3) if axis != drop]
    flat = [(point[u], point[v]) for point in points]

    def side(a, b, c):
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    for i in range(count):
        a, b = flat[i], flat[(i + 1) % count]
        for j in range(i + 2, count):
            if (j + 1) % count == i:
                continue
            c, d = flat[j], flat[(j + 1) % count]
            if (max(a[0], b[0]) < min(c[0], d[0]) or max(c[0], d[0]) < min(a[0], b[0])
                    or max(a[1], b[1]) < min(c[1], d[1]) or max(c[1], d[1]) < min(a[1], b[1])):
                continue
            if side(a, b, c) * side(a, b, d) < -1e-24 and side(c, d, a) * side(c, d, b) < -1e-24:
                raise SceneError(TOO_FAR)


def _replace(mesh: MeshData, candidate: MeshData) -> None:
    mesh.vertices = candidate.vertices
    mesh.faces = candidate.faces
    mesh.uv_maps = candidate.uv_maps
    mesh.active_uv_map = candidate.active_uv_map
    mesh.face_material_ids = candidate.face_material_ids
    mesh.face_smoothing = candidate.face_smoothing


# -- polygons -------------------------------------------------------------

def bevel_faces(mesh: MeshData, face_indices: list[int], height: float, outline: float = 0.0,
                separate: bool = False) -> tuple[tuple[int, ...], tuple[int, ...]]:
    """Raise polygons by ``height`` and make their outline larger or smaller, as 3ds Max Bevel does.

    Without a height a negative outline is an inset. Polygons that touch move as one area,
    unless ``separate`` is on. Returns the raised polygons, which keep their numbers, and the
    new polygons around them.
    """
    height, outline = _number(height, "Bevel height"), _number(outline, "Bevel outline")
    if type(separate) is not bool:
        raise SceneError("Each polygon by itself must be on or off")
    if not isinstance(face_indices, list) or not face_indices:
        raise SceneError("Select one or more polygons first")
    if any(type(index) is not int or not 0 <= index < len(mesh.faces) for index in face_indices):
        raise SceneError("Selected polygon index is outside the mesh")
    if len(set(face_indices)) != len(face_indices):
        raise SceneError("Polygon selection contains duplicates")
    if height == 0.0 and outline == 0.0:
        raise SceneError("Bevel needs a height or an outline")
    if height == 0.0 and outline > 0.0:
        raise SceneError("A larger outline needs a height as well")
    if outline == 0.0 and not separate:
        return mesh.extrude_faces(face_indices, height)

    selected = set(face_indices)
    area, normals = {}, {}
    uses: dict[tuple[int, int], list[tuple[int, int, int]]] = defaultdict(list)
    for index in face_indices:
        face = mesh.faces[index]
        area[index] = _area_normal([mesh.vertices[item] for item in face])
        normals[index] = _unit(area[index])
        for start, end in zip(face, face[1:] + face[:1]):
            uses[_edge(start, end)].append((start, end, index))

    # Corners that stay together while they move: all corners of one point in one area.
    leader = {(index, vertex): (index, vertex) for index in face_indices for vertex in mesh.faces[index]}

    def find(corner):
        while leader[corner] != corner:
            leader[corner] = leader[leader[corner]]
            corner = leader[corner]
        return corner

    boundary = []
    for (first, second), pair in uses.items():
        if separate or len(pair) == 1:
            boundary.extend(pair)
            continue
        if len(pair) > 2:
            raise SceneError("Three or more polygons share one of these edges")
        if pair[0][:2] != pair[1][1::-1]:
            raise SceneError("Selected adjacent polygons have inconsistent winding")
        for vertex in (first, second):
            leader[find((pair[0][2], vertex))] = find((pair[1][2], vertex))
    if not boundary and height == 0.0:
        raise SceneError("There is nothing around these polygons to inset from. Select fewer polygons")

    going, coming = {}, {}  # the outline edge that leaves, and the one that reaches, each group of corners
    for start, end, index in boundary:
        inward = _unit(_cross(normals[index], _sub(mesh.vertices[end], mesh.vertices[start])))
        for table, vertex in ((going, start), (coming, end)):
            if table.setdefault(find((index, vertex)), inward) is not inward:
                raise SceneError("These polygons touch themselves at a single point")
    sums: dict = defaultdict(lambda: (0.0, 0.0, 0.0))
    for index in face_indices:
        for vertex in mesh.faces[index]:
            corner = find((index, vertex))
            sums[corner] = _add(sums[corner], area[index])
    shifts, moved = {}, {}
    vertices = list(mesh.vertices)
    staying = {vertex for start, end, _index in boundary for vertex in (start, end)}
    staying.update(vertex for index, face in enumerate(mesh.faces) if index not in selected for vertex in face)
    for corner, normal in sums.items():
        vertex = corner[1]
        shift = (_inward(going[corner], coming[corner], -outline)
                 if outline and corner in going and corner in coming else (0.0, 0.0, 0.0))
        shifts[corner] = shift
        target = _add(mesh.vertices[vertex], shift)
        if height:
            target = _add(target, _unit(normal), height)
        if vertex in staying:
            moved[corner] = len(vertices)
            vertices.append(target)
        else:
            moved[corner] = vertex
            vertices[vertex] = target

    faces = list(mesh.faces)
    for index in face_indices:
        face = mesh.faces[index]
        faces[index] = tuple(moved[find((index, vertex))] for vertex in face)
        if outline:
            flat = [_add(mesh.vertices[vertex], shifts[find((index, vertex))]) for vertex in face]
            _check_outline(flat, area[index])
            for corner in range(len(face)):
                after = (corner + 1) % len(face)
                old = _sub(mesh.vertices[face[after]], mesh.vertices[face[corner]])
                if _dot3(_sub(flat[after], flat[corner]), old) <= 1e-9 * _dot3(old, old):
                    raise SceneError(TOO_FAR)
    for start, end, index in boundary:
        faces.append((start, end, moved[find((index, end))], moved[find((index, start))]))

    uv_maps = {}
    for name, old in mesh.uv_maps.items():
        fresh = [list(corners) for corners in old]
        if outline:
            for index in face_indices:
                face = mesh.faces[index]
                points = [mesh.vertices[vertex] for vertex in face]
                fresh[index] = [_moved_uv(points, old[index], corner, shifts[find((index, vertex))])
                                for corner, vertex in enumerate(face)]
        for start, end, index in boundary:
            if height == 0.0:  # the ring keeps the picture where it was
                first, second = mesh.faces[index].index(start), mesh.faces[index].index(end)
                fresh.append([old[index][first], old[index][second], fresh[index][second], fresh[index][first]])
            else:
                wide = math.dist(mesh.vertices[start], mesh.vertices[end])
                tall = math.copysign(math.hypot(height, outline), height)
                fresh.append([(0.0, 0.0), (wide, 0.0), (wide, tall), (0.0, tall)])
        uv_maps[name] = fresh
    materials = mesh.face_material_ids and mesh.face_material_ids + [
        mesh.face_material_ids[index] for _start, _end, index in boundary]
    smoothing = mesh.face_smoothing and mesh.face_smoothing + [
        0 if height else mesh.face_smoothing[index] for _start, _end, index in boundary]
    candidate = MeshData(vertices, faces, uv_maps, mesh.active_uv_map, list(materials), list(smoothing))
    candidate.validate()
    _replace(mesh, candidate)
    return tuple(face_indices), tuple(range(len(faces) - len(boundary), len(faces)))


# -- edges ----------------------------------------------------------------

def _round_new_faces(candidate: MeshData, kept: list[int]) -> None:
    candidate.face_smoothing = auto_groups(
        candidate.vertices, candidate.faces, _BEVEL_BLEND,
        range(len(kept), len(candidate.faces)), kept + [0] * (len(candidate.faces) - len(kept)))


def _bevel_depth(depth) -> float:
    depth = _number(depth, "Chamfer depth")
    if not -1.0 <= depth <= 1.0:
        raise SceneError("Chamfer depth must be from -1 to 1")
    return depth


def _without_returns(ring: list[int]) -> list[int]:
    """A ring of points without the parts that run out and straight back."""
    found: list[int] = []
    for item in ring:
        if found and found[-1] == item:
            continue
        if len(found) > 1 and found[-2] == item:
            found.pop()
        else:
            found.append(item)
    while len(found) > 2 and (found[0] == found[-1] or found[1] == found[-1] or found[0] == found[-2]):
        if found[0] == found[-1]:
            found.pop()
        elif found[1] == found[-1]:
            del found[0]
        else:
            found.pop()
    return found


def _bevel_numbers(width, segments):
    width = _number(width, "Bevel width")
    if width <= 0.0:
        raise SceneError("Bevel width must be greater than zero")
    if type(segments) is not int or not 1 <= segments <= 16:
        raise SceneError("Bevel segments must be an integer from 1 to 16")
    return width


def _edge_uses(mesh: MeshData) -> dict[tuple[int, int], list[tuple[int, int, int]]]:
    uses: dict[tuple[int, int], list[tuple[int, int, int]]] = defaultdict(list)
    for index, face in enumerate(mesh.faces):
        for start, end in zip(face, face[1:] + face[:1]):
            uses[_edge(start, end)].append((start, end, index))
    return uses


def _fan(mesh, vertex, incident):
    """Return the polygons around a point in order, as (polygon, corner), and whether they close."""
    leaving, arriving = {}, set()
    for index, corner in incident:
        face = mesh.faces[index]
        after, before = face[(corner + 1) % len(face)], face[corner - 1]
        if after in leaving or before in arriving:
            raise SceneError("Polygons around this edge need a consistent polygon winding, "
                             "with at most two polygons on every edge")
        leaving[after] = (index, corner, before)
        arriving.add(before)
    starts = [after for after in leaving if after not in arriving]
    if len(starts) > 1:
        raise SceneError("Parts of this mesh touch at a single point. Weld or separate them first")
    spoke = start = starts[0] if starts else next(iter(leaving))
    order = []
    while spoke in leaving:
        index, corner, spoke_after = leaving[spoke]
        order.append((index, corner))
        spoke = spoke_after
        if spoke == start:
            break
    if len(order) != len(leaving):
        raise SceneError("Parts of this mesh touch at a single point. Weld or separate them first")
    return order, not starts


class _Chamfer:
    """One bevel of any set of edges. Every point on them is opened up, one at a time."""

    def __init__(self, mesh: MeshData, edges, width: float, segments: int, uses, depth: float = 0.5):
        self.mesh, self.width, self.segments, self.depth = mesh, width, segments, depth
        self.shared: dict[tuple, int] = {}
        self.domes: dict[int, int] = {}  # cap -> the point in its middle
        self.edges = list(edges)
        self.chosen = set(self.edges)
        self.uses = uses
        self.vertices = list(mesh.vertices)
        self.areas: dict[int, tuple] = {}
        self.corners: dict[tuple[int, int], list[int]] = {}  # (polygon, corner) -> points that replace it
        self.rows: dict[tuple[tuple[int, int], int], list[int]] = {}  # (edge, end) -> points across the bevel
        self.caps: list[tuple[list[int], int]] = []
        self.gone: set[int] = set()
        self.incident = defaultdict(list)
        touched = {vertex for edge in self.edges for vertex in edge}
        for index, face in enumerate(mesh.faces):
            for corner, vertex in enumerate(face):
                if vertex in touched:
                    self.incident[vertex].append((index, corner))

    def _area(self, index: int):
        if index not in self.areas:
            self.areas[index] = _area_normal([self.mesh.vertices[item] for item in self.mesh.faces[index]])
        return self.areas[index]

    def _side(self, index: int, corner: int, leaving: bool):
        """Return the direction into a polygon, away from one of the two edges at a corner."""
        face = self.mesh.faces[index]
        a, b = (face[corner], face[(corner + 1) % len(face)]) if leaving else (face[corner - 1], face[corner])
        return _unit(_cross(_unit(self._area(index)), _unit(_sub(self.mesh.vertices[b], self.mesh.vertices[a]))))

    def _new(self, point) -> int:
        self.vertices.append(point)
        return len(self.vertices) - 1

    def _slide(self, vertex: int, other: int, inward) -> int:
        """Place a point on an edge that stays, so that the bevel gets its full width there."""
        along = _unit(_sub(self.mesh.vertices[other], self.mesh.vertices[vertex]))
        slope = _dot3(inward, along)
        return self._new(_add(self.mesh.vertices[vertex], along, self.width / slope if slope > 0.05 else self.width))

    def _profile(self, first: int, last: int, vertex: int) -> list[int]:
        """The points across the bevel. Depth 0 is flat, 0.5 round, 1 the old corner; below zero is hollow."""
        a, b, control = self.vertices[first], self.vertices[last], self.mesh.vertices[vertex]
        if self.depth < 0.0:
            control = tuple(a[i] + b[i] - control[i] for i in range(3))
        most = abs(self.depth)
        round_part, sharp = 2.0 * min(most, 1.0 - most), max(0.0, 2.0 * most - 1.0)
        row = [first]
        for step in range(1, self.segments):
            if first == last:
                row.append(first)
                continue
            if self.depth == 1.0:
                row.append(self._on_corner(first, last, vertex, step))
                continue
            t = step / self.segments
            flat, corner = 1.0 - round_part - sharp, 2.0 * min(t, 1.0 - t)
            curve = 2.0 * (1.0 - t) * t
            near, far = (1.0 - corner, 0.0) if t <= 0.5 else (0.0, 1.0 - corner)
            parts = (flat * (1.0 - t) + round_part * (1.0 - t) ** 2 + sharp * near,
                     round_part * curve + sharp * corner, flat * t + round_part * t * t + sharp * far)
            row.append(self._new(tuple(parts[0] * a[i] + parts[1] * control[i] + parts[2] * b[i] for i in range(3))))
        return [*row, last]

    def _dome(self, points, vertex: int) -> int:
        """The middle of a corner where three or more bevels meet, as round as the bevels are."""
        middle = tuple(math.fsum(self.vertices[item][i] for item in points) / len(points) for i in range(3))
        most = abs(self.depth)
        reach = 2.0 * min(most, 1.0 - most) * 2.0 / 3.0 + max(0.0, 2.0 * most - 1.0)
        return self._new(_add(middle, _sub(self.mesh.vertices[vertex], middle), math.copysign(reach, self.depth)))

    def _on_corner(self, first: int, last: int, vertex: int, step: int) -> int:
        """A point on the old outline. Bevels that meet at a corner share these, so nothing lies on top of itself."""
        if 2 * step == self.segments:
            key = vertex, None, 0
            place = self.mesh.vertices[vertex]
        else:
            start, count = (first, step) if 2 * step < self.segments else (last, self.segments - step)
            key = vertex, start, count
            place = _add(self.vertices[start], _sub(self.mesh.vertices[vertex], self.vertices[start]),
                         2.0 * count / self.segments)
        if key not in self.shared:
            self.shared[key] = self._new(place)
        return self.shared[key]

    def _open(self, vertex: int):
        mesh = self.mesh
        order, closed = _fan(mesh, vertex, self.incident[vertex])
        count = len(order)

        def spoke_in(position):  # the point at the other end of the edge a polygon starts from
            index, corner = order[position % count]
            face = mesh.faces[index]
            return face[(corner + 1) % len(face)]

        def spoke_out(position):
            index, corner = order[position % count]
            return mesh.faces[index][corner - 1]

        # cuts[i]: the beveled edge lies between polygon cuts[i] - 1 and polygon cuts[i].
        cuts = [position for position in range(0 if closed else 1, count)
                if _edge(vertex, spoke_in(position)) in self.chosen]
        edges = [_edge(vertex, spoke_in(position)) for position in cuts]
        self.gone.add(vertex)
        between = []  # the single point after each beveled edge, up to the next one
        for number, first in enumerate(cuts):
            last = (cuts[(number + 1) % len(cuts)] - 1) if number + 1 < len(cuts) else (
                cuts[0] - 1 + count if closed and len(cuts) > 1 else None)
            if last is None:
                break
            between.append(self._between(vertex, order, first, last, spoke_out))
        if closed and len(cuts) > 1:
            points = between
            rows = [self._profile(points[number - 1], points[number], vertex) for number in range(len(cuts))] \
                if len(cuts) > 2 else None
            if rows is None:
                row = self._profile(points[1], points[0], vertex)
                rows = [row, row[::-1]]
            else:
                self.caps.append(([item for row in rows for item in row[:-1]], order[0][0]))
                if self.segments > 1 and self.depth != 1.0:
                    self.domes[len(self.caps) - 1] = self._dome(points, vertex)
        elif closed:
            rows = [self._close_end(vertex, order, cuts[0], spoke_in, spoke_out)]
        else:
            rows = self._open_end(vertex, order, cuts, between, spoke_in, spoke_out)
        for edge, row in zip(edges, rows):
            self.rows[edge, vertex] = row

    def _between(self, vertex, order, first, last, spoke_out) -> int:
        """One new point for all polygons between two beveled edges."""
        count = len(order)
        items = [order[position % count] for position in range(first, last + 1)]
        start = self._side(*items[0], True)
        end = self._side(*items[-1], False)
        move = None
        if len(items) == 2:
            flat = _dot3(_unit(self._area(items[0][0])), _unit(self._area(items[1][0]))) > _FLAT
            other = spoke_out(first)
            along = _unit(_sub(self.mesh.vertices[other], self.mesh.vertices[vertex]))
            slopes = _dot3(start, along), _dot3(end, along)
            if not flat and min(slopes) > 0.05:  # stay on the edge in the middle, so both sides stay flat
                move = tuple(part * self.width * (1.0 / slopes[0] + 1.0 / slopes[1]) / 2.0 for part in along)
        if move is None and len(items) > 1 and _dot3(start, end) < -0.7:  # a very wide opening, as on a cone tip
            other = spoke_out(first + (len(items) - 1) // 2)
            move = tuple(part * self.width for part in
                         _unit(_sub(self.mesh.vertices[other], self.mesh.vertices[vertex])))
        point = self._new(_add(self.mesh.vertices[vertex], move or _inward(start, end, self.width)))
        for item in items:
            self.corners[item] = [point]
        return point

    def _close_end(self, vertex, order, cut, spoke_in, spoke_out):
        """The bevel stops here, with polygons all the way around."""
        count = len(order)
        items = [order[(cut + step) % count] for step in range(count)]
        # Edges inside a flat side, such as the diagonal of two triangles, are not where the side ends.
        normals = [_unit(self._area(index)) for index, _corner in items]
        ahead, behind = 1, 1  # how many polygons belong to the side after and before the bevel
        while ahead < count and _dot3(normals[0], normals[ahead]) > _FLAT:
            ahead += 1
        while behind < count and _dot3(normals[-1], normals[-1 - behind]) > _FLAT:
            behind += 1
        if ahead + behind >= count:  # flat all around: end at the nearest edges
            ahead = behind = 1
        after = self._slide(vertex, spoke_out(cut + ahead - 1), self._side(*items[0], True))
        self.corners.update({item: [after] for item in items[:ahead]})
        if ahead + behind == count:  # only one other edge: the bevel ends in a tip on it
            self.corners.update({item: [after] for item in items[ahead:]})
            return [after] * (self.segments + 1)
        before = self._slide(vertex, spoke_in(cut - behind), self._side(*items[-1], False))
        self.corners.update({item: [before] for item in items[count - behind:]})
        row = self._profile(before, after, vertex)
        middle = items[ahead:count - behind]
        if len(middle) == 1:
            self.corners[middle[0]] = row
            return row
        # Close the opening with a small polygon, unless it would fold back onto flat neighbours.
        points = [self.vertices[item] for item in row] + [self.mesh.vertices[vertex]]
        cap = _area_normal(points)
        size = math.sqrt(_dot3(cap, cap))
        around = (0.0, 0.0, 0.0)
        for index, _corner in middle:
            around = _add(around, _unit(self._area(index)))
        reach = math.dist(points[0], points[-2]) ** 2
        if size > 1e-6 * reach and _dot3(cap, around) > -0.5 * size * math.sqrt(_dot3(around, around)):
            self.gone.discard(vertex)
            self.caps.append(([*row, vertex], items[0][0]))
            self.corners[middle[0]] = [vertex, after]
            self.corners[middle[-1]] = [before, vertex]
            return row
        if self.segments == 1:
            a, b = self.vertices[before], self.vertices[after]
            row = [before, self._new(tuple((a[i] + b[i]) / 2.0 for i in range(3))), after]
        half = len(row) // 2
        for item in middle:
            self.corners[item] = [row[half]]
        self.corners[middle[0]] = row[half:]
        self.corners[middle[-1]] = row[:half + 1]
        return row

    def _open_end(self, vertex, order, cuts, between, spoke_in, spoke_out):
        """The point lies on an open border."""
        count = len(order)
        first, last = cuts[0], cuts[-1]
        kept = first > 1 or last < count - 1  # some polygon still needs the old point
        lead = self._slide(vertex, spoke_in(first - 1), self._side(*order[first - 1], False))
        trail = self._slide(vertex, spoke_out(last), self._side(*order[last], True))
        self.corners[order[first - 1]], self.corners[order[last]] = [lead], [trail]
        if first > 1:
            self.corners[order[first - 2]] = [lead, vertex]
        if last < count - 1:
            self.corners[order[last + 1]] = [vertex, trail]
        points = [lead, *between, trail]
        rows = [self._profile(points[number], points[number + 1], vertex) for number in range(len(cuts))]
        ring = [item for row in rows for item in row[:-1]] + [trail]
        if kept:
            self.gone.discard(vertex)
            ring.append(vertex)
        if kept or len(cuts) > 1:
            self.caps.append((ring, order[first][0]))
        return rows

    def build(self) -> tuple[MeshData, list[tuple[int, int]]]:
        mesh = self.mesh
        if len(self.edges) * self.segments * 3 + len(mesh.faces) > _LIMIT:
            raise SceneError("Bevel would exceed the two-million-vertex or face safety limit")
        for vertex in list(self.incident):
            self._open(vertex)
        faces, sources = list(mesh.faces), list(range(len(mesh.faces)))
        uv_maps = {name: [list(corners) for corners in old] for name, old in mesh.uv_maps.items()}
        changed = defaultdict(dict)
        for (index, corner), points in self.corners.items():
            changed[index][corner] = points
        for index, corners in changed.items():
            face = mesh.faces[index]
            old = [mesh.vertices[vertex] for vertex in face]
            new = [corners.get(corner, [vertex]) for corner, vertex in enumerate(face)]
            for corner, points in enumerate(new):
                after = (corner + 1) % len(face)
                side = _sub(old[after], old[corner])
                gap = _sub(self.vertices[new[after][0]], self.vertices[points[-1]])
                if _dot3(gap, side) <= 1e-9 * _dot3(side, side):
                    raise SceneError(TOO_FAR)
            faces[index] = tuple(item for points in new for item in points)
            _check_outline([self.vertices[item] for item in faces[index]], self._area(index))
            for name, maps in mesh.uv_maps.items():
                uv_maps[name][index] = [
                    _moved_uv(old, maps[index], corner, _sub(self.vertices[item], old[corner]))
                    for corner, points in enumerate(new) for item in points]
        long_edges = []
        for edge in self.edges:
            start, end, source = self.uses[edge][0]
            # Rows run from the polygon where the edge arrives to the one where it leaves.
            near, far = self.rows[edge, start][::-1], self.rows[edge, end]
            wide = math.dist(mesh.vertices[start], mesh.vertices[end])
            steps = max(len(near), len(far)) - 1
            if self.depth < 0.0:  # a hollow reaches further along the edge than its ends do
                along = _sub(mesh.vertices[end], mesh.vertices[start])
                if any(_dot3(_sub(self.vertices[two], self.vertices[one]), along) <= 0.0 for one, two in zip(near, far)):
                    raise SceneError(TOO_FAR)
            if self.segments > 1 or steps == 1:
                pieces = [(near[step:step + 2], far[step:step + 2]) for step in range(self.segments)]
            else:  # one end holds an extra point, so the strip stays in one piece
                pieces = [(near, far)]
            for step, (left, right) in enumerate(pieces):
                low, high = step * self.width / self.segments, (step + 1) * self.width / self.segments
                ring = [(item, (wide, low + (high - low) * place / max(1, len(right) - 1)))
                        for place, item in enumerate(right)][::-1]
                ring = [(item, (0.0, low + (high - low) * place / max(1, len(left) - 1)))
                        for place, item in enumerate(left)] + ring
                ring = [part for place, part in enumerate(ring) if part[0] != ring[place - 1][0]]
                faces.append(tuple(item for item, _uv in ring))
                sources.append(source)
                for maps in uv_maps.values():
                    maps.append([uv for _item, uv in ring])
            long_edges.extend((near[step], far[step]) for step in
                              (range(self.segments + 1) if self.segments > 1 else (0, -1)))
        for number, (ring, source) in enumerate(self.caps):
            if number in self.domes:
                middle = self.domes[number]
                spots = _flat_uvs([self.vertices[item] for item in (*ring, middle)])
                for place, item in enumerate(ring):
                    after = (place + 1) % len(ring)
                    faces.append((item, ring[after], middle))
                    sources.append(source)
                    for maps in uv_maps.values():
                        maps.append([spots[place], spots[after], spots[-1]])
                continue
            if self.depth == 1.0:
                ring = _without_returns(ring)
                if len(ring) < 3:
                    continue
            faces.append(tuple(ring))
            sources.append(source)
            for maps in uv_maps.values():
                maps.append(_flat_uvs([self.vertices[item] for item in ring]))
        if len(self.vertices) > _LIMIT or len(faces) > _LIMIT:
            raise SceneError("Bevel would exceed the two-million-vertex or face safety limit")

        numbers, vertices = {}, []
        for index, point in enumerate(self.vertices):
            if index not in self.gone:
                numbers[index] = len(vertices)
                vertices.append(point)
        faces = [tuple(numbers[item] for item in face) for face in faces]
        materials = [mesh.face_material_ids[index] for index in sources] if mesh.face_material_ids else []
        candidate = MeshData(vertices, faces, uv_maps, mesh.active_uv_map, materials)
        for face in faces[len(mesh.faces):]:
            _unit(_area_normal([vertices[item] for item in face]))
        candidate.validate()
        if mesh.face_smoothing:
            # The original polygons come first and stay as they were; the new strips round off together.
            _round_new_faces(candidate, mesh.face_smoothing)
        return candidate, list(dict.fromkeys(_edge(numbers[a], numbers[b]) for a, b in long_edges if a != b))


def _check_uses(edge, pair):
    if len(pair) > 2:
        raise SceneError("Three or more polygons share one of these edges")
    if pair[0][:2] != pair[1][1::-1]:
        raise SceneError("Some polygons face the wrong way, and Bevel needs a consistent polygon winding. Click Unify Normals in the Modify tab first")


def bevel_all_edges(mesh: MeshData, width: float, segments: int = 1) -> None:
    """Bevel every edge between two polygons that do not lie in one plane."""
    width = _bevel_numbers(width, segments)
    if not mesh.faces:
        raise SceneError("Cannot bevel a mesh without polygons")
    uses = _edge_uses(mesh)
    normals = [_unit(_area_normal([mesh.vertices[item] for item in face])) for face in mesh.faces]
    edges = []
    for edge, pair in uses.items():
        if len(pair) == 1:
            continue
        _check_uses(edge, pair)
        if _dot3(normals[pair[0][2]], normals[pair[1][2]]) < _FLAT:
            edges.append(edge)
    if not edges:
        raise SceneError("This mesh has no edges to bevel: all its polygons lie in one plane")
    _replace(mesh, _Chamfer(mesh, edges, width, segments, uses).build()[0])


def bevel_selected_edges(
    mesh: MeshData, selected_edges: list[tuple[int, int]], width: float, segments: int = 1, depth: float = 0.5,
) -> tuple[tuple[int, int], ...]:
    """Bevel the given edges, which may touch each other. Returns the long edges of the bevel."""
    width, depth = _bevel_numbers(width, segments), _bevel_depth(depth)
    if not isinstance(selected_edges, list) or not selected_edges:
        raise SceneError("Select one or more edges to bevel")
    uses = _edge_uses(mesh)
    edges: dict[tuple[int, int], None] = {}
    for edge in selected_edges:
        if not isinstance(edge, (list, tuple)) or len(edge) != 2:
            raise SceneError("Each bevel edge must contain two vertex indices")
        if any(type(index) is not int or not 0 <= index < len(mesh.vertices) for index in edge):
            raise SceneError("Bevel edge references a missing vertex")
        key = _edge(*edge)
        if key not in uses or key in edges:
            raise SceneError("Bevel selection contains a missing or duplicate edge")
        edges[key] = None
    # Like 3ds Max, leave open border edges alone: there is no corner to cut there.
    inner = [edge for edge in edges if len(uses[edge]) > 1]
    if not inner:
        raise SceneError("Bevel needs an edge with a polygon on both sides. These are open border edges")
    for edge in inner:
        _check_uses(edge, uses[edge])
    candidate, result = _Chamfer(mesh, inner, width, segments, uses, depth).build()
    _replace(mesh, candidate)
    return tuple(result)


def unify_normals(mesh: MeshData) -> int:
    """Turn polygons so neighbors face the same way, and closed pieces face outward. Returns how many turned."""
    beside: dict[int, list[tuple[int, bool]]] = {index: [] for index in range(len(mesh.faces))}
    border = set()
    for edge, pair in _edge_uses(mesh).items():
        if len(pair) == 2:
            (a, b, one), (c, d, two) = pair
            beside[one].append((two, (a, b) == (c, d)))
            beside[two].append((one, (a, b) == (c, d)))
        else:
            border.update(item[2] for item in pair)
    turned, seen = set(), {}
    for first in beside:
        if first in seen:
            continue
        seen[first], piece = False, [first]
        for index in piece:
            for other, odd in beside[index]:
                if other not in seen:
                    seen[other] = seen[index] != odd
                    piece.append(other)
        if border.isdisjoint(piece):
            origin, volume = mesh.vertices[mesh.faces[first][0]], 0.0
            for index in piece:
                points = [tuple(value - start for value, start in zip(mesh.vertices[item], origin))
                          for item in mesh.faces[index]]
                part = _dot3(points[0], _area_normal(points))
                volume += -part if seen[index] else part
            inside_out = volume < 0.0
        else:  # an open surface has no outside: the side most polygons show wins
            inside_out = 2 * sum(seen[index] for index in piece) > len(piece)
        turned.update(index for index in piece if seen[index] != inside_out)
    if turned:
        candidate = MeshData(
            list(mesh.vertices), [face[::-1] if index in turned else face for index, face in enumerate(mesh.faces)],
            {name: [list(reversed(uvs)) if index in turned else list(uvs) for index, uvs in enumerate(maps)]
             for name, maps in mesh.uv_maps.items()}, mesh.active_uv_map)
        candidate.validate()
        mesh._inherit_face_data(candidate)
        _replace(mesh, candidate)
    return len(turned)
