# SPDX-License-Identifier: GPL-2.0-or-later
"""Topology-safe standalone mesh construction operations."""

from __future__ import annotations

from collections import defaultdict
import math

from .scene import MeshData, SceneError, _number


def _cross2(a: tuple[float, float], b: tuple[float, float]) -> float:
    return a[0] * b[1] - a[1] * b[0]


def _dot3(left, right) -> float:
    return sum(left[index] * right[index] for index in range(3))


def _normal(points):
    nx = ny = nz = 0.0
    for current, following in zip(points, points[1:] + points[:1]):
        nx += (current[1] - following[1]) * (current[2] + following[2])
        ny += (current[2] - following[2]) * (current[0] + following[0])
        nz += (current[0] - following[0]) * (current[1] + following[1])
    length = math.sqrt(nx * nx + ny * ny + nz * nz)
    if not math.isfinite(length) or length <= 1e-12:
        raise SceneError("Cannot bevel a degenerate face")
    return (nx, ny, nz), (nx / length, ny / length, nz / length)


def _bevel_closed_manifold(mesh: MeshData, width: float, segments: int = 1) -> MeshData:
    """Create segmented quadratic edge profiles and vertex caps on a closed manifold mesh."""
    width = _number(width, "Bevel width")
    if width <= 0.0:
        raise SceneError("Bevel width must be greater than zero")
    if type(segments) is not int or not 1 <= segments <= 16:
        raise SceneError("Bevel segments must be an integer from 1 to 16")
    if not mesh.faces:
        raise SceneError("Cannot bevel a mesh without polygons")

    face_normals = []
    face_corner_ids: dict[tuple[int, int], int] = {}
    edge_profile_ids: dict[tuple[int, int], list[int]] = {}
    edge_occurrences: dict[tuple[int, int], list[tuple[int, int, int]]] = defaultdict(list)
    incident_edges: dict[int, set[tuple[int, int]]] = defaultdict(set)
    incident_faces: dict[int, list[int]] = defaultdict(list)
    vertices = []
    minimum_edge_length = math.inf

    for face_index, face in enumerate(mesh.faces):
        points = [mesh.vertices[index] for index in face]
        area_normal, normal = _normal(points)
        origin = points[0]
        reference = (1.0, 0.0, 0.0) if abs(normal[0]) < 0.9 else (0.0, 1.0, 0.0)
        axis_u = (reference[1] * normal[2] - reference[2] * normal[1],
                  reference[2] * normal[0] - reference[0] * normal[2],
                  reference[0] * normal[1] - reference[1] * normal[0])
        u_length = math.sqrt(_dot3(axis_u, axis_u))
        axis_u = tuple(value / u_length for value in axis_u)
        axis_v = (normal[1] * axis_u[2] - normal[2] * axis_u[1],
                  normal[2] * axis_u[0] - normal[0] * axis_u[2],
                  normal[0] * axis_u[1] - normal[1] * axis_u[0])
        projected = [(_dot3(tuple(point[i] - origin[i] for i in range(3)), axis_u),
                      _dot3(tuple(point[i] - origin[i] for i in range(3)), axis_v)) for point in points]
        signed_area = sum(_cross2(projected[index], projected[(index + 1) % len(projected)])
                          for index in range(len(projected)))
        if abs(signed_area) <= 1e-12:
            raise SceneError(f"Cannot bevel degenerate face {face_index}")
        winding = 1.0 if signed_area > 0.0 else -1.0
        edge_lines = []
        for start, end in zip(projected, projected[1:] + projected[:1]):
            dx, dy = end[0] - start[0], end[1] - start[1]
            edge_length = math.hypot(dx, dy)
            if edge_length <= 1e-12:
                raise SceneError("Cannot bevel a zero-length edge")
            edge_lines.append(((start[0] - winding * dy / edge_length * width,
                                start[1] + winding * dx / edge_length * width), (dx, dy)))
        cross_signs = [winding * _cross2(
            (projected[(index + 1) % len(projected)][0] - projected[index][0],
             projected[(index + 1) % len(projected)][1] - projected[index][1]),
            (projected[(index + 2) % len(projected)][0] - projected[(index + 1) % len(projected)][0],
             projected[(index + 2) % len(projected)][1] - projected[(index + 1) % len(projected)][1]),
        ) for index in range(len(projected))]
        if any(value <= 1e-12 for value in cross_signs):
            raise SceneError("This bevel operation requires convex polygons")

        inset_points = []
        for index in range(len(projected)):
            previous = edge_lines[index - 1]
            current = edge_lines[index]
            denominator = _cross2(previous[1], current[1])
            if abs(denominator) <= 1e-12:
                raise SceneError("Bevel width collapses a face corner")
            delta = (current[0][0] - previous[0][0], current[0][1] - previous[0][1])
            amount = _cross2(delta, current[1]) / denominator
            inset = (previous[0][0] + previous[1][0] * amount,
                     previous[0][1] + previous[1][1] * amount)
            if any(winding * _cross2(
                edge_lines[edge_index][1],
                (inset[0] - edge_lines[edge_index][0][0], inset[1] - edge_lines[edge_index][0][1]),
            ) < -1e-9 for edge_index in range(len(edge_lines))):
                raise SceneError("Bevel width collapses or self-intersects a face")
            inset_points.append(tuple(origin[axis] + axis_u[axis] * inset[0] + axis_v[axis] * inset[1]
                                     for axis in range(3)))

        face_normals.append(area_normal)
        for corner, (vertex_index, point) in enumerate(zip(face, inset_points)):
            face_corner_ids[(face_index, vertex_index)] = len(vertices)
            vertices.append(point)
            start, end = vertex_index, face[(corner + 1) % len(face)]
            key = (min(start, end), max(start, end))
            edge_length = math.dist(mesh.vertices[start], mesh.vertices[end])
            minimum_edge_length = min(minimum_edge_length, edge_length)
            edge_occurrences[key].append((face_index, start, end))
            incident_edges[start].add(key)
            incident_edges[end].add(key)
            incident_faces[start].append(face_index)

    if width >= minimum_edge_length * 0.5:
        raise SceneError("Bevel width must be less than half the shortest mesh edge")
    if any(len(occurrences) != 2 for occurrences in edge_occurrences.values()):
        raise SceneError("This bevel operation requires a closed two-manifold mesh")
    if any(occurrences[0][1:] != occurrences[1][1:][::-1]
           for occurrences in edge_occurrences.values()):
        raise SceneError("Cannot bevel a mesh with inconsistent polygon winding")
    if any(len(edges) < 3 for edges in incident_edges.values()):
        raise SceneError("Bevel needs at least three edges around every mesh vertex")
    output_vertices = len(vertices) + 2 * len(edge_occurrences) * (segments - 1)
    output_faces = len(mesh.faces) + len(edge_occurrences) * segments + len(incident_edges)
    if output_vertices > 2_000_000 or output_faces > 2_000_000:
        raise SceneError("Bevel would exceed the two-million-vertex or face safety limit")

    signed_volume = 0.0
    volume_origin = mesh.vertices[0]
    for face in mesh.faces:
        origin = tuple(mesh.vertices[face[0]][axis] - volume_origin[axis] for axis in range(3))
        for index in range(1, len(face) - 1):
            left = tuple(mesh.vertices[face[index]][axis] - volume_origin[axis] for axis in range(3))
            right = tuple(mesh.vertices[face[index + 1]][axis] - volume_origin[axis] for axis in range(3))
            cross = (left[1] * right[2] - left[2] * right[1],
                     left[2] * right[0] - left[0] * right[2],
                     left[0] * right[1] - left[1] * right[0])
            signed_volume += _dot3(origin, cross) / 6.0
    if not math.isfinite(signed_volume) or abs(signed_volume) <= 1e-12:
        raise SceneError("Cannot determine the inside of this mesh for beveling")
    extent = max(max(point[axis] for point in mesh.vertices)
                 - min(point[axis] for point in mesh.vertices) for axis in range(3))
    convexity_tolerance = max(extent * 1e-8, 1e-10)
    for edge, occurrences in edge_occurrences.items():
        face_a, start, end = occurrences[0]
        face_b = occurrences[1][0]
        probe = next((index for index in mesh.faces[face_b] if index not in edge), None)
        if probe is None:
            raise SceneError("Cannot verify the bevel angle across a mesh edge")
        normal = face_normals[face_a]
        normal_length = math.sqrt(_dot3(normal, normal))
        side = _dot3(tuple(mesh.vertices[probe][axis] - mesh.vertices[start][axis]
                           for axis in range(3)), tuple(value / normal_length for value in normal))
        if abs(side) <= convexity_tolerance:
            raise SceneError("Bevel does not support coplanar faces sharing an edge")
        if (signed_volume > 0.0 and side > convexity_tolerance) or (
                signed_volume < 0.0 and side < -convexity_tolerance):
            raise SceneError("This bevel operation requires convex mesh edges")

    faces = [tuple(face_corner_ids[(face_index, vertex)] for vertex in face)
             for face_index, face in enumerate(mesh.faces)]
    uv_maps = {name: [list(coords) for coords in face_uvs]
               for name, face_uvs in mesh.uv_maps.items()}
    for edge, occurrences in edge_occurrences.items():
        face_a, start, end = occurrences[0]
        face_b = occurrences[1][0]
        row_ids = []
        for side_a, side_b in ((start, start), (end, end)):
            row = [face_corner_ids[(face_a, side_a)]]
            for step in range(1, segments):
                t = step / segments
                point_a = vertices[face_corner_ids[(face_a, side_a)]]
                point_b = vertices[face_corner_ids[(face_b, side_b)]]
                control = mesh.vertices[side_a]
                row.append(len(vertices))
                vertices.append(tuple(
                    (1.0 - t) ** 2 * point_a[axis]
                    + 2.0 * (1.0 - t) * t * control[axis]
                    + t ** 2 * point_b[axis]
                    for axis in range(3)
                ))
            row.append(face_corner_ids[(face_b, side_b)])
            row_ids.append(row)
            edge_profile_ids[(edge, side_a)] = row

        edge_length = max(math.dist(mesh.vertices[start], mesh.vertices[end]) - 2.0 * width, 1e-6)
        for step in range(segments):
            faces.append((row_ids[1][step], row_ids[0][step],
                          row_ids[0][step + 1], row_ids[1][step + 1]))
            for uv_faces in uv_maps.values():
                low = step / segments
                high = (step + 1) / segments
                uv_faces.append([(edge_length, low * width), (0.0, low * width),
                                 (0.0, high * width), (edge_length, high * width)])

    for vertex_index, edges_at_vertex in incident_edges.items():
        edge_faces = {edge: [entry[0] for entry in edge_occurrences[edge]] for edge in edges_at_vertex}
        neighbors: dict[int, list[int]] = defaultdict(list)
        for adjacent in edge_faces.values():
            left, right = adjacent
            neighbors[left].append(right)
            neighbors[right].append(left)
        start_face = min(neighbors)
        ordered_faces = []
        previous = None
        current = start_face
        while current not in ordered_faces:
            ordered_faces.append(current)
            choices = [item for item in neighbors[current] if item != previous]
            if not choices:
                raise SceneError("Cannot order adjacent faces around a bevel vertex")
            following = min(choices)
            previous, current = current, following
            if current == start_face:
                break
        if current != start_face or len(ordered_faces) != len(neighbors):
            raise SceneError("Bevel requires a single manifold face fan at each vertex")
        cap = []
        for index, face_index in enumerate(ordered_faces):
            next_face = ordered_faces[(index + 1) % len(ordered_faces)]
            cap.append(face_corner_ids[(face_index, vertex_index)])
            shared = next((edge for edge in edges_at_vertex
                           if {entry[0] for entry in edge_occurrences[edge]} == {face_index, next_face}), None)
            if shared is None:
                raise SceneError("Cannot find the bevel profile between adjacent faces")
            profile = edge_profile_ids[(shared, vertex_index)]
            if edge_occurrences[shared][0][0] != face_index:
                profile = list(reversed(profile))
            cap.extend(profile[1:-1])
        cap_points = [vertices[index] for index in cap]
        cap_normal, cap_unit = _normal(cap_points)
        expected = tuple(sum(face_normals[index][axis] for index in set(incident_faces[vertex_index]))
                         for axis in range(3))
        if _dot3(cap_normal, expected) < 0.0:
            cap.reverse()
            cap_points.reverse()
            cap_normal = tuple(-value for value in cap_normal)
            cap_unit = tuple(-value for value in cap_unit)
        faces.append(tuple(cap))
        reference = (1.0, 0.0, 0.0) if abs(cap_unit[0]) < 0.9 else (0.0, 1.0, 0.0)
        axis_u = (reference[1] * cap_unit[2] - reference[2] * cap_unit[1],
                  reference[2] * cap_unit[0] - reference[0] * cap_unit[2],
                  reference[0] * cap_unit[1] - reference[1] * cap_unit[0])
        length = math.sqrt(_dot3(axis_u, axis_u))
        axis_u = tuple(value / length for value in axis_u)
        axis_v = (cap_unit[1] * axis_u[2] - cap_unit[2] * axis_u[1],
                  cap_unit[2] * axis_u[0] - cap_unit[0] * axis_u[2],
                  cap_unit[0] * axis_u[1] - cap_unit[1] * axis_u[0])
        projected = [(_dot3(point, axis_u), _dot3(point, axis_v)) for point in cap_points]
        lows = tuple(min(point[axis] for point in projected) for axis in range(2))
        spans = tuple(max(point[axis] for point in projected) - lows[axis] for axis in range(2))
        cap_uvs = [tuple((point[axis] - lows[axis]) / spans[axis] if spans[axis] > 1e-12 else 0.5
                         for axis in range(2)) for point in projected]
        for uv_faces in uv_maps.values():
            uv_faces.append(list(cap_uvs))

    for face in faces:
        points = [vertices[index] for index in face]
        normal, _ = _normal(points)
        if math.sqrt(_dot3(normal, normal)) <= 1e-12:
            raise SceneError("Bevel would create a zero-area polygon")
    candidate = MeshData(vertices, faces, uv_maps, mesh.active_uv_map)
    candidate.validate()
    mesh._inherit_face_materials(candidate)
    return candidate


def bevel_all_edges(mesh: MeshData, width: float, segments: int = 1) -> None:
    candidate = _bevel_closed_manifold(mesh, width, segments)
    mesh.vertices = candidate.vertices
    mesh.faces = candidate.faces
    mesh.uv_maps = candidate.uv_maps
    mesh.active_uv_map = candidate.active_uv_map
    mesh.face_material_ids = candidate.face_material_ids
