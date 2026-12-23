# SPDX-License-Identifier: GPL-2.0-or-later
"""Fit a garment to the Ruth2 or Roth2 body: snug where it should be, hanging where it should hang.

This settles cloth once in the neutral pose. The mesh keeps its points, faces
and UVs; only the positions change. Folds are not tested against each other.
"""
from __future__ import annotations

import heapq
import math
from dataclasses import dataclass

from .clothing_fit import _ensure_rest_fitting, _fit_fingerprint
from .garments import check_garment_choice, garment_details, garment_match
from .ready_made_weights import (
    _body, _check_placement, _closest_on_triangles, _data, _match, _numpy, _reference, _rest_matrices, _weld,
)
from .rigging import RiggingError, _inverse_affine_matrix
from .scene import Scene, SceneError
from .task_control import check_cancelled, report_progress

MAX_GARMENT_POINTS = 20_000
_STEPS = {"all": 45, "waist": 110, "shoulders": 110}
_BAND = 0.03  # meters of fabric held at the waist
_SNUG_GAP = 0.0025
_ITERATIONS = 8
_CELL = 0.05  # meters


@dataclass(frozen=True)
class GarmentClothResult:
    target_id: str
    garment: str
    body: str
    feet: str
    fingerprint: str
    vertices: tuple[tuple[float, float, float], ...]
    typical_move: float
    largest_move: float
    held_points: int
    points_inside_before: int
    points_inside: int


class _Body:
    """Closest-surface queries that reuse nearby triangles while the cloth moves a little."""

    def __init__(self, np, reference, low, high):
        self.np = np
        near = ((reference["centers"] + 0.12 >= low) & (reference["centers"] - 0.12 <= high)).all(axis=1)
        if near.sum() < 32:
            raise SceneError("This garment does not touch the body")
        self.triangles = reference["triangles"][near]
        self.corners, self.centers = reference["corners"][near], reference["centers"][near]
        self.radii = reference["radii"][near]
        # Points repeated along UV seams must share one normal, or cloth would jump there.
        _, inverse = np.unique(np.round(reference["vertices"] / 1e-5).astype(np.int64), axis=0,
                               return_inverse=True)
        inverse = inverse.reshape(-1)
        normals = np.zeros((inverse.max() + 1, 3))
        for corner in range(3):
            np.add.at(normals, inverse[reference["triangles"][:, corner]], reference["normals"])
        normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-12)
        self.normals = normals[inverse]
        self.nearby = None

    def refresh(self, points):
        """List the nearest triangles of each point, working through small blocks of space."""
        np, count = self.np, min(24, len(self.centers))
        cells = np.floor(points / _CELL).astype(np.int64)
        cells, member = np.unique(cells, axis=0, return_inverse=True)
        order = np.argsort(member.reshape(-1), kind="stable")
        ends = np.cumsum(np.bincount(member.reshape(-1)))
        self.nearby = np.zeros((len(points), count), dtype=np.int64)
        half = _CELL * 3.0 ** 0.5 / 2.0
        start = 0
        for cell, end in zip(cells, ends.tolist()):
            inside, start = order[start:end], end
            away = self.centers - (cell + 0.5) * _CELL
            away = np.sqrt(np.einsum("ij,ij->i", away, away))
            # No point in this block can have its closest triangle outside this list.
            listed = np.flatnonzero(away - self.radii <= away.min() + 2.0 * half)
            if len(listed) < count:
                listed = np.argpartition(away - self.radii, count - 1)[:count]
            if len(listed) > count:
                offset = points[inside][:, None] - self.centers[listed]
                gap = np.sqrt(np.einsum("nki,nki->nk", offset, offset)) - self.radii[listed]
                self.nearby[inside] = listed[np.argpartition(gap, count - 1, axis=1)[:, :count]]
            else:
                self.nearby[inside] = listed

    def closest(self, points):
        """Return the closest surface place, its outward direction and the signed distance."""
        np = self.np
        nearby = self.nearby
        places, directions = np.zeros(points.shape), np.zeros(points.shape)
        for start in range(0, len(points), 4096):
            part = slice(start, start + 4096)
            corners = self.corners[nearby[part]]
            gap, factors = _closest_on_triangles(np, points[part][:, None], corners)
            rows = np.arange(len(gap))
            pick = gap.argmin(axis=1)
            factor = factors[rows, pick]
            places[part] = np.einsum("nc,ncj->nj", factor, corners[rows, pick])
            directions[part] = np.einsum(
                "nc,ncj->nj", factor, self.normals[self.triangles[nearby[part][rows, pick]]])
        directions /= np.maximum(np.linalg.norm(directions, axis=1, keepdims=True), 1e-12)
        offset = points - places
        outside = np.einsum("ij,ij->i", offset, directions)
        return places, directions, np.where(outside < 0.0, -1.0, 1.0) * np.linalg.norm(offset, axis=1)


def _fabric(np, points, faces, normals, pairs):
    """Collect length rules: threads, shear, bending and links between inner and outer layers."""
    rules: dict[tuple[int, int], tuple[float, float]] = {}

    def add(first, second, stretch, squeeze):
        if first != second:
            rules.setdefault((min(first, second), max(first, second)), (stretch, squeeze))

    for first, second in pairs.tolist():
        add(first, second, 1.0, 0.6)
    across: dict[tuple[int, int], list[int]] = {}
    for face in faces:
        size = len(face)
        if size == 4:
            add(face[0], face[2], 0.4, 0.2)
            add(face[1], face[3], 0.4, 0.2)
        for number in range(size):
            first, second = face[number], face[(number + 1) % size]
            across.setdefault((min(first, second), max(first, second)), []).append(face[(number + 2) % size])
    rims = [edge for edge, sides in across.items() if len(sides) == 1]
    for sides in across.values():
        if len(sides) == 2:
            add(sides[0], sides[1], 0.05, 0.05)

    # A garment with an inside and an outside surface must keep its thickness.
    direction = normals / np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-12)
    partner = np.full(len(points), -1)
    square = np.einsum("ij,ij->i", points, points)
    for start in range(0, len(points), 512):
        here = points[start:start + 512]
        gap = np.einsum("ij,ij->i", here, here)[:, None] + square - 2.0 * here @ points.T
        gap = np.where(direction[start:start + 512] @ direction.T < -0.5, gap, np.inf)
        pick = gap.argmin(axis=1)
        close = gap[np.arange(len(here)), pick] < 0.012 ** 2
        partner[start:start + 512] = np.where(close, pick, -1)
    for first in np.flatnonzero(partner >= 0).tolist():
        add(first, int(partner[first]), 1.0, 1.0)

    # Group rules that share no point, so each group can be solved in one go.
    used = [0] * len(points)
    groups: list[list[int]] = []
    keys = list(rules)
    for number, (first, second) in enumerate(keys):
        taken, group = used[first] | used[second], 0
        while taken >> group & 1:
            group += 1
        if group == len(groups):
            groups.append([])
        groups[group].append(number)
        used[first] |= 1 << group
        used[second] |= 1 << group
    ends, power = np.array(keys, dtype=np.int64), np.array([rules[key] for key in keys])
    lengths = np.linalg.norm(points[ends[:, 0]] - points[ends[:, 1]], axis=1)
    solved = [(ends[group, 0], ends[group, 1], lengths[group], power[group, 0], power[group, 1])
              for group in groups]
    return solved, partner, rims


def _spread(points, pairs, starts):
    """Return the shortest way along the fabric from the start points, and where it began."""
    near: list[list[tuple[int, float]]] = [[] for _ in points]
    for first, second in pairs.tolist():
        length = math.dist(points[first], points[second])
        near[first].append((second, length))
        near[second].append((first, length))
    distance, origin = [math.inf] * len(points), [-1] * len(points)
    queue = []
    for start in starts:
        distance[start], origin[start] = 0.0, start
        queue.append((0.0, start))
    heapq.heapify(queue)
    while queue:
        length, index = heapq.heappop(queue)
        if length > distance[index]:
            continue
        for other, step in near[index]:
            if length + step < distance[other]:
                distance[other], origin[other] = length + step, origin[index]
                heapq.heappush(queue, (length + step, other))
    return distance, origin


def _top_rim(points, rims):
    """Find the open edge a waistband sits on; a closed shell uses its highest points."""
    near: dict[int, list[int]] = {}
    for first, second in rims:
        near.setdefault(first, []).append(second)
        near.setdefault(second, []).append(first)
    best, seen = None, set()
    for start in near:
        if start in seen:
            continue
        loop, stack = [], [start]
        seen.add(start)
        while stack:
            index = stack.pop()
            loop.append(index)
            for other in near[index]:
                if other not in seen:
                    seen.add(other)
                    stack.append(other)
        part = points[loop]
        if part[:, 1].max() - part[:, 1].min() < 0.12:
            continue
        height = float(part[:, 2].mean())
        if best is None or height > best[0]:
            best = height, loop
    top = float(points[:, 2].max())
    if best is None or best[0] < top - 0.12:
        return [index for index, point in enumerate(points) if point[2] > top - 0.01]
    return best[1]


def _held_points(np, points, pairs, rims, hold, shoulder, places, directions, distance):
    if hold == "shoulders":
        held = np.flatnonzero(
            (directions[:, 2] > 0.35) & (np.abs(distance) < 0.06) & (places[:, 2] > shoulder[2] - 0.02)
            & (np.abs(places[:, 1]) < abs(shoulder[1]) + 0.02))
        # Straps or shoulders on both sides carry a shirt. A strapless top holds at its upper edge.
        if (points[held, 1] > 0.02).any() and (points[held, 1] < -0.02).any():
            return held
    way, _origin = _spread(points, pairs, _top_rim(points, rims))
    return np.flatnonzero(np.array(way) <= _BAND)


def _solve(points, movable, fabric, held, held_at):
    for first, second, length, stretch, squeeze in fabric:
        delta = points[second] - points[first]
        now = (delta * delta).sum(axis=1) ** 0.5
        change = (now - length) / now.clip(1e-9)
        change *= (change > 0.0) * stretch + (change <= 0.0) * squeeze
        a, b = movable[first], movable[second]
        total = a + b
        change /= total.clip(1.0)
        delta *= change[:, None]
        points[first] += delta * a[:, None]
        points[second] -= delta * b[:, None]
    points[held] = held_at


def fit_garment_to_body(scene: Scene, target_id: str, garment: str, body: str, feet: str = "flat", *,
                        cancel_event=None, progress=None) -> GarmentClothResult:
    """Work out the fitted garment without changing the scene."""
    np = _numpy()
    details = garment_details(garment)
    obj = scene.objects.get(target_id)
    if obj is None or obj.mesh is None or not obj.mesh.vertices or not obj.mesh.faces:
        raise SceneError("Select the garment first")
    if obj.modifiers:
        raise SceneError(f"Collapse or remove the modifiers on {obj.name!r} first; they would change its points")
    _ensure_rest_fitting(scene, obj)
    from .viewport_render import _world_matrices
    matrix = _world_matrices(scene)[target_id]
    try:
        back = np.array(_inverse_affine_matrix(matrix, "Garment transform"))
    except RiggingError as exc:
        raise SceneError(str(exc)) from exc
    transform = np.array(matrix, dtype=np.float64)
    local = np.array(obj.mesh.vertices, dtype=np.float64)
    world = local @ transform[:3, :3].T + transform[:3, 3]
    points, inverse, normals, pairs = _weld(np, world, obj.mesh.faces, cancel_event)
    if len(points) > MAX_GARMENT_POINTS:
        raise SceneError(f"This garment has {len(points):,} points. Cloth can fit up to {MAX_GARMENT_POINTS:,}, "
                         "so use a version with fewer points")
    if not len(pairs):
        raise SceneError("This garment has no usable edges")

    reference = _reference(body, feet)

    def match(here, surface):
        return _match(here, surface, cancel_event=cancel_event, progress=progress)

    _, _, gaps = garment_match(np, points, body, garment, reference, _data(body)["joint_names"], match)
    check_garment_choice(np, points, garment, _body(body).name, reference, gaps, match)
    _check_placement(np, points, body, "clothing", reference, gaps, cancel_event)

    report_progress(progress, 0, 0, "Preparing the fabric")
    faces = [tuple(int(item) for item in inverse[list(face)]) for face in obj.mesh.faces]
    fabric, partner, rims = _fabric(np, points, faces, normals, pairs)
    reach = np.array([0.0, 0.0, points[:, 2].max() - points[:, 2].min()]) if details.hold != "all" else 0.0
    surface = _Body(np, reference, points.min(axis=0) - reach, points.max(axis=0))
    surface.refresh(points)
    places, directions, distance = surface.closest(points)
    inside_before = int((distance[inverse] < 0.0).sum())

    # Long edges need more room to clear a rounded body between their two ends.
    edge = np.linalg.norm(points[pairs[:, 0]] - points[pairs[:, 1]], axis=1)
    longest = np.zeros(len(points))
    np.maximum.at(longest, pairs[:, 0], edge)
    np.maximum.at(longest, pairs[:, 1], edge)
    room = np.clip(longest ** 2 / 0.5, _SNUG_GAP, 0.008)
    layer = np.where(partner >= 0, np.maximum(distance - distance[partner], 0.0), 0.0)
    room = room + np.minimum(layer, 0.012)

    everything = np.arange(len(points))
    rest = _rest_matrices(body)
    shoulder = rest["mShoulderLeft"][:3, 3]
    pull = np.full(len(points), 0.35)
    if garment == "socks":
        # A sock goes around the toes together; it is not sucked in between them.
        toes = np.clip((places[:, 0] - rest["mFootLeft"][0, 3]) / 0.02, 0.0, 1.0) * (places[:, 2] < 0.12)
        pull *= 1.0 - toes
    snug = details.hold == "all"
    held = (everything if snug else
            _held_points(np, points, pairs, rims, details.hold, shoulder, places, directions, distance))
    if not len(held):
        raise SceneError("Nexus could not find where this garment is held up")
    movable = np.ones(len(points))
    steps, current, previous = _STEPS[details.hold], points.copy(), points.copy()
    if snug:
        held, start_at, end_at = everything[:0], points[:0], points[:0]
    else:
        movable[held] = 0.0
        start_at = points[held].copy()
        end_at = places[held] + directions[held] * room[held, None]
        # Nothing may hang lower than its own length of fabric from where it is held.
        way, origin = _spread(points, pairs, held.tolist())
        way, origin = np.array(way), np.array(origin)
        hangs = np.flatnonzero(np.isfinite(way) & (way > 0.0))
        if not np.isfinite(way).all():
            raise SceneError("Part of this garment is separate and not held up by anything. "
                             "Join its pieces or fit them one at a time")
    fall = np.array((0.0, 0.0, -9.81 / 60.0 ** 2))

    for step in range(steps):
        check_cancelled(cancel_event)
        report_progress(progress, step, steps, "Snugging the fabric" if snug else "Letting the fabric hang")
        if step % 8 == 0:
            surface.refresh(current)
        if snug:
            places, directions, distance = surface.closest(current)
            strength = np.where(distance < room, 0.35, pull)[:, None]
            current += strength * (places + directions * room[:, None] - current)
            for _ in range(2):
                _solve(current, movable, [(a, b, length, stretch * 0.25, squeeze * 0.05)
                                                for a, b, length, stretch, squeeze in fabric], held, end_at)
        else:
            held_at = start_at + (end_at - start_at) * min(1.0, (step + 1) / 25)
            speed = (current - previous) * 0.96
            previous = current.copy()
            current = current + speed + fall * movable[:, None]
            current[held] = held_at
            if step % 2 == 0:
                places, directions, distance = surface.closest(current)
            near = distance < 0.05
            for number in range(_ITERATIONS):
                _solve(current, movable, fabric, held, held_at)
                if number % 4 == 3:
                    offset = current[hangs] - current[origin[hangs]]
                    length = np.linalg.norm(offset, axis=1)
                    over = length > way[hangs]
                    current[hangs[over]] -= offset[over] * (1.0 - way[hangs[over]] / length[over])[:, None]
                    depth = room - np.einsum("ij,ij->i", current - places, directions)
                    touch = near & (depth > 0.0) & (movable > 0.0)
                    current[touch] += directions[touch] * depth[touch, None]
                    # Cloth resting on skin does not slide freely.
                    moved = current[touch] - previous[touch]
                    along = moved - directions[touch] * np.einsum(
                        "ij,ij->i", moved, directions[touch])[:, None]
                    current[touch] -= 0.6 * along
            current[:, 2] = np.maximum(current[:, 2], 0.002)

    # Last, clear the middles of the faces too, not only their corners.
    report_progress(progress, 0, 0, "Checking the body stays covered")
    owners = np.concatenate([np.full(len(face), number) for number, face in enumerate(faces)])
    corners = np.concatenate([np.array(face) for face in faces])
    sizes = np.bincount(owners)[:, None]
    for _ in range(20):
        check_cancelled(cancel_event)
        middle = np.zeros((len(faces), 3))
        np.add.at(middle, owners, current[corners])
        middle /= sizes
        surface.refresh(middle)
        _, middle_out, middle_gap = surface.closest(middle)
        lift = np.maximum(0.0008 - middle_gap, 0.0)
        surface.refresh(current)
        places, directions, distance = surface.closest(current)
        short = np.maximum(0.6 * room - distance, 0.0)
        if lift.max() < 1e-4 and short.max() < 1e-4:
            break
        push, share = directions * short[:, None], np.zeros(len(points))
        strongest = np.zeros((len(points), 3))
        np.add.at(strongest, corners, (middle_out * lift[:, None])[owners])
        np.add.at(share, corners, (lift[owners] > 0.0).astype(float))
        current += push + strongest / np.maximum(share, 1.0)[:, None]
    surface.refresh(current)
    distance = surface.closest(current)[2]

    result = current[inverse] @ back[:3, :3].T + back[:3, 3]
    if not np.isfinite(result).all():
        raise SceneError("The cloth became unstable. Nothing was changed")
    moved = np.linalg.norm((current - points)[inverse], axis=1)
    return GarmentClothResult(
        target_id, garment, body, feet, _fit_fingerprint(scene, target_id),
        tuple(tuple(float(value) for value in point) for point in result),
        float(np.median(moved)), float(moved.max()),
        len(points) if snug else len(held), inside_before, int((distance[inverse] < 0.0).sum()),
    )
