# SPDX-License-Identifier: GPL-2.0-or-later
"""Bounded, read-only garment-to-body clearance diagnostics."""

from __future__ import annotations

import math
from dataclasses import dataclass

from .scene import Scene, SceneError
from .skin_transfer import MAX_TRANSFER_VERTICES, _TriangleTree, _check_cancel
from .viewport_render import _transform_point, _world_matrices


@dataclass(frozen=True)
class ClothingClearanceReport:
    body_id: str
    garment_id: str
    threshold: float
    body_closed: bool
    sampled_vertices: int
    inside_candidate_vertices: tuple[int, ...]
    insufficient_clearance_vertices: tuple[int, ...]
    clear_vertices: tuple[int, ...]
    distances: tuple[float, ...]
    signed_clearances: tuple[float | None, ...]
    minimum_distance: float
    mean_distance: float
    maximum_distance: float
    crossing_garment_triangles: tuple[int, ...] = ()
    coplanar_contact_garment_triangles: tuple[int, ...] = ()
    intersecting_garment_vertices: tuple[int, ...] = ()
    crossing_garment_faces: tuple[int, ...] = ()
    coplanar_contact_garment_faces: tuple[int, ...] = ()
    body_qualification: "BodySurfaceQualification | None" = None

    def summary(self) -> dict:
        return {
            "body_id": self.body_id, "garment_id": self.garment_id,
            "threshold": self.threshold, "body_closed_edge_manifold": self.body_closed,
            "body_solid_qualification": (self.body_qualification.status
                                           if self.body_qualification else "not_checked"),
            "body_qualification_reasons": (list(self.body_qualification.reasons)
                                            if self.body_qualification else []),
            "sampled_vertices": self.sampled_vertices,
            "inside_by_parity_candidates": len(self.inside_candidate_vertices),
            "insufficient_clearance_vertices": len(self.insufficient_clearance_vertices),
            "clear_vertices": len(self.clear_vertices),
            "minimum_surface_distance": self.minimum_distance,
            "mean_surface_distance": self.mean_distance,
            "maximum_surface_distance": self.maximum_distance,
            "ray_parity_used": bool(self.body_qualification
                                     and self.body_qualification.status == "suitable"),
            "self_intersections_checked": bool(self.body_qualification
                                                and self.body_qualification.status != "incomplete"),
            "triangle_triangle_intersections_tested": True,
            "confirmed_surface_crossing_triangles": len(self.crossing_garment_triangles),
            "coplanar_contact_or_overlap_triangles": len(self.coplanar_contact_garment_triangles),
            "intersecting_garment_vertices": len(self.intersecting_garment_vertices),
            "confirmed_surface_crossing_faces": len(self.crossing_garment_faces),
        }


@dataclass(frozen=True)
class ClothingFitSample:
    frame: float
    minimum_clearance: float
    mean_clearance: float
    below_threshold_vertices: int
    provisional_inside_vertices: int
    crossing_faces: int
    coplanar_contact_faces: int


@dataclass(frozen=True)
class ClothingFitBatchReport:
    body_id: str
    garment_id: str
    clip_id: str
    threshold: float
    samples: tuple[ClothingFitSample, ...]
    worst_report: ClothingClearanceReport

    def summary(self):
        worst = min(self.samples, key=lambda sample: sample.minimum_clearance)
        return {
            "body_id": self.body_id, "garment_id": self.garment_id, "clip_id": self.clip_id,
            "threshold": self.threshold, "sample_count": len(self.samples),
            "worst_frame": worst.frame, "minimum_clearance": worst.minimum_clearance,
            "total_below_threshold_samples": sum(item.below_threshold_vertices for item in self.samples),
            "total_provisional_inside_samples": sum(item.provisional_inside_vertices for item in self.samples),
            "total_crossing_face_samples": sum(item.crossing_faces for item in self.samples),
            "discrete_samples_only": True,
        }


def analyze_clothing_fit_animation(scene: Scene, body_id: str, garment_id: str, clip_id: str,
                                   frames, *, threshold: float = 0.005,
                                   cancel_event=None, progress=None) -> ClothingFitBatchReport:
    """Sample a bounded list of animation frames on a detached scene copy.

    The input project is never mutated. Shape parameters already stored on the
    selected skeleton are applied by the native animation deformation path.
    """
    clip = scene.animation_clips.get(clip_id)
    if clip is None:
        raise SceneError("Choose an existing animation clip for fit sampling")
    if not isinstance(frames, (list, tuple)) or not 1 <= len(frames) <= 256:
        raise SceneError("Animation fit sampling requires 1 to 256 explicit frame samples")
    if any(isinstance(frame, bool) or not isinstance(frame, (int, float)) or not math.isfinite(frame)
           or not clip.frame_start <= frame <= clip.frame_end for frame in frames):
        raise SceneError("Sample frames must be finite values inside the selected clip's frame range")
    if len(set(float(frame) for frame in frames)) != len(frames):
        raise SceneError("Animation fit sample frames must be unique")
    sample_scene = Scene.from_dict(scene.to_dict())
    samples = []
    worst = None
    for index, frame in enumerate(frames):
        _check_cancel(cancel_event)
        sample_scene.evaluate_animation_frame(clip_id, float(frame))

        def frame_progress(done, total, phase, sample_index=index):
            if progress is None:
                return
            fraction = done / total if total else 0.0
            progress(sample_index + fraction, len(frames),
                     f"Frame {sample_index + 1}/{len(frames)}: {phase}")

        report = analyze_clothing_clearance(
            sample_scene, body_id, garment_id, threshold=threshold,
            cancel_event=cancel_event, progress=frame_progress,
        )
        samples.append(ClothingFitSample(
            float(frame), report.minimum_distance, report.mean_distance,
            len(report.insufficient_clearance_vertices), len(report.inside_candidate_vertices),
            len(report.crossing_garment_faces), len(report.coplanar_contact_garment_faces),
        ))
        if worst is None or report.minimum_distance < worst.minimum_distance:
            worst = report
        if progress is not None:
            progress(index + 1, len(frames), "Sampling animation frames")
    _check_cancel(cancel_event)
    return ClothingFitBatchReport(body_id, garment_id, clip_id, float(threshold),
                                  tuple(samples), worst)


def _sub(a, b):
    return tuple(a[axis] - b[axis] for axis in range(3))


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def _dot(a, b):
    return sum(a[axis] * b[axis] for axis in range(3))


def _triangles_relation(first, second, tolerance):
    """Conservative triangle SAT classification: crossing, coplanar, contact, none."""
    edges_a = [_sub(first[(i + 1) % 3], first[i]) for i in range(3)]
    edges_b = [_sub(second[(i + 1) % 3], second[i]) for i in range(3)]
    normal_a, normal_b = _cross(edges_a[0], _sub(first[2], first[0])), \
        _cross(edges_b[0], _sub(second[2], second[0]))
    length_a = math.sqrt(_dot(normal_a, normal_a))
    length_b = math.sqrt(_dot(normal_b, normal_b))
    if length_a <= tolerance * tolerance or length_b <= tolerance * tolerance:
        return "none"
    axes = [normal_a, normal_b]
    axes.extend(_cross(edge_a, edge_b) for edge_a in edges_a for edge_b in edges_b)
    axes.extend(_cross(normal_a, edge) for edge in edges_a)
    axes.extend(_cross(normal_b, edge) for edge in edges_b)
    scale = max(1.0, *(abs(value) for point in (*first, *second) for value in point))
    epsilon = max(tolerance, scale * 1e-10)
    for axis in axes:
        magnitude = math.sqrt(_dot(axis, axis))
        if magnitude <= 1e-18:
            continue
        a_projection = [_dot(point, axis) for point in first]
        b_projection = [_dot(point, axis) for point in second]
        margin = epsilon * magnitude
        if max(a_projection) < min(b_projection) - margin or \
                max(b_projection) < min(a_projection) - margin:
            return "none"
    plane_distance = max(abs(_dot(normal_a, _sub(point, first[0]))) / length_a
                         for point in second)
    parallel = _dot(normal_a, normal_b) ** 2 >= (1.0 - 1e-8) * length_a ** 2 * length_b ** 2
    if parallel and plane_distance <= epsilon:
        return "coplanar"
    sides_a = [_dot(normal_a, _sub(point, first[0])) / length_a for point in second]
    sides_b = [_dot(normal_b, _sub(point, second[0])) / length_b for point in first]
    straddles_a = min(sides_a) < -epsilon and max(sides_a) > epsilon
    straddles_b = min(sides_b) < -epsilon and max(sides_b) > epsilon
    return "crossing" if straddles_a and straddles_b else "contact"


def _triangle_bounds(points):
    return (tuple(min(point[axis] for point in points) for axis in range(3)),
            tuple(max(point[axis] for point in points) for axis in range(3)))


def _watertight(mesh) -> bool:
    edge_use: dict[tuple[int, int], int] = {}
    for face in mesh.faces:
        for first, second in zip(face, face[1:] + face[:1]):
            edge = (min(first, second), max(first, second))
            edge_use[edge] = edge_use.get(edge, 0) + 1
    return bool(edge_use) and all(count == 2 for count in edge_use.values())


@dataclass(frozen=True)
class BodySurfaceQualification:
    status: str
    reasons: tuple[str, ...]
    boundary_edges: int
    nonmanifold_edges: int
    inconsistent_edges: int
    degenerate_triangles: int
    duplicate_faces: int
    self_intersection_pairs: int
    coplanar_overlap_pairs: int
    disconnected_shells: int
    triangles_checked: int
    candidate_pairs_checked: int


def qualify_body_surface(points, faces, *, cancel_event=None, progress=None,
                         triangle_limit=250_000, candidate_limit=5_000_000):
    """Conservatively qualify a triangle mesh before trusting parity results."""
    triangle_count = sum(max(0, len(face) - 2) for face in faces)
    if triangle_count > triangle_limit:
        return BodySurfaceQualification(
            "incomplete", (f"self-intersection qualification is bounded to {triangle_limit:,} triangles",),
            0, 0, 0, 0, 0, 0, 0, 0, triangle_count, 0,
        )
    edge_uses: dict[tuple[int, int], list[tuple[int, int]]] = {}
    face_neighbors = [set() for _ in faces]
    duplicate_keys = set()
    duplicate_faces = 0
    for face_index, face in enumerate(faces):
        _check_cancel(cancel_event)
        key = tuple(sorted(face))
        if key in duplicate_keys:
            duplicate_faces += 1
        duplicate_keys.add(key)
        for first, second in zip(face, face[1:] + face[:1]):
            edge = (min(first, second), max(first, second))
            direction = 1 if first < second else -1
            edge_uses.setdefault(edge, []).append((face_index, direction))
    boundary_edges = sum(len(uses) == 1 for uses in edge_uses.values())
    nonmanifold_edges = sum(len(uses) > 2 for uses in edge_uses.values())
    inconsistent_edges = 0
    for uses in edge_uses.values():
        if len(uses) == 2:
            inconsistent_edges += uses[0][1] == uses[1][1]
            face_neighbors[uses[0][0]].add(uses[1][0])
            face_neighbors[uses[1][0]].add(uses[0][0])
    components = 0
    visited = set()
    for face_index in range(len(faces)):
        if face_index in visited:
            continue
        components += 1
        stack = [face_index]
        visited.add(face_index)
        while stack:
            current = stack.pop()
            for neighbor in face_neighbors[current]:
                if neighbor not in visited:
                    visited.add(neighbor)
                    stack.append(neighbor)

    tree = _TriangleTree(points, faces, cancel_event=cancel_event)
    degenerate = 0
    for indices in tree.triangles:
        a, b, c = (points[index] for index in indices)
        normal = _cross(_sub(b, a), _sub(c, a))
        degenerate += _dot(normal, normal) <= 1e-24
    self_intersections = 0
    coplanar_overlaps = 0
    candidate_pairs = 0
    for triangle_id, indices in enumerate(tree.triangles):
        if triangle_id % 64 == 0:
            _check_cancel(cancel_event)
            if progress is not None:
                progress(triangle_id, max(1, len(tree.triangles)), "Qualifying body self-intersections")
        triangle = tuple(points[index] for index in indices)
        low, high = _triangle_bounds(triangle)
        for other_id in tree.overlapping_triangles(low, high, 1e-9, cancel_event):
            if other_id <= triangle_id:
                continue
            other_indices = tree.triangles[other_id]
            if set(indices).intersection(other_indices):
                continue  # normal face adjacency / shared edge contact
            candidate_pairs += 1
            if candidate_pairs > candidate_limit:
                return BodySurfaceQualification(
                    "incomplete", (f"self-intersection pass exceeded {candidate_limit:,} candidate pairs",),
                    boundary_edges, nonmanifold_edges, inconsistent_edges, degenerate,
                    duplicate_faces, self_intersections, coplanar_overlaps, components,
                    len(tree.triangles), candidate_pairs,
                )
            relation = _triangles_relation(triangle, tuple(points[index] for index in other_indices), 1e-9)
            if relation in {"crossing", "contact"}:
                self_intersections += 1
            elif relation == "coplanar":
                coplanar_overlaps += 1
    reasons = []
    if boundary_edges:
        reasons.append(f"{boundary_edges} open boundary edges")
    if nonmanifold_edges:
        reasons.append(f"{nonmanifold_edges} nonmanifold edges")
    if inconsistent_edges:
        reasons.append(f"{inconsistent_edges} inconsistently oriented shared edges")
    if degenerate:
        reasons.append(f"{degenerate} degenerate triangles")
    if duplicate_faces:
        reasons.append(f"{duplicate_faces} duplicate faces")
    if self_intersections:
        reasons.append(f"{self_intersections} nonadjacent triangle crossings or contacts")
    if coplanar_overlaps:
        reasons.append(f"{coplanar_overlaps} nonadjacent coplanar overlaps")
    if components != 1:
        reasons.append(f"{components} disconnected shells; nested-shell behavior is ambiguous")
    status = "suitable" if not reasons else "unsuitable"
    if progress is not None:
        progress(len(tree.triangles), max(1, len(tree.triangles)), "Body qualification complete")
    return BodySurfaceQualification(
        status, tuple(reasons), boundary_edges, nonmanifold_edges, inconsistent_edges,
        degenerate, duplicate_faces, self_intersections, coplanar_overlaps, components,
        len(tree.triangles), candidate_pairs,
    )


def _ray_hits(tree: _TriangleTree, origin, direction, cancel_event=None) -> int:
    """Count unique positive ray/triangle hits through the tree's AABB hierarchy."""
    hits: list[float] = []
    visited = 0

    def box_hit(low, high):
        near, far = 0.0, float("inf")
        for axis in range(3):
            if abs(direction[axis]) < 1e-14:
                if origin[axis] < low[axis] or origin[axis] > high[axis]:
                    return False
                continue
            first = (low[axis] - origin[axis]) / direction[axis]
            second = (high[axis] - origin[axis]) / direction[axis]
            near = max(near, min(first, second))
            far = min(far, max(first, second))
            if far < near:
                return False
        return far > 1e-10

    def visit(node):
        nonlocal visited
        visited += 1
        if visited % 64 == 0:
            _check_cancel(cancel_event)
        if node is None or not box_hit(node[0], node[1]):
            return
        ids, left, right = node[2:]
        if ids is None:
            visit(left)
            visit(right)
            return
        for triangle_id in ids:
            if triangle_id % 128 == 0:
                _check_cancel(cancel_event)
            indices = tree.triangles[triangle_id]
            a, b, c = (tree.points[index] for index in indices)
            edge1 = tuple(b[i] - a[i] for i in range(3))
            edge2 = tuple(c[i] - a[i] for i in range(3))
            h = (direction[1] * edge2[2] - direction[2] * edge2[1],
                 direction[2] * edge2[0] - direction[0] * edge2[2],
                 direction[0] * edge2[1] - direction[1] * edge2[0])
            determinant = sum(edge1[i] * h[i] for i in range(3))
            if abs(determinant) < 1e-12:
                continue
            inv = 1.0 / determinant
            s = tuple(origin[i] - a[i] for i in range(3))
            u = inv * sum(s[i] * h[i] for i in range(3))
            if u < -1e-10 or u > 1.0 + 1e-10:
                continue
            q = (s[1] * edge1[2] - s[2] * edge1[1],
                 s[2] * edge1[0] - s[0] * edge1[2],
                 s[0] * edge1[1] - s[1] * edge1[0])
            v = inv * sum(direction[i] * q[i] for i in range(3))
            if v < -1e-10 or u + v > 1.0 + 1e-10:
                continue
            distance = inv * sum(edge2[i] * q[i] for i in range(3))
            if distance > 1e-10:
                hits.append(distance)

    visit(tree.root)
    hits.sort()
    unique = []
    for distance in hits:
        if not unique or abs(distance - unique[-1]) > max(1e-8, abs(distance) * 1e-8):
            unique.append(distance)
    return len(unique)


def analyze_clothing_clearance(scene: Scene, body_id: str, garment_id: str, *,
                               threshold: float = 0.005, cancel_event=None,
                               progress=None) -> ClothingClearanceReport:
    """Measure garment-vertex distances to body triangles at the current evaluated pose.

    Ray-parity inside candidates are reported only when every body edge has two
    incident faces. This is a topology check, not a self-intersection proof;
    candidates are provisional. The algorithm samples garment vertices, not
    triangle/triangle intersections or continuous animation between states.
    """
    if body_id == garment_id:
        raise SceneError("Choose different body and garment meshes")
    body, garment = scene.objects.get(body_id), scene.objects.get(garment_id)
    if (body is None or garment is None or body.mesh is None or garment.mesh is None
            or not body.mesh.faces or not garment.mesh.vertices):
        raise SceneError("Fit diagnostics require a triangulatable body and a garment mesh")
    if (isinstance(threshold, bool) or not isinstance(threshold, (int, float))
            or not math.isfinite(threshold) or not 0 <= threshold <= 1000):
        raise SceneError("Clearance threshold must be finite and from 0 to 1000 meters")
    if len(garment.mesh.vertices) > MAX_TRANSFER_VERTICES:
        raise SceneError(f"Fit diagnostics are limited to {MAX_TRANSFER_VERTICES:,} garment vertices")
    matrices = _world_matrices(scene)
    body_points = [_transform_point(matrices[body_id], point) for point in body.mesh.vertices]
    garment_points = [_transform_point(matrices[garment_id], point) for point in garment.mesh.vertices]
    if any(not math.isfinite(value) for point in (*body_points, *garment_points) for value in point):
        raise SceneError("Fit diagnostics found a nonfinite object transform")
    tree = _TriangleTree(body_points, body.mesh.faces, cancel_event=cancel_event)
    if tree.root is None:
        raise SceneError("Body mesh has no usable triangles")
    body_closed = _watertight(body.mesh)
    qualification = qualify_body_surface(
        body_points, body.mesh.faces, cancel_event=cancel_event,
        progress=(lambda done, total, phase: progress(done, total, phase)
                  if progress is not None else None),
    )
    direction_length = math.sqrt(1.0 + 0.61803398875 ** 2 + 0.41421356237 ** 2)
    direction = (1.0 / direction_length, 0.61803398875 / direction_length,
                 0.41421356237 / direction_length)
    distances, signed = [], []
    penetrating, insufficient, clear = [], [], []
    total = len(garment_points)
    for index, point in enumerate(garment_points):
        if index % 64 == 0:
            _check_cancel(cancel_event)
            if progress is not None:
                progress(index, total, "Measuring garment vertex clearance")
        _triangle, distance, _barycentric = tree.nearest(point)
        if not math.isfinite(distance):
            raise SceneError(f"Could not measure garment vertex {index}")
        distances.append(distance)
        inside = qualification.status == "suitable" and (_ray_hits(tree, point, direction, cancel_event) % 2 == 1)
        signed.append(-distance if inside else distance if qualification.status == "suitable" else None)
        if inside:
            penetrating.append(index)
        elif distance < threshold:
            insufficient.append(index)
        else:
            clear.append(index)
    body_triangles = _TriangleTree(body_points, body.mesh.faces, cancel_event=cancel_event)
    garment_triangles = _TriangleTree(garment_points, garment.mesh.faces, cancel_event=cancel_event)
    crossing_triangles: set[int] = set()
    coplanar_triangles: set[int] = set()
    contact_triangles: set[int] = set()
    crossing_vertices: set[int] = set()
    crossing_faces: set[int] = set()
    coplanar_faces: set[int] = set()
    candidate_pairs = 0
    pair_limit = 5_000_000
    epsilon = max(1e-9, min(float(threshold) * 1e-4, 1e-6))
    triangle_to_face = []
    for face_index, face in enumerate(garment.mesh.faces):
        triangle_to_face.extend([face_index] * max(0, len(face) - 2))
    for garment_triangle_id, indices in enumerate(garment_triangles.triangles):
        if garment_triangle_id % 64 == 0:
            _check_cancel(cancel_event)
            if progress is not None:
                progress(garment_triangle_id, max(1, len(garment_triangles.triangles)),
                         "Checking triangle surface crossings")
        tri = tuple(garment_points[index] for index in indices)
        low, high = _triangle_bounds(tri)
        for body_triangle_id in body_triangles.overlapping_triangles(low, high, epsilon, cancel_event):
            candidate_pairs += 1
            if candidate_pairs > pair_limit:
                raise SceneError(
                    f"Triangle diagnostics exceeded the bounded {pair_limit:,} candidate-pair limit; "
                    "reduce mesh density or inspect the garments separately"
                )
            if candidate_pairs % 2048 == 0:
                _check_cancel(cancel_event)
            body_indices = body_triangles.triangles[body_triangle_id]
            body_tri = tuple(body_points[index] for index in body_indices)
            relation = _triangles_relation(tri, body_tri, epsilon)
            if relation == "crossing":
                crossing_triangles.add(garment_triangle_id)
                crossing_faces.add(triangle_to_face[garment_triangle_id])
                crossing_vertices.update(indices)
            elif relation == "coplanar":
                coplanar_triangles.add(garment_triangle_id)
                coplanar_faces.add(triangle_to_face[garment_triangle_id])
                crossing_vertices.update(indices)
            elif relation == "contact":
                contact_triangles.add(garment_triangle_id)
    # Keep contact separate from a confirmed crossing/coplanar overlap. Existing
    # unsigned distances remain useful for open and self-intersecting bodies.
    _check_cancel(cancel_event)
    if progress is not None:
        progress(total, total, "Clearance report complete")
    return ClothingClearanceReport(
        body_id, garment_id, float(threshold), body_closed, total,
        tuple(penetrating), tuple(insufficient), tuple(clear), tuple(distances), tuple(signed),
        min(distances), sum(distances) / total, max(distances),
        tuple(sorted(crossing_triangles)), tuple(sorted(coplanar_triangles)),
        tuple(sorted(crossing_vertices)), tuple(sorted(crossing_faces)), tuple(sorted(coplanar_faces)),
        qualification,
    )
