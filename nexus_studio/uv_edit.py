# SPDX-License-Identifier: GPL-2.0-or-later
"""Editing a UV map by its points, edges and polygons, as the Edit UVWs window of 3ds Max does.

A point of the UV map belongs to every polygon that is joined there, so moving it takes them along.
Polygons come apart where the map is cut already, and at the seams that Break makes.
"""

from __future__ import annotations

import math

import numpy as np

from .uv_unwrap import _areas, _joined, _key, edge_uses, pack_boxes, pieces_of, split_edges, touching

LEVELS = ("vertex", "edge", "polygon")


class UvEditError(ValueError):
    """Something the user can put right."""


class UvLayout:
    """One UV map as numbered points, edges and pieces. Corners are counted through all polygons."""

    def __init__(self, mesh, uvs):
        self.mesh, self.uvs = mesh, uvs
        self.faces, number = touching(mesh)
        self.uses = edge_uses(self.faces)
        seams = {_key(number[one], number[two]) for one, two in mesh.seams
                 if one < len(mesh.vertices) and two < len(mesh.vertices)}
        self.cuts = split_edges(self.faces, uvs, self.uses) | {edge for edge in seams if edge in self.uses}
        self.counts = np.array([len(face) for face in self.faces], dtype=np.intp)
        self.starts = np.concatenate(([0], np.cumsum(self.counts)[:-1])) if len(self.counts) else np.zeros(0, dtype=np.intp)
        self.face_of = np.repeat(np.arange(len(self.faces)), self.counts)
        spots = np.array([spot for face in uvs for spot in face], dtype=float).reshape(-1, 2)

        owner = list(range(len(spots)))

        def root(corner):
            while owner[corner] != corner:
                owner[corner] = owner[owner[corner]]
                corner = owner[corner]
            return corner

        starts = self.starts.tolist()
        ends, cut, places_of = [], [], []
        for edge, places in self.uses.items():
            corners = [(starts[face] + at, starts[face] + (at + 1) % len(self.faces[face])) for face, at in places]
            if len(places) == 2 and edge not in self.cuts and _joined(self.faces, places):
                (a, b), (c, d) = corners
                owner[root(a)] = root(d)
                owner[root(b)] = root(c)
                ends.append((a, b))
                cut.append(False)
                places_of.append((a, c))
            else:
                for one, two in corners:
                    ends.append((one, two))
                    cut.append(True)
                    places_of.append((one,))
        roots = np.array([root(corner) for corner in range(len(spots))], dtype=np.intp)
        _unique, first, self.point_of = np.unique(roots, return_index=True, return_inverse=True)
        self.point_of = self.point_of.reshape(-1)
        self.spots = spots[first] if len(spots) else spots
        self.edges = self.point_of[np.array(ends, dtype=np.intp).reshape(-1, 2)]  # the two points of every edge
        self.cut = np.array(cut, dtype=bool)
        self.places = places_of  # the corners where each edge starts, one for every polygon at it
        self.edge_at = {corner: index for index, corners in enumerate(places_of) for corner in corners}
        self.pieces = pieces_of(self.faces, self.cuts, self.uses)
        self.piece_of = np.zeros(len(self.faces), dtype=np.intp)
        for index, group in enumerate(self.pieces):
            self.piece_of[group] = index

    # -- what is chosen ----------------------------------------------------------

    def corners_of(self, faces) -> np.ndarray:
        wanted = np.zeros(len(self.faces), dtype=bool)
        wanted[list(faces)] = True
        return np.flatnonzero(wanted[self.face_of])

    def points(self, level: str, chosen) -> np.ndarray:
        """The points of the chosen corners ("vertex", "edge") or polygons."""
        if level == "polygon":
            return np.unique(self.point_of[self.corners_of(chosen)])
        if level == "edge":
            return np.unique(self.edges[sorted({self.edge_at[corner] for corner in chosen})]) if chosen else np.zeros(0, dtype=np.intp)
        return np.unique(self.point_of[sorted(chosen)]) if chosen else np.zeros(0, dtype=np.intp)

    def whole_pieces(self, level: str, chosen) -> set:
        """The same kind of choice, grown to all of every piece it touches."""
        faces = chosen if level == "polygon" else {int(self.face_of[corner]) for corner in chosen}
        grown = {face for index in {int(self.piece_of[face]) for face in faces} for face in self.pieces[index]}
        return grown if level == "polygon" else set(self.corners_of(grown).tolist())

    # -- what comes out ------------------------------------------------------------

    def change(self, spots) -> dict:
        """What to give ``move_uvs`` so that the points come to lie at these spots."""
        spots = np.asarray(spots, dtype=float)
        moved = (np.abs(spots - self.spots) > 1e-12).any(axis=1)
        corners = np.flatnonzero(moved[self.point_of])
        return {"corners": corners.tolist(), "coordinates": spots[self.point_of[corners]].tolist()}

    def corners_uvs(self, spots) -> list:
        """The UV corners of every polygon with the points at these spots."""
        flat = list(map(tuple, np.asarray(spots, dtype=float)[self.point_of].tolist()))
        return [flat[start:start + count] for start, count in zip(self.starts.tolist(), self.counts.tolist())]

    def model_edges(self, edges) -> list:
        """The edges of the model itself behind these edges of the map, for its seams."""
        found = set()
        for index in edges:
            for corner in self.places[index]:
                face = int(self.face_of[corner])
                own, at = self.mesh.faces[face], corner - int(self.starts[face])
                found.add(_key(own[at], own[(at + 1) % len(own)]))
        return sorted(found)


def box_of(spots) -> tuple[np.ndarray, np.ndarray]:
    return spots.min(axis=0), spots.max(axis=0)


def transformed(layout, points, center, *, scale=(1.0, 1.0), degrees=0.0, offset=(0.0, 0.0)) -> np.ndarray:
    made, center = layout.spots.copy(), np.asarray(center, dtype=float)
    cosine, sine = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    turned = (made[points] - center) * np.asarray(scale, dtype=float) @ np.array(((cosine, sine), (-sine, cosine)))
    made[points] = turned + center + np.asarray(offset, dtype=float)
    return made


def aligned(layout, points, axis: int) -> np.ndarray:
    """All points on one line: ``axis`` 0 puts them above each other, 1 side by side."""
    made = layout.spots.copy()
    low, high = box_of(made[points])
    made[points, axis] = (low[axis] + high[axis]) / 2.0
    return made


def aligned_to_edges(layout, edges) -> np.ndarray:
    """Turn each piece until its longest chosen edge is exactly level or upright, whichever is nearer."""
    made, longest = layout.spots.copy(), {}
    for index in edges:
        one, two = layout.spots[layout.edges[index]]
        length = math.dist(one, two)
        piece = int(layout.piece_of[layout.face_of[layout.places[index][0]]])
        if length > longest.get(piece, (1e-12,))[0]:
            longest[piece] = length, one, two
    if not longest:
        raise UvEditError("Select an edge first: click Edge, then click an edge in this window")
    for piece, (_length, one, two) in longest.items():
        angle = math.degrees(math.atan2(two[1] - one[1], two[0] - one[0]))
        points = layout.points("polygon", layout.pieces[piece])
        made[points] = transformed(layout, points, (one + two) / 2.0, degrees=90.0 * round(angle / 90.0) - angle)[points]
    return made


def straightened(layout, faces) -> np.ndarray:
    """Straighten Selection: turn patches of four-sided polygons into neat rows and columns."""
    chosen = set(faces)
    if not chosen:
        raise UvEditError("Select polygons first")
    if any(len(layout.faces[face]) != 4 for face in chosen):
        raise UvEditError("Straighten works on polygons with four corners. Leave the others out of the selection")
    made, starts, point_of = layout.spots.copy(), layout.starts, layout.point_of
    where = {}  # corner -> the other corner of a joined edge
    for places in layout.places:
        if len(places) == 2:
            where[places[0]], where[places[1]] = places[1], places[0]
    left = set(chosen)
    while left:
        seed = min(left)
        begin = int(starts[seed])
        ring = layout.spots[point_of[begin:begin + 4]]
        area = sum(ring[i][0] * ring[(i + 1) % 4][1] - ring[(i + 1) % 4][0] * ring[i][1] for i in range(4))
        across = [ring[(i + 1) % 4][0] - ring[i][0] for i in range(4)]
        first = int(np.argmax(across) if area >= 0.0 else np.argmin(across))
        square = [(0, 0), (1, 0), (1, 1), (0, 1)] if area >= 0.0 else [(1, 0), (0, 0), (0, 1), (1, 1)]
        grid = {(first + step) % 4 + begin: square[step] for step in range(4)}
        spot_of, patch, at = {}, [seed], 0
        left.discard(seed)
        while at < len(patch):
            start = int(starts[patch[at]])
            at += 1
            for step in range(4):
                corner = start + step
                known = spot_of.setdefault(int(point_of[corner]), grid[corner])
                if known != grid[corner]:
                    raise UvEditError("This selection closes on itself, so it cannot become a flat grid. Break it open first")
                other = where.get(corner)
                if other is None or int(layout.face_of[other]) not in left:
                    continue
                after, before = grid[start + (step + 1) % 4], grid[corner]
                beyond = grid[start + (step + 2) % 4]
                out = after[0] - beyond[0], after[1] - beyond[1]
                face = int(layout.face_of[other])
                base, turn = int(starts[face]), other - int(starts[face])
                grid[base + turn], grid[base + (turn + 1) % 4] = after, before
                grid[base + (turn + 2) % 4] = before[0] + out[0], before[1] + out[1]
                grid[base + (turn + 3) % 4] = after[0] + out[0], after[1] + out[1]
                left.discard(face)
                patch.append(face)
        if len(set(spot_of.values())) != len(spot_of):
            raise UvEditError("Parts of this selection would lie on top of each other. Select fewer polygons")
        lines = []
        for axis in (0, 1):
            lengths = {}
            for face in patch:
                start = int(starts[face])
                for step in range(4):
                    one, two = start + step, start + (step + 1) % 4
                    if grid[one][axis] != grid[two][axis]:
                        lengths.setdefault(min(grid[one][axis], grid[two][axis]), []).append(
                            math.dist(layout.spots[point_of[one]], layout.spots[point_of[two]]))
            place, at_line = 0.0, {min(lengths): 0.0}
            for line in sorted(lengths):
                place += max(float(np.mean(lengths[line])), 1e-9)
                at_line[line + 1] = place
            lines.append(at_line)
        points = np.array(list(spot_of))
        straight = np.array([(lines[0][x], lines[1][y]) for x, y in spot_of.values()])
        old, new = box_of(layout.spots[points]), box_of(straight)
        made[points] = straight + (old[0] + old[1] - new[0] - new[1]) / 2.0
    return made


def welded(layout, points) -> tuple[np.ndarray, list]:
    """Weld Selected: join the chosen points that are one point of the model: (spots, edges that close)."""
    chosen, made, groups = set(np.asarray(points).tolist()), layout.spots.copy(), {}
    vertex = np.array([number for face in layout.faces for number in face], dtype=np.intp)
    for corner in np.flatnonzero(np.isin(layout.point_of, points)).tolist():
        groups.setdefault(int(vertex[corner]), set()).add(int(layout.point_of[corner]))
    joined = [sorted(group) for group in groups.values() if len(group) > 1]
    if not joined:
        raise UvEditError("Nothing to weld. Select points on both sides of a green cut that belong together")
    for group in joined:
        made[group] = layout.spots[group].mean(axis=0)
    closing = [index for index in np.flatnonzero(layout.cut).tolist() if set(layout.edges[index].tolist()) <= chosen]
    return made, closing


def broken(layout, level: str, chosen) -> list:
    """Break: the edges of the map that have to become cuts so that the choice comes loose."""
    if level == "polygon":
        faces = set(chosen)
        found = [index for index, places in enumerate(layout.places)
                 if len(places) == 2 and len({int(layout.face_of[corner]) for corner in places} & faces) == 1]
    elif level == "edge":
        found = [index for index in {layout.edge_at[corner] for corner in chosen} if not layout.cut[index]]
    else:
        points = layout.points(level, chosen)
        found = np.flatnonzero(~layout.cut & np.isin(layout.edges, points).any(axis=1)).tolist()
    if not found:
        raise UvEditError("Select something first" if not chosen else "This is loose already. Drag it away")
    return sorted(found)


def _chosen_pieces(layout, faces) -> list:
    numbers = {int(layout.piece_of[face]) for face in faces} if faces else range(len(layout.pieces))
    return [layout.points("polygon", layout.pieces[number]) for number in sorted(numbers)]


def rescaled(layout, faces=()) -> np.ndarray:
    """Rescale Elements: the picture gets the same sharpness on every piece. Each stays in its place."""
    from .smoothing import FaceLayout
    real = _areas(np.array(layout.mesh.vertices, dtype=float).reshape(-1, 3), FaceLayout(layout.mesh.faces))
    flat = np.column_stack((layout.spots[layout.point_of], np.zeros(len(layout.point_of))))
    after = np.arange(1, len(flat) + 1)
    after[layout.starts + layout.counts - 1] = layout.starts
    first = np.repeat(flat[layout.starts], layout.counts, axis=0)
    inside = 0.5 * np.abs(np.add.reduceat(np.cross(flat - first, flat[after] - first)[:, 2], layout.starts))
    numbers = sorted({int(layout.piece_of[face]) for face in faces}) if faces else range(len(layout.pieces))
    sizes = [(number, float(inside[layout.pieces[number]].sum()), float(real[layout.pieces[number]].sum())) for number in numbers]
    sizes = [size for size in sizes if size[1] > 1e-15 and size[2] > 1e-15]
    if not sizes:
        raise UvEditError("These pieces have no size. Unwrap them again")
    goal = sum(size[1] for size in sizes) / sum(size[2] for size in sizes)
    made = layout.spots.copy()
    for number, area, true in sizes:
        points = layout.points("polygon", layout.pieces[number])
        low, high = box_of(layout.spots[points])
        factor = math.sqrt(goal * true / area)
        made[points] = transformed(layout, points, (low + high) / 2.0, scale=(factor, factor))[points]
    return made


def packed(layout, faces=(), padding: float = 0.02, rotate: bool = True) -> np.ndarray:
    """Pack: lay the pieces side by side inside the square, all at one scale."""
    pieces = _chosen_pieces(layout, faces)
    boxes = [box_of(layout.spots[points]) for points in pieces]
    sizes = [np.maximum(high - low, 1e-9) for low, high in boxes]
    found = pack_boxes([tuple(map(float, size)) for size in sizes], padding, rotate)
    if found is None:
        raise UvEditError("The pieces do not fit with this much Padding. Make it smaller")
    scale, places = found
    made = layout.spots.copy()
    for points, (low, _high), size, (x, y, turned) in zip(pieces, boxes, sizes, places):
        spot = layout.spots[points] - low
        if turned:
            spot = np.column_stack((size[1] - spot[:, 1], spot[:, 0]))
        made[points] = spot * scale + (x, y)
    return made
