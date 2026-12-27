# SPDX-License-Identifier: GPL-2.0-or-later
"""Renderer-independent projection of Nexus scene geometry into view frames.

The desktop shell can paint these primitive frame records using its selected UI
toolkit. This module deliberately has no Blender, Qt, OpenGL, or Tk dependency.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Iterable

from .layers import frozen_object_ids, layers_with
from .rigging import weight_color
from .scene import Scene, SceneObject, Vec3
from .line_models import is_flat
from .symmetry import other_half
from .splines import curves, drawn_vertices
from .viewport import ViewportState


class ViewportRenderError(ValueError):
    """Invalid dimensions or non-finite render geometry."""


@dataclass(frozen=True)
class ProjectedLine:
    start: tuple[float, float]
    end: tuple[float, float]
    color: tuple[int, int, int]
    width: float = 1.0
    kind: str = "grid"
    object_id: str | None = None
    edge_indices: tuple[int, int] | None = None


@dataclass(frozen=True)
class ProjectedFace:
    points: tuple[tuple[float, float], ...]
    depth: float
    color: tuple[int, int, int]
    object_id: str
    face_index: int
    selected: bool = False


@dataclass(frozen=True)
class ProjectedPoint:
    point: tuple[float, float]
    depth: float
    object_id: str
    vertex_index: int
    selected: bool = False


@dataclass(frozen=True)
class ViewportFrame:
    width: int
    height: int
    view_name: str
    background: tuple[int, int, int]
    grid: tuple[ProjectedLine, ...]
    faces: tuple[ProjectedFace, ...]
    edges: tuple[ProjectedLine, ...]
    vertices: tuple[ProjectedPoint, ...] = ()


@dataclass(frozen=True)
class _Camera:
    position: Vec3
    right: Vec3
    up: Vec3
    forward: Vec3
    perspective: bool
    pixels_per_unit: float
    focal_pixels: float


_BACKGROUND = (27, 33, 43)
_GRID = (57, 67, 81)
_AXIS_X = (174, 74, 78)
_AXIS_Y = (76, 151, 103)
_AXIS_Z = (81, 135, 190)
_EDGE = (20, 25, 32)
_SELECTION = (36, 207, 193)


def _normalize(vector: Vec3) -> Vec3:
    length = math.sqrt(sum(component * component for component in vector))
    if length <= 1e-15 or not math.isfinite(length):
        raise ViewportRenderError("Camera or surface direction is degenerate")
    return tuple(component / length for component in vector)  # type: ignore[return-value]


_LIGHT = _normalize((0.35, -0.45, 0.82))


def _dot(left: Vec3, right: Vec3) -> float:
    return sum(a * b for a, b in zip(left, right))


def _cross(left: Vec3, right: Vec3) -> Vec3:
    return (
        left[1] * right[2] - left[2] * right[1],
        left[2] * right[0] - left[0] * right[2],
        left[0] * right[1] - left[1] * right[0],
    )


def _add(left: Vec3, right: Vec3) -> Vec3:
    return tuple(a + b for a, b in zip(left, right))  # type: ignore[return-value]


def _sub(left: Vec3, right: Vec3) -> Vec3:
    return tuple(a - b for a, b in zip(left, right))  # type: ignore[return-value]


def _scale(vector: Vec3, scalar: float) -> Vec3:
    return tuple(value * scalar for value in vector)  # type: ignore[return-value]


def _identity() -> tuple[tuple[float, ...], ...]:
    return ((1.0, 0.0, 0.0, 0.0), (0.0, 1.0, 0.0, 0.0),
            (0.0, 0.0, 1.0, 0.0), (0.0, 0.0, 0.0, 1.0))


def _matrix_multiply(left, right):
    return tuple(tuple(sum(left[row][k] * right[k][column] for k in range(4))
                       for column in range(4)) for row in range(4))


def _rotation_rows(degrees):
    rx, ry, rz = (math.radians(value) for value in degrees)
    cx, sx = math.cos(rx), math.sin(rx)
    cy, sy = math.cos(ry), math.sin(ry)
    cz, sz = math.cos(rz), math.sin(rz)
    # XYZ Euler, applied to column vectors: Rz * Ry * Rx.
    return (
        (cz * cy, cz * sy * sx - sz * cx, cz * sy * cx + sz * sx),
        (sz * cy, sz * sy * sx + cz * cx, sz * sy * cx - cz * sx),
        (-sy, cy * sx, cy * cx),
    )


def _local_matrix(obj: SceneObject):
    rotation, scale = _rotation_rows(obj.rotation_degrees), obj.scale
    linear = tuple(tuple(rotation[row][column] * scale[column] for column in range(3))
                   for row in range(3))
    return (
        (*linear[0], obj.position[0]),
        (*linear[1], obj.position[1]),
        (*linear[2], obj.position[2]),
        (0.0, 0.0, 0.0, 1.0),
    )


def _world_matrices(scene: Scene):
    matrices = {}
    visiting = set()

    def resolve(object_id: str, depth: int = 0):
        if object_id in matrices:
            return matrices[object_id]
        if depth > 256:
            raise ViewportRenderError("Object hierarchy exceeds the 256-level viewport limit")
        if object_id in visiting:
            raise ViewportRenderError("Object hierarchy contains a parent cycle")
        obj = scene.objects[object_id]
        visiting.add(object_id)
        local = _local_matrix(obj)
        parent = resolve(obj.parent_id, depth + 1) if obj.parent_id else _identity()
        world = _matrix_multiply(parent, local)
        visiting.remove(object_id)
        matrices[object_id] = world
        return world

    for object_id in scene.objects:
        resolve(object_id)
    return matrices


FROZEN_COLOR = (0.34, 0.36, 0.39, 1.0)


def hidden_object_ids(scene: Scene) -> set[str]:
    """Return objects hidden directly, through a hidden parent branch or with their layer."""
    layers = layers_with(scene, "hidden")
    hidden = {obj.id for obj in scene.objects.values() if obj.layer in layers} if layers else set()
    for object_id in scene.objects:
        current = object_id
        visited = set()
        while current is not None and current not in visited:
            visited.add(current)
            obj = scene.objects.get(current)
            if obj is None:
                break
            if obj.hidden:
                hidden.add(object_id)
                break
            current = obj.parent_id
    return hidden


def scene_bounds(scene: Scene) -> tuple[Vec3, Vec3] | None:
    """Return world-space axis-aligned mesh bounds, or ``None`` for an empty scene."""
    scene.validate()
    if not scene.objects:
        return None
    matrices = _world_matrices(scene)
    hidden = hidden_object_ids(scene)
    minima = [math.inf, math.inf, math.inf]
    maxima = [-math.inf, -math.inf, -math.inf]
    for object_id, obj in scene.objects.items():
        if object_id in hidden:
            continue
        matrix = matrices[object_id]
        for point in drawn_vertices(obj):
            transformed = _transform_point(matrix, point)
            for axis, value in enumerate(transformed):
                minima[axis] = min(minima[axis], value)
                maxima[axis] = max(maxima[axis], value)
    if not all(math.isfinite(value) for value in (*minima, *maxima)):
        return None
    return tuple(minima), tuple(maxima)  # type: ignore[return-value]


def object_bounds(scene: Scene, object_id: str) -> tuple[Vec3, Vec3]:
    """Return one object's axis-aligned world bounds."""
    if object_id not in scene.objects:
        raise ViewportRenderError(f"Unknown object: {object_id}")
    obj = scene.objects[object_id]
    if obj.group:
        from .groups import contents_of
        boxes = [object_bounds(scene, item) for item in contents_of(scene, [object_id])
                 if scene.objects[item].mesh.vertices or scene.objects[item].light is not None]
        if not boxes:
            raise ViewportRenderError(f"{obj.name} is empty")
        return (tuple(min(box[0][axis] for box in boxes) for axis in range(3)),
                tuple(max(box[1][axis] for box in boxes) for axis in range(3)))  # type: ignore[return-value]
    vertices = drawn_vertices(obj)
    if not vertices:
        raise ViewportRenderError(f"{obj.name} has no vertices to align")
    matrix = _world_matrices(scene)[object_id]
    points = [_transform_point(matrix, vertex) for vertex in vertices]
    if any(not math.isfinite(value) for point in points for value in point):
        raise ViewportRenderError(f"{obj.name} has non-finite world-space geometry")
    return (
        tuple(min(point[axis] for point in points) for axis in range(3)),
        tuple(max(point[axis] for point in points) for axis in range(3)),
    )  # type: ignore[return-value]


def object_world_origin(scene: Scene, object_id: str) -> Vec3:
    """Return the object's transformed origin, including all parent transforms."""
    if object_id not in scene.objects:
        raise ViewportRenderError(f"Unknown object: {object_id}")
    matrix = _world_matrices(scene)[object_id]
    return matrix[0][3], matrix[1][3], matrix[2][3]


def object_world_matrix(scene: Scene, object_id: str):
    """Return the 4x4 matrix that places an object's local points in the world."""
    if object_id not in scene.objects:
        raise ViewportRenderError(f"Unknown object: {object_id}")
    return _world_matrices(scene)[object_id]


def relative_transform(scene: Scene, object_id: str, parent_id: str | None):
    """Position, rotation, scale that keep an object in place under another parent, or none.

    The last value is False when no such numbers exist (the object would be skewed); the
    others are then the closest fit, with the pivot still in the right place.
    """
    import numpy as np

    obj = scene.objects[object_id]
    matrices = _world_matrices(scene)
    old_parent = np.array(matrices[obj.parent_id] if obj.parent_id else _identity())
    new_parent = np.array(matrices[parent_id] if parent_id else _identity())
    if np.array_equal(old_parent, new_parent):
        return obj.position, obj.rotation_degrees, obj.scale, True
    try:
        local = np.linalg.solve(new_parent, np.array(matrices[object_id]))
    except np.linalg.LinAlgError as exc:
        raise ViewportRenderError("The parent has no usable size") from exc
    return closest_transform(local, obj.scale, obj.name)


def rotation_matrix(degrees):
    import numpy as np

    return np.array(_rotation_rows(degrees))


def _tidy(value) -> float:
    value = float(value)
    short = round(value, 9)
    return short + 0.0 if abs(short - value) <= 1e-12 * max(1.0, abs(value)) else value


def _rotation_degrees(turn) -> Vec3:
    flat = math.hypot(turn[0, 0], turn[1, 0])
    if flat > 1e-9:
        angles = (math.atan2(turn[2, 1], turn[2, 2]), math.atan2(-turn[2, 0], flat),
                  math.atan2(turn[1, 0], turn[0, 0]))
    else:
        angles = (math.atan2(-turn[1, 2], turn[1, 1]), math.atan2(-turn[2, 0], flat), 0.0)
    return tuple(_tidy(math.degrees(angle)) for angle in angles)  # type: ignore[return-value]


def closest_rotation(linear) -> Vec3:
    """The rotation whose axes point as closely as possible along the columns of a matrix."""
    import numpy as np

    linear = np.array(linear, dtype=float)
    linear /= np.linalg.norm(linear, axis=0)
    left, _sizes, right = np.linalg.svd(linear)
    if np.linalg.det(left @ right) < 0.0:
        left[:, 2] = -left[:, 2]
    return _rotation_degrees(left @ right)


def turned_degrees(obj: SceneObject, delta) -> Vec3:
    """The object's rotation after turning it around its own axes, the way its rings point."""
    signs = [math.copysign(1.0, value) for value in obj.scale]
    delta = [float(delta[i]) * signs[(i + 1) % 3] * signs[(i + 2) % 3] for i in range(3)]
    turn = rotation_matrix(obj.rotation_degrees) @ rotation_matrix(delta)
    simple = tuple(old + change for old, change in zip(obj.rotation_degrees, delta))
    # Adding the numbers is often the same turn; then a full circle stays readable as 360.
    return simple if abs(rotation_matrix(simple) - turn).max() <= 1e-12 else _rotation_degrees(turn)


def closest_transform(local, scale, name: str):
    """Split a matrix into (position, rotation, scale, whether they match it exactly)."""
    import numpy as np

    linear = local[:3, :3]
    lengths = np.linalg.norm(linear, axis=0)
    if not np.isfinite(local).all() or not (lengths > 0.0).all():
        raise ViewportRenderError(f"{name} has no usable size")
    signs = np.sign(scale)  # keep the object mirrored on the axis it already was
    if np.linalg.det(linear / lengths) * signs.prod() < 0.0:
        signs[0] = -signs[0]
    scale = lengths * signs
    left, _sizes, right = np.linalg.svd(linear / scale)
    turn = left @ right  # the nearest pure rotation
    exact = bool(np.abs(turn * scale - linear).max() <= 1e-6 * lengths.max())
    return tuple(map(_tidy, local[:3, 3])), _rotation_degrees(turn), tuple(map(_tidy, scale)), exact


def turned_inside_out(matrix) -> bool:
    """Whether an object is flipped, so its polygons run the other way round and would be lit from inside."""
    a, b, c = (row[:3] for row in matrix[:3])
    return _dot(tuple(a), _cross(tuple(b), tuple(c))) < 0.0


def object_world_axes(scene: Scene, object_id: str) -> tuple[Vec3, Vec3, Vec3]:
    """Return normalized world-space local axes, including parent transforms."""
    if object_id not in scene.objects:
        raise ViewportRenderError(f"Unknown object: {object_id}")
    matrix = _world_matrices(scene)[object_id]
    axes = []
    for column in range(3):
        axis = tuple(matrix[row][column] for row in range(3))
        length = math.sqrt(sum(value * value for value in axis))
        if not math.isfinite(length) or length <= 1e-12:
            raise ViewportRenderError("Object transform has a degenerate axis")
        axes.append(tuple(value / length for value in axis))
    return tuple(axes)  # type: ignore[return-value]


def translate_object_world(scene: Scene, object_id: str, delta: Vec3) -> None:
    """Move an object's origin by a world-space vector, preserving its parent."""
    obj = scene.objects.get(object_id)
    if obj is None:
        raise ViewportRenderError(f"Unknown object: {object_id}")
    world_delta = tuple(float(value) for value in delta)
    if obj.parent_id is None:
        obj.position = tuple(obj.position[i] + world_delta[i] for i in range(3))
        return

    parent_matrix = _world_matrices(scene)[obj.parent_id]
    # Invert the parent's 3x3 linear transform so a requested world movement
    # becomes the correct local position delta under rotation and scale.
    augmented = [
        [parent_matrix[row][column] for column in range(3)] + [world_delta[row]]
        for row in range(3)
    ]
    for column in range(3):
        pivot = max(range(column, 3), key=lambda row: abs(augmented[row][column]))
        if abs(augmented[pivot][column]) <= 1e-12:
            raise ViewportRenderError(f"{obj.name} has a singular parent transform")
        augmented[column], augmented[pivot] = augmented[pivot], augmented[column]
        divisor = augmented[column][column]
        augmented[column] = [value / divisor for value in augmented[column]]
        for row in range(3):
            if row == column:
                continue
            factor = augmented[row][column]
            augmented[row] = [augmented[row][index] - factor * augmented[column][index]
                              for index in range(4)]
    local_delta = tuple(augmented[row][3] for row in range(3))
    obj.position = tuple(obj.position[i] + local_delta[i] for i in range(3))


def unlinked_copy(scene: Scene, object_id: str) -> SceneObject:
    """A copy for exporters that cannot write links: the parents' transforms go into the mesh."""
    import numpy as np

    obj = SceneObject.from_dict(scene.objects[object_id].to_dict())
    if obj.modifiers:
        obj.mesh, obj.modifiers = obj.shown_mesh(), []
        if obj.spline is not None:
            obj.spline, obj.shape = None, None
    if obj.parent_id is None:
        return obj
    matrix = np.array(_world_matrices(scene)[object_id])
    points = np.array(obj.mesh.vertices, dtype=float).reshape(-1, 3) @ matrix[:3, :3].T + matrix[:3, 3]
    obj.parent_id, obj.position, obj.rotation_degrees, obj.scale = None, (0.0,) * 3, (0.0,) * 3, (1.0,) * 3
    if np.linalg.det(matrix[:3, :3]) < 0.0:  # stay marked as mirrored, so the outside stays outside
        points[:, 0] = -points[:, 0]
        obj.scale = (-1.0, 1.0, 1.0)
    obj.mesh.vertices = list(map(tuple, points.tolist()))
    return obj


def turned_in_world(scene: Scene, object_id: str, turn) -> Vec3:
    """The object's rotation after a turn around a world direction through its pivot.

    ``turn`` points along the axis and is as long as the angle in degrees.
    """
    import numpy as np

    obj = scene.objects.get(object_id)
    if obj is None:
        raise ViewportRenderError(f"Unknown object: {object_id}")
    turn = np.array(turn, dtype=float)
    degrees = float(np.linalg.norm(turn))
    if degrees <= 1e-12:
        return obj.rotation_degrees
    x, y, z = turn / degrees
    cross = np.array(((0.0, -z, y), (z, 0.0, -x), (-y, x, 0.0)))
    angle = math.radians(degrees)
    rotation = np.eye(3) + math.sin(angle) * cross + (1.0 - math.cos(angle)) * cross @ cross
    if obj.parent_id:
        parent = np.array(_world_matrices(scene)[obj.parent_id])[:3, :3]
        rotation = np.linalg.solve(parent, rotation @ parent)
    result = rotation @ rotation_matrix(obj.rotation_degrees)
    for axis in range(3):  # adding to one number is often the same turn, and easier to read
        for change in (degrees, -degrees):
            simple = tuple(value + (change if i == axis else 0.0) for i, value in enumerate(obj.rotation_degrees))
            if abs(rotation_matrix(simple) - result).max() <= 1e-12:
                return simple  # type: ignore[return-value]
    return closest_rotation(result)


def rotate_object_world(scene: Scene, object_id: str, turn) -> None:
    """Turn an object around a world direction through its pivot."""
    scene.objects[object_id].rotation_degrees = turned_in_world(scene, object_id, turn)


def _transform_point(matrix, point: Vec3) -> Vec3:
    x, y, z = point
    result = (
        matrix[0][0] * x + matrix[0][1] * y + matrix[0][2] * z + matrix[0][3],
        matrix[1][0] * x + matrix[1][1] * y + matrix[1][2] * z + matrix[1][3],
        matrix[2][0] * x + matrix[2][1] * y + matrix[2][2] * z + matrix[2][3],
    )
    if not all(math.isfinite(value) for value in result):
        raise ViewportRenderError("Object transform produced non-finite geometry")
    return result


def _camera(viewport: ViewportState, width: int, height: int) -> _Camera:
    target = viewport.target
    scale = min(width, height) / viewport.distance
    if viewport.view_type == "top":
        right, up, forward = (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, -1.0)
        position = (target[0], target[1], target[2] + viewport.distance)
    elif viewport.view_type == "bottom":
        right, up, forward = (-1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)
        position = (target[0], target[1], target[2] - viewport.distance)
    elif viewport.view_type == "front":
        right, up, forward = (1.0, 0.0, 0.0), (0.0, 0.0, 1.0), (0.0, 1.0, 0.0)
        position = (target[0], target[1] - viewport.distance, target[2])
    elif viewport.view_type == "back":
        right, up, forward = (-1.0, 0.0, 0.0), (0.0, 0.0, 1.0), (0.0, -1.0, 0.0)
        position = (target[0], target[1] + viewport.distance, target[2])
    elif viewport.view_type == "left":
        right, up, forward = (0.0, -1.0, 0.0), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)
        position = (target[0] - viewport.distance, target[1], target[2])
    elif viewport.view_type == "right":
        right, up, forward = (0.0, 1.0, 0.0), (0.0, 0.0, 1.0), (-1.0, 0.0, 0.0)
        position = (target[0] + viewport.distance, target[1], target[2])
    elif viewport.view_type == "perspective":
        azimuth, elevation = (math.radians(value) for value in viewport.orbit_degrees)
        # Keep a useful default three-quarter view until the user orbits it.
        if abs(azimuth) < 1e-9 and abs(elevation) < 1e-9:
            azimuth, elevation = math.radians(-45.0), math.radians(30.0)
        elevation = min(math.radians(89.0), max(math.radians(-89.0), elevation))
        direction = (
            math.cos(elevation) * math.cos(azimuth),
            math.cos(elevation) * math.sin(azimuth),
            math.sin(elevation),
        )
        position = _add(target, _scale(direction, viewport.distance))
        forward = _normalize(_sub(target, position))
        right = _normalize(_cross(forward, (0.0, 0.0, 1.0)))
        up = _normalize(_cross(right, forward))
        focal = height * 0.5 / math.tan(math.radians(45.0) * 0.5)
        return _Camera(position, right, up, forward, True, scale, focal)
    else:
        raise ViewportRenderError(f"Unsupported view type: {viewport.view_type!r}")
    return _Camera(position, right, up, forward, False, scale, 0.0)


def mesh_edge_array(corners, starts, counts):
    """Return each edge once as a sorted (low, high) vertex pair, from flat face corners."""
    import numpy as np

    if not len(corners):
        return np.zeros((0, 2), dtype=np.intp)
    following = np.arange(1, len(corners) + 1)
    following[starts + counts - 1] = starts
    other = corners[following]
    low, high = np.minimum(corners, other), np.maximum(corners, other)
    size = int(high.max()) + 1
    return np.column_stack(np.divmod(np.unique(low * size + high), size))


def orbit_viewport(viewport: ViewportState, width: int, height: int,
                   dx: float, dy: float, pivot: Vec3 | None = None) -> bool:
    """Turn a perspective camera around ``pivot`` as if the model were dragged by the mouse.

    The pivot keeps its place on screen, so starting to turn never makes the view jump.
    Without a usable pivot the camera turns around its own target. Flat views do not turn.
    """
    if not all(math.isfinite(value) for value in (dx, dy)):
        raise ViewportRenderError("Viewport drag must be finite")
    return turn_viewport(viewport, width, height, -dx * 0.5, dy * 0.5, pivot)


def turn_viewport(viewport: ViewportState, width: int, height: int,
                  around: float, over: float, pivot: Vec3 | None = None) -> bool:
    """Turn a perspective camera by degrees: ``around`` the vertical axis and up ``over`` the model."""
    if viewport.view_type != "perspective":
        return False
    if not all(math.isfinite(value) for value in (around, over)):
        raise ViewportRenderError("Viewport turn must be finite")
    before = _camera(viewport, width, height)
    # Read the angles from the camera: a saved (0, 0) means the default three-quarter view.
    azimuth = math.degrees(math.atan2(-before.forward[1], -before.forward[0]))
    elevation = math.degrees(math.asin(max(-1.0, min(1.0, -before.forward[2]))))
    azimuth = (azimuth + around + 180.0) % 360.0 - 180.0
    elevation = max(-89.0, min(89.0, elevation + over))
    if abs(azimuth) < 1e-6 and abs(elevation) < 1e-6:
        azimuth = 1e-6
    offset = None
    if pivot is not None:
        relative = _sub(pivot, before.position)
        offset = (_dot(relative, before.right), _dot(relative, before.up), _dot(relative, before.forward))
    viewport.orbit_degrees = (azimuth, elevation)
    if offset is not None:
        after = _camera(viewport, width, height)
        viewport.target = tuple(
            pivot[axis] - offset[0] * after.right[axis] - offset[1] * after.up[axis]
            + (viewport.distance - offset[2]) * after.forward[axis]
            for axis in range(3)
        )
    return True


def view_axes(viewport: ViewportState) -> tuple[Vec3, Vec3, Vec3]:
    """Return the camera's right, up and forward directions in the world."""
    camera = _camera(viewport, 100, 100)
    return camera.right, camera.up, camera.forward


def _project(point: Vec3, camera: _Camera, width: int, height: int):
    relative = _sub(point, camera.position)
    depth = _dot(relative, camera.forward)
    if camera.perspective:
        if depth <= 1e-5:
            return None
        factor = camera.focal_pixels / depth
    else:
        factor = camera.pixels_per_unit
    x = width * 0.5 + _dot(relative, camera.right) * factor
    y = height * 0.5 - _dot(relative, camera.up) * factor
    if not math.isfinite(x) or not math.isfinite(y) or not math.isfinite(depth):
        raise ViewportRenderError("Projection produced non-finite viewport coordinates")
    return (x, y), depth


def screen_matrix(viewport: ViewportState, width: int, height: int, world):
    """Three rows of four that turn a place in an object's space into (x * w, y * w, w) on the screen."""
    import numpy as np

    camera = _camera(viewport, width, height)
    right, up, forward = (np.append(way, -np.dot(way, camera.position))
                          for way in (camera.right, camera.up, camera.forward))
    deep = forward if camera.perspective else np.array((0.0, 0.0, 0.0, 1.0))
    size = camera.focal_pixels if camera.perspective else camera.pixels_per_unit
    return np.stack((size * right + width * 0.5 * deep, -size * up + height * 0.5 * deep, deep)) @ np.asarray(world, float)


def project_world_point(viewport: ViewportState, width: int, height: int, point: Vec3):
    """Project a world-space point using the same camera as rendering and picking."""
    if type(width) is not int or type(height) is not int or width < 1 or height < 1:
        raise ViewportRenderError("Viewport dimensions must be positive integers")
    viewport.validate()
    if len(point) != 3 or not all(math.isfinite(value) for value in point):
        raise ViewportRenderError("World point must contain three finite coordinates")
    return _project(tuple(float(value) for value in point), _camera(viewport, width, height), width, height)


FIT_STATE_COLORS = {"unknown": (122, 133, 143), "clear": (46, 184, 77),
                    "near": (242, 204, 48), "insufficient": (242, 112, 28),
                    "inside_candidate": (242, 112, 28), "crossing": (224, 45, 38)}
FIT_STATE_PRIORITY = {"unknown": 0, "clear": 1, "near": 2,
                      "insufficient": 3, "inside_candidate": 4, "crossing": 5}


def project_mesh_preview_edges(scene: Scene, object_id: str, local_vertices,
                               viewport: ViewportState, width: int, height: int,
                               *, color=(255, 166, 64), limit=250_000, vertex_states=None):
    """Project a detached local-space mesh preview as an overlay wireframe.

    With ``vertex_states``, each edge takes the clearance color of its worse end.
    """
    obj = scene.objects.get(object_id)
    if obj is None or obj.mesh is None or len(local_vertices) != len(obj.mesh.vertices):
        return ()
    if len(obj.mesh.edges) > limit:
        return ()
    camera = _camera(viewport, width, height)
    matrix = _world_matrices(scene)[object_id]
    projected = []
    for point in local_vertices:
        if len(point) != 3 or not all(math.isfinite(float(value)) for value in point):
            return ()
        projected.append(_project(_transform_point(matrix, tuple(point)), camera, width, height))
    lines = []
    for left, right in obj.mesh.edges:
        first, second = projected[left], projected[right]
        if first is not None and second is not None:
            line_color = color
            if vertex_states is not None:
                state = max((vertex_states.get(left, "unknown"), vertex_states.get(right, "unknown")),
                            key=FIT_STATE_PRIORITY.__getitem__)
                line_color = FIT_STATE_COLORS[state]
            lines.append(ProjectedLine(first[0], second[0], line_color, 1.6,
                                       "detached_preview", object_id, (left, right)))
    return tuple(lines)


def view_ray(viewport: ViewportState, width: int, height: int, x: float, y: float):
    """(start, direction) of the line of sight through a screen point."""
    camera = _camera(viewport, width, height)
    across, down = x - width * 0.5, height * 0.5 - y
    if camera.perspective:
        return camera.position, tuple(camera.forward[i] * camera.focal_pixels + camera.right[i] * across + camera.up[i] * down
                                      for i in range(3))
    return tuple(camera.position[i] + (camera.right[i] * across + camera.up[i] * down) / camera.pixels_per_unit
                 for i in range(3)), camera.forward


def drawing_point(viewport: ViewportState, width: int, height: int, x: float, y: float, normal: Vec3,
                  through: Vec3 = (0.0, 0.0, 0.0)) -> Vec3 | None:
    """Return where a screen point meets a plane, or ``None`` above the horizon."""
    camera, (start, ray) = _camera(viewport, width, height), view_ray(viewport, width, height, x, y)
    toward = _dot(ray, normal)
    if abs(toward) < 1e-9:
        return None
    amount = -_dot(_sub(start, through), normal) / toward
    if camera.perspective and amount * math.sqrt(_dot(ray, ray)) > 60.0 * viewport.distance:
        return None  # so close to the horizon that one pixel would be a huge jump
    if camera.perspective and amount <= 0.0:
        return None
    return tuple(start[i] + ray[i] * amount for i in range(3))  # type: ignore[return-value]


def viewport_drag_delta(viewport: ViewportState, width: int, height: int, origin: Vec3,
                        dx: float, dy: float) -> Vec3:
    """Convert screen-plane drag pixels to a world-space translation at a point."""
    if not all(math.isfinite(value) for value in (dx, dy)):
        raise ViewportRenderError("Viewport drag must be finite")
    if type(width) is not int or type(height) is not int or width < 1 or height < 1:
        raise ViewportRenderError("Viewport dimensions must be positive integers")
    camera = _camera(viewport, width, height)
    if camera.perspective:
        depth = _dot(_sub(origin, camera.position), camera.forward)
        if depth <= 1e-5:
            raise ViewportRenderError("Cannot transform an object behind the perspective camera")
        pixels_per_unit = camera.focal_pixels / depth
    else:
        pixels_per_unit = camera.pixels_per_unit
    if pixels_per_unit <= 1e-12 or not math.isfinite(pixels_per_unit):
        raise ViewportRenderError("Viewport scale is too small for a drag transform")
    horizontal = dx / pixels_per_unit
    vertical = -dy / pixels_per_unit
    return tuple(camera.right[index] * horizontal + camera.up[index] * vertical
                 for index in range(3))  # type: ignore[return-value]


def projected_object_rect(scene: Scene, object_id: str, viewport: ViewportState,
                          width: int, height: int):
    """Return a projected world-bounds rectangle for efficient object box selection."""
    if object_id not in scene.objects or object_id in hidden_object_ids(scene):
        return None
    minima, maxima = object_bounds(scene, object_id)
    corners = [(x, y, z) for x in (minima[0], maxima[0])
               for y in (minima[1], maxima[1]) for z in (minima[2], maxima[2])]
    projected = [project_world_point(viewport, width, height, point) for point in corners]
    visible = [item[0] for item in projected if item is not None]
    if not visible:
        return None
    return (min(point[0] for point in visible), min(point[1] for point in visible),
            max(point[0] for point in visible), max(point[1] for point in visible))


def projected_object_rects(scene: Scene, viewport: ViewportState, width: int, height: int):
    """Project visible object bounds with one hierarchy evaluation for marquee selection."""
    if type(width) is not int or type(height) is not int or width < 1 or height < 1:
        raise ViewportRenderError("Viewport dimensions must be positive integers")
    viewport.validate()
    camera = _camera(viewport, width, height)
    matrices = _world_matrices(scene)
    hidden = hidden_object_ids(scene)
    result = {}
    for obj in scene.objects.values():
        shown = [] if obj.id in hidden else drawn_vertices(obj)
        if not shown:
            continue
        minima = [math.inf, math.inf, math.inf]
        maxima = [-math.inf, -math.inf, -math.inf]
        for vertex in shown:
            for axis, coordinate in enumerate(vertex):
                minima[axis] = min(minima[axis], coordinate)
                maxima[axis] = max(maxima[axis], coordinate)
        corners = [(x, y, z) for x in (minima[0], maxima[0])
                   for y in (minima[1], maxima[1]) for z in (minima[2], maxima[2])]
        projected = [_project(_transform_point(matrices[obj.id], corner), camera, width, height)
                     for corner in corners]
        points = [item[0] for item in projected if item is not None]
        if points:
            result[obj.id] = (min(point[0] for point in points), min(point[1] for point in points),
                              max(point[0] for point in points), max(point[1] for point in points))
    return result


def _color(diffuse_color, shading: str, normal: Vec3, shine=None):
    """``shine`` is what the lights of the scene multiply the color with, see lights.py."""
    rgb = tuple(max(0, min(255, round(component * 255))) for component in diffuse_color[:3])
    if shading == "material":
        return rgb
    if shine is not None:
        return tuple(max(0, min(255, round(component * part))) for component, part in zip(rgb, shine))
    illumination = 0.28 + 0.72 * max(0.0, _dot(normal, _LIGHT))
    return tuple(max(0, min(255, round(component * illumination))) for component in rgb)


def _face_normal(points: list[Vec3]) -> Vec3:
    nx = ny = nz = 0.0
    for current, following in zip(points, points[1:] + points[:1]):
        nx += (current[1] - following[1]) * (current[2] + following[2])
        ny += (current[2] - following[2]) * (current[0] + following[0])
        nz += (current[0] - following[0]) * (current[1] + following[1])
    length = math.sqrt(nx * nx + ny * ny + nz * nz)
    if length <= 1e-15 or not math.isfinite(length):
        return (0.0, 0.0, 1.0)
    return (nx / length, ny / length, nz / length)


def _grid(camera: _Camera, viewport: ViewportState, width: int, height: int):
    if not viewport.grid_visible:
        return ()
    target = viewport.target
    span = max(1.0, min(50.0, viewport.distance * 0.5))
    divisions = min(50, max(4, math.ceil(span * 2.0)))
    step = max(0.1, math.ceil((span * 2.0 / divisions) * 10.0) / 10.0)
    count = min(100, math.ceil(span / step))
    lines = []
    for index in range(-count, count + 1):
        offset = index * step
        for axis in (0, 1):
            if viewport.view_type in ("top", "bottom", "perspective"):
                start = (target[0] - span, target[1] + offset, target[2]) if axis == 0 else (target[0] + offset, target[1] - span, target[2])
                end = (target[0] + span, target[1] + offset, target[2]) if axis == 0 else (target[0] + offset, target[1] + span, target[2])
                color = _AXIS_X if axis == 0 and index == 0 else _AXIS_Y if axis == 1 and index == 0 else _GRID
            elif viewport.view_type in ("front", "back"):
                start = (target[0] - span, target[1], target[2] + offset) if axis == 0 else (target[0] + offset, target[1], target[2] - span)
                end = (target[0] + span, target[1], target[2] + offset) if axis == 0 else (target[0] + offset, target[1], target[2] + span)
                color = _AXIS_X if axis == 0 and index == 0 else _AXIS_Z if axis == 1 and index == 0 else _GRID
            else:  # left/right view, horizontal axis is world Y
                start = (target[0], target[1] - span, target[2] + offset) if axis == 0 else (target[0], target[1] + offset, target[2] - span)
                end = (target[0], target[1] + span, target[2] + offset) if axis == 0 else (target[0], target[1] + offset, target[2] + span)
                color = _AXIS_Y if axis == 0 and index == 0 else _AXIS_Z if axis == 1 and index == 0 else _GRID
            first, last = _project(start, camera, width, height), _project(end, camera, width, height)
            if first is not None and last is not None:
                lines.append(ProjectedLine(first[0], last[0], color, 1.4 if index == 0 else 1.0))
    return tuple(lines)


def project_scene(scene: Scene, viewport: ViewportState, width: int, height: int, *,
                  weight_visualization: tuple[str, str] | None = None,
                  weight_values: dict[int, float] | None = None,
                  fit_visualization: tuple[str, dict[int, str]] | None = None,
                  gray_frozen: bool = True, all_points: bool = True, scene_lights: bool = True) -> ViewportFrame:
    """Project a validated scene into painter-friendly faces and grid lines."""
    from .lights import is_painted, shine, shining
    if type(width) is not int or type(height) is not int or width < 1 or height < 1:
        raise ViewportRenderError("Viewport dimensions must be positive integers")
    scene.validate()
    viewport.validate()
    camera = _camera(viewport, width, height)
    matrices = _world_matrices(scene)
    hidden = hidden_object_ids(scene)
    frozen = frozen_object_ids(scene) if gray_frozen else set()
    lamps = shining(scene) if scene_lights and viewport.shading == "solid" else []

    def light_at(obj, points, normal):
        """What the lights do to a polygon. A picture with painted light keeps its own."""
        if not lamps:
            return None
        if is_painted(obj):
            return (1.0, 1.0, 1.0)
        return shine(lamps, scene.background_light, tuple(sum(point[i] for point in points) / len(points) for i in range(3)), normal)

    faces = []
    edges = []
    vertices = []
    selected_objects = set(scene.selected_object_ids)
    if scene.active_object_id is not None:
        selected_objects.add(scene.active_object_id)
    for obj in scene.objects.values():
        if obj.id in hidden or is_flat(obj):  # lines are painted on top, see line_tools.py
            continue
        if obj.id in scene.protected_components:
            # Protection changes edit permissions, not rendering visibility.
            pass
        mesh = (obj.shown_mesh()
                if obj.spline is not None or not (scene.component_object_id == obj.id
                                                  and scene.selection_mode in {"vertex", "edge", "face"})
                else obj.mesh)
        world_vertices = [_transform_point(matrices[obj.id], point) for point in mesh.vertices]
        flipped = turned_inside_out(matrices[obj.id])
        if scene.selection_mode == "vertex" and scene.component_object_id == obj.id and obj.spline is None:
            for vertex_index, world_point in enumerate(world_vertices):
                projected = _project(world_point, camera, width, height)
                if projected is not None and (all_points or vertex_index in scene.selected_vertex_indices):
                    vertices.append(ProjectedPoint(projected[0], projected[1], obj.id, vertex_index,
                                                   vertex_index in scene.selected_vertex_indices))
        material = scene.materials.get(obj.material_id) if obj.material_id else None
        base_color = material.diffuse_color if material else (0.58, 0.64, 0.72, 1.0)
        is_selected = viewport.overlays_visible and obj.id in selected_objects
        for face_index, face in enumerate(mesh.faces):
            source_points = [world_vertices[index] for index in face]
            projected = [_project(point, camera, width, height) for point in source_points]
            if any(point is None for point in projected):
                continue
            normal = _face_normal(source_points)
            if flipped:
                normal = _scale(normal, -1.0)
            selected_face = (viewport.overlays_visible and scene.component_object_id == obj.id
                             and face_index in scene.selected_face_indices)
            face_material_id = (
                mesh.face_material_ids[face_index]
                if mesh.face_material_ids else None
            ) or obj.material_id
            face_material = scene.materials.get(face_material_id) if face_material_id else None
            face_color = (FROZEN_COLOR if obj.id in frozen else
                          face_material.diffuse_color if face_material else base_color)
            binding = obj.skin_binding
            if fit_visualization is not None and fit_visualization[0] == obj.id:
                states = fit_visualization[1]
                palette, priority = FIT_STATE_COLORS, FIT_STATE_PRIORITY
                state = max((states.get(index, "unknown") for index in face),
                            key=lambda item: priority.get(item, 0))
                color = palette.get(state, palette["unknown"])
            elif (weight_visualization is not None and weight_visualization[0] == obj.id
                    and (binding is not None or weight_values is not None)):
                amount = sum((weight_values[index] if weight_values is not None and index in weight_values
                              else (binding.weights[index].get(weight_visualization[1], 0.0)
                                    if binding is not None else 0.0))
                             for index in face) / len(face)
                color = tuple(round(component * 255) for component in weight_color(amount)[:3])
            else:
                color = _SELECTION if selected_face else _color(
                    face_color, viewport.shading, normal, light_at(obj, source_points, normal))
            faces.append(ProjectedFace(
                tuple(item[0] for item in projected if item is not None),
                sum(item[1] for item in projected if item is not None) / len(projected),
                color, obj.id, face_index, selected_face or is_selected,
            ))
            if viewport.shading == "wireframe":
                for edge_index, (start, end) in enumerate(zip(projected, projected[1:] + projected[:1])):
                    indices = tuple(sorted((face[edge_index], face[(edge_index + 1) % len(face)])))
                    component_edge = scene.selection_mode == "edge" and scene.component_object_id == obj.id
                    selected_edge = component_edge and indices in scene.selected_edges
                    edges.append(ProjectedLine(start[0], end[0], _SELECTION if selected_edge else
                                               (_SELECTION if is_selected else _EDGE),
                                               2.2 if selected_edge else (1.7 if is_selected else 1.0),
                                               "component_edge" if component_edge else "mesh",
                                               obj.id if component_edge else None, indices if component_edge else None))
        if is_selected and viewport.shading != "wireframe":
            for start_index, end_index in mesh.edges:
                start = _project(world_vertices[start_index], camera, width, height)
                end = _project(world_vertices[end_index], camera, width, height)
                if start is not None and end is not None:
                    edge_selected = (scene.selection_mode == "edge" and scene.component_object_id == obj.id
                                     and (start_index, end_index) in scene.selected_edges)
                    edges.append(ProjectedLine(start[0], end[0], _SELECTION, 2.2 if edge_selected else 1.4,
                                               "component_edge" if scene.selection_mode == "edge"
                                               and scene.component_object_id == obj.id else "selection",
                                               obj.id if scene.selection_mode == "edge"
                                               and scene.component_object_id == obj.id else None,
                                               (start_index, end_index) if scene.selection_mode == "edge"
                                               and scene.component_object_id == obj.id else None))
        other = other_half(obj) if obj.modifiers and mesh is obj.mesh else None
        if other is None:
            continue
        for face_index, face in enumerate(other.mesh.faces):  # what Symmetry adds; it cannot be picked
            source_points = [_transform_point(matrices[obj.id], other.mesh.vertices[index]) for index in face]
            projected = [_project(point, camera, width, height) for point in source_points]
            if any(point is None for point in projected):
                continue
            face_material_id = (mesh.face_material_ids[face_index] if mesh.face_material_ids else None) or obj.material_id
            face_material = scene.materials.get(face_material_id) if face_material_id else None
            normal = _scale(_face_normal(source_points), -1.0 if flipped else 1.0)
            faces.append(ProjectedFace(
                tuple(item[0] for item in projected), sum(item[1] for item in projected) / len(projected),
                _color(face_material.diffuse_color if face_material else base_color, viewport.shading, normal,
                       light_at(obj, source_points, normal)), obj.id, len(mesh.faces) + face_index, False))
            if viewport.shading == "wireframe":
                for start, end in zip(projected, projected[1:] + projected[:1]):
                    edges.append(ProjectedLine(start[0], end[0], _EDGE, 1.0, "mesh", None, None))
    faces.sort(key=lambda face: face.depth, reverse=True)
    return ViewportFrame(width, height, viewport.view_type.title(), _BACKGROUND,
                         _grid(camera, viewport, width, height), tuple(faces), tuple(edges), tuple(vertices))


def project_reference_surface(positions, faces, viewport: ViewportState, width: int, height: int,
                              *, color=(104, 164, 204), face_limit=10_000) -> ViewportFrame:
    """Project an isolated reference surface without consulting or mutating Scene."""
    if type(width) is not int or type(height) is not int or width < 1 or height < 1:
        raise ViewportRenderError("Viewport dimensions must be positive integers")
    if (type(face_limit) is not int or not 1 <= face_limit <= 10_000
            or not isinstance(positions, (list, tuple)) or not positions or len(positions) > 100_000
            or not isinstance(faces, (list, tuple)) or not faces or len(faces) > face_limit):
        raise ViewportRenderError("Reference surface exceeds the supported geometry bound")
    viewport.validate()
    if (not isinstance(color, (tuple, list)) or len(color) != 3
            or any(type(channel) is not int or not 0 <= channel <= 255 for channel in color)):
        raise ViewportRenderError("Reference surface color is invalid")
    points: list[Vec3] = []
    for point in positions:
        if (not isinstance(point, (tuple, list)) or len(point) != 3
                or any(not isinstance(value, (int, float)) or not math.isfinite(value) for value in point)):
            raise ViewportRenderError("Reference surface contains invalid vertex coordinates")
        points.append(tuple(float(value) for value in point))  # type: ignore[arg-type]
    camera = _camera(viewport, width, height)
    projected_positions = [_project(point, camera, width, height) for point in points]
    projected_faces = []
    edges: list[ProjectedLine] = []
    seen_edges: set[tuple[int, int]] = set()
    for face_index, face in enumerate(faces):
        if (not isinstance(face, (tuple, list)) or len(face) != 3
                or any(type(index) is not int or not 0 <= index < len(points) for index in face)):
            raise ViewportRenderError("Reference surface contains an invalid triangle index")
        if any(projected_positions[index] is None for index in face):
            continue
        projected = [projected_positions[index] for index in face]
        face_points = [points[index] for index in face]
        normal = _face_normal(face_points)
        projected_faces.append(ProjectedFace(
            tuple(item[0] for item in projected if item is not None),
            sum(item[1] for item in projected if item is not None) / 3,
            _color(tuple(channel / 255 for channel in color), viewport.shading, normal),
            "viewer-reference-head", face_index, False,
        ))
        if viewport.shading == "wireframe":
            for edge_index, (start, end) in enumerate(zip(face, face[1:] + face[:1])):
                edge = tuple(sorted((start, end)))
                if edge in seen_edges:
                    continue
                seen_edges.add(edge)
                first, last = projected_positions[start], projected_positions[end]
                if first is not None and last is not None:
                    edges.append(ProjectedLine(first[0], last[0], _EDGE, 1.0, "viewer_reference"))
    projected_faces.sort(key=lambda face: face.depth, reverse=True)
    return ViewportFrame(
        width, height, viewport.view_type.title(), _BACKGROUND,
        _grid(camera, viewport, width, height),
        tuple(projected_faces) if viewport.shading != "wireframe" else (),
        tuple(edges), (),
    )


def project_reference_surfaces(surfaces, viewport: ViewportState, width: int, height: int,
                               *, face_limit=10_000) -> ViewportFrame:
    """Project bounded detached reference meshes through one copied camera."""
    if (not isinstance(surfaces, (tuple, list)) or not surfaces or len(surfaces) > 8
            or type(face_limit) is not int or not 1 <= face_limit <= 10_000):
        raise ViewportRenderError("Reference assembly must contain one to eight bounded meshes")
    total_faces = 0
    total_vertices = 0
    frames = []
    for surface in surfaces:
        if not isinstance(surface, (tuple, list)) or len(surface) != 3:
            raise ViewportRenderError("Reference assembly mesh record is malformed")
        positions, faces, color = surface
        total_vertices += len(positions) if isinstance(positions, (tuple, list)) else 100_001
        total_faces += len(faces) if isinstance(faces, (tuple, list)) else face_limit + 1
        if total_vertices > 100_000 or total_faces > face_limit:
            raise ViewportRenderError("Reference assembly exceeds the supported geometry limit")
        frames.append(project_reference_surface(
            positions, faces, viewport, width, height, color=color, face_limit=face_limit,
        ))
    base = frames[0]
    projected_faces = tuple(face for frame in frames for face in frame.faces)
    projected_faces = tuple(sorted(projected_faces, key=lambda face: face.depth, reverse=True))
    edges = tuple(edge for frame in frames for edge in frame.edges)
    return ViewportFrame(
        width, height, viewport.view_type.title(), _BACKGROUND, base.grid,
        projected_faces, edges, (),
    )


def _point_in_polygon(point: tuple[float, float], polygon: Iterable[tuple[float, float]]) -> bool:
    x, y = point
    points = tuple(polygon)
    inside = False
    previous = points[-1]
    for current in points:
        x0, y0 = previous
        x1, y1 = current
        if (y0 > y) != (y1 > y):
            crossing = (x1 - x0) * (y - y0) / (y1 - y0) + x0
            if x < crossing:
                inside = not inside
        previous = current
    return inside


def _segment_intersects_rect(start, end, bounds) -> bool:
    """Return whether a projected segment crosses an axis-aligned marquee."""
    left, top, right, bottom = bounds
    dx, dy = end[0] - start[0], end[1] - start[1]
    lower, upper = 0.0, 1.0
    for p, q in ((-dx, start[0] - left), (dx, right - start[0]),
                 (-dy, start[1] - top), (dy, bottom - start[1])):
        if abs(p) <= 1e-15:
            if q < 0:
                return False
            continue
        amount = q / p
        if p < 0:
            lower = max(lower, amount)
        else:
            upper = min(upper, amount)
        if lower > upper:
            return False
    return True


def projected_components_in_rect(
    scene: Scene, viewport: ViewportState, width: int, height: int,
    object_id: str, mode: str, rectangle: tuple[float, float, float, float],
):
    """Return component indices intersecting a viewport marquee on one mesh."""
    if mode not in {"vertex", "edge", "face"}:
        raise ViewportRenderError("Component marquee mode must be vertex, edge, or face")
    if type(width) is not int or type(height) is not int or width < 1 or height < 1:
        raise ViewportRenderError("Viewport dimensions must be positive integers")
    if (not isinstance(rectangle, (tuple, list)) or len(rectangle) != 4
            or any(isinstance(value, bool) or not isinstance(value, (int, float))
                   or not math.isfinite(value) for value in rectangle)):
        raise ViewportRenderError("Component marquee bounds must contain four finite coordinates")
    viewport.validate()
    obj = scene.objects.get(object_id)
    if obj is None or obj.id in hidden_object_ids(scene):
        return []
    mesh = obj.mesh
    left, top, right, bottom = rectangle
    left, right = sorted((left, right))
    top, bottom = sorted((top, bottom))
    bounds = (left, top, right, bottom)
    camera = _camera(viewport, width, height)
    matrix = _world_matrices(scene)[object_id]
    projected = []
    for vertex in mesh.vertices:
        result = _project(_transform_point(matrix, vertex), camera, width, height)
        projected.append(result[0] if result is not None else None)
    inside = lambda point: point is not None and left <= point[0] <= right and top <= point[1] <= bottom

    if mode == "vertex":
        return [index for index, point in enumerate(projected)
                if inside(point) and (obj.spline is None or index % 3 == 0)]
    if mode == "edge":
        return [edge for edge in mesh.edges
                if projected[edge[0]] is not None and projected[edge[1]] is not None
                and _segment_intersects_rect(projected[edge[0]], projected[edge[1]], bounds)]

    corners = ((left, top), (right, top), (right, bottom), (left, bottom))
    selected_faces = []
    for face_index, face in enumerate(mesh.faces):
        polygon = [projected[index] for index in face]
        if any(point is None for point in polygon):
            continue
        intersects = any(inside(point) for point in polygon)
        if not intersects:
            intersects = any(_segment_intersects_rect(start, end, bounds)
                             for start, end in zip(polygon, polygon[1:] + polygon[:1]))
        if not intersects:
            intersects = any(_point_in_polygon(corner, polygon) for corner in corners)
        if intersects:
            selected_faces.append(face_index)
    return selected_faces


def _pick_object_faces_numpy(obj, world_matrix, camera, width: int, height: int, x: float, y: float,
                             mesh=None):
    """Vectorized point-in-projected-face search; return nearest (depth, face index)."""
    try:
        import numpy as np
    except ImportError:  # Keep renderer/picking usable in minimal source environments.
        return False, None
    mesh = mesh or obj.mesh
    if not mesh.vertices or not mesh.faces:
        return True, None

    from .seen_parts import Spots, depth_at
    spots = Spots(mesh.vertices, world_matrix, camera, width, height)
    screen, valid_vertices = spots.screen, spots.usable
    start, way = spots.rays(np.array(((x, y),), dtype=np.float64))

    groups: dict[int, list[tuple[int, ...]]] = {}
    face_indices: dict[int, list[int]] = {}
    for index, face in enumerate(mesh.faces):
        groups.setdefault(len(face), []).append(face)
        face_indices.setdefault(len(face), []).append(index)

    nearest = None
    for corner_count, face_group in groups.items():
        if corner_count < 3:
            continue
        indices = np.asarray(face_group, dtype=np.intp)
        polygons = screen[indices]
        valid = np.all(valid_vertices[indices], axis=1)
        bounds = (np.min(polygons[:, :, 0], axis=1) <= x) & (x <= np.max(polygons[:, :, 0], axis=1))
        bounds &= (np.min(polygons[:, :, 1], axis=1) <= y) & (y <= np.max(polygons[:, :, 1], axis=1))
        candidates = np.flatnonzero(valid & bounds)
        if not len(candidates):
            continue

        points = polygons[candidates]
        inside = np.zeros(len(candidates), dtype=bool)
        previous = points[:, -1, :]
        for corner in range(corner_count):
            current = points[:, corner, :]
            crosses = (previous[:, 1] > y) != (current[:, 1] > y)
            denominator = current[:, 1] - previous[:, 1]
            safe_denominator = np.where(crosses, denominator, 1.0)
            crossing_x = ((current[:, 0] - previous[:, 0]) * (y - previous[:, 1])
                          / safe_denominator + previous[:, 0])
            inside ^= crosses & (x < crossing_x)
            previous = current
        hits = candidates[inside]
        if not len(hits):
            continue
        # How far away the polygon is right at the pointer: a large one in front may have its middle far off.
        hit_depths = depth_at(spots.places[indices[hits]], start[0], way[0])
        local_hit = int(np.argmin(hit_depths))
        candidate = (float(hit_depths[local_hit]), face_indices[corner_count][int(hits[local_hit])])
        if nearest is None or candidate[0] < nearest[0]:
            nearest = candidate
    return True, nearest


def _project_vertices(vertices, world_matrix, camera, width: int, height: int):
    """Project every vertex at once; return screen points, depths and which are in front."""
    import numpy as np

    matrix = np.asarray(world_matrix, dtype=np.float64)
    world = np.asarray(vertices, dtype=np.float64) @ matrix[:3, :3].T + matrix[:3, 3]
    relative = world - np.asarray(camera.position, dtype=np.float64)
    depths = relative @ np.asarray(camera.forward, dtype=np.float64)
    if camera.perspective:
        usable = depths > 1e-5
        factor = camera.focal_pixels / np.where(usable, depths, 1.0)
    else:
        usable = np.ones(len(depths), dtype=bool)
        factor = camera.pixels_per_unit
    screen = np.column_stack((
        width * 0.5 + (relative @ np.asarray(camera.right, dtype=np.float64)) * factor,
        height * 0.5 - (relative @ np.asarray(camera.up, dtype=np.float64)) * factor))
    return screen, depths, usable


LINE_REACH = 7.0  # pixels
LIGHT_REACH = 11.0


@dataclass(frozen=True)
class LineSpot:
    distance: float  # pixels from the pointer
    segment: int  # between two points of the line
    amount: float  # how far along it, from 0 to 1
    point: Vec3  # in the object's own space


def _near_curve(line, matrix, camera, width: int, height: int, x: float, y: float) -> LineSpot | None:
    """Return the spot on a line closest to a view pixel."""
    import numpy as np

    screen, depths, usable = _project_vertices(line.points, matrix, camera, width, height)
    pieces = np.flatnonzero(usable[:-1] & usable[1:])
    if not len(pieces):
        return None
    start, along = screen[pieces], screen[pieces + 1] - screen[pieces]
    length = (along ** 2).sum(axis=1)
    share = np.clip(((np.array((x, y)) - start) * along).sum(axis=1) / np.where(length > 1e-12, length, 1.0), 0.0, 1.0)
    distance = np.hypot(*(start + share[:, None] * along - (x, y)).T)
    best = int(np.argmin(distance))
    piece, share = int(pieces[best]), float(share[best])
    if camera.perspective:  # equal steps on screen are not equal steps in depth
        near, far = depths[piece], depths[piece + 1]
        share = float(share / far / ((1.0 - share) / near + share / far))
    first, last = line.amounts[piece], line.amounts[piece + 1]
    if line.segments[piece + 1] != line.segments[piece]:
        last = 1.0
    spot = line.points[piece] + share * (line.points[piece + 1] - line.points[piece])
    return LineSpot(float(distance[best]), int(line.segments[piece]), float(first + share * (last - first)),
                    tuple(spot.tolist()))


def near_line(scene: Scene, object_id: str, viewport: ViewportState, width: int, height: int,
              x: float, y: float) -> LineSpot | None:
    obj = scene.objects[object_id]
    matrix, camera = _world_matrices(scene)[object_id], _camera(viewport, width, height)
    found = [_near_curve(line, matrix, camera, width, height, x, y) for line in curves(obj.mesh.vertices, obj.spline)]
    return min((spot for spot in found if spot is not None), key=lambda spot: spot.distance, default=None)


def _first_in_sight(scene, matrices, hidden, camera, width: int, height: int, obj, points, depths, own) -> list[int]:
    """The first of these places on the points or edges of ``obj`` that no surface hides, as a list of one or none.

    ``own`` names the corners each place lies on.
    """
    import numpy as np
    from .seen_parts import Spots, in_sight

    if obj.spline is not None:  # the points of a line are drawn over everything
        return [0] if len(points) else []
    blockers = []
    for other in scene.objects.values():
        if other.id in hidden or other.group or other.light is not None or is_flat(other):
            continue
        mesh = obj.mesh if other is obj else other.shown_mesh()
        if mesh.vertices and mesh.faces:
            blockers.append((Spots(mesh.vertices, matrices[other.id], camera, width, height), mesh.faces,
                             other is obj))
    for begin in range(0, len(points), 32):  # the first few are usually enough, also on a dense model
        part = slice(begin, begin + 32)
        found = np.flatnonzero(in_sight(points[part], depths[part], own[part], blockers))
        if len(found):
            return [begin + int(found[0])]
    return []


def pick_scene(
    scene: Scene,
    viewport: ViewportState,
    width: int,
    height: int,
    x: float,
    y: float,
    mode: str = "object",
    *,
    validate_scene: bool = True,
):
    """Pick directly from scene geometry without materializing a full viewport frame.

    The interactive GPU canvas uses this path so selecting one item does not
    allocate and sort projected faces, edges, and points for the entire scene.
    Public callers validate by default; the UI skips redundant validation after
    scene load and edit transaction boundaries, like the GPU geometry builder.
    """
    if type(width) is not int or type(height) is not int or width < 1 or height < 1:
        raise ViewportRenderError("Viewport dimensions must be positive integers")
    if not all(math.isfinite(value) for value in (x, y)):
        raise ViewportRenderError("Pick point must be finite")
    if not isinstance(mode, str) or mode not in {"object", "face", "vertex", "edge"}:
        raise ViewportRenderError(f"Unsupported selection mode: {mode!r}")
    if validate_scene:
        scene.validate()
    viewport.validate()
    camera = _camera(viewport, width, height)
    matrices = _world_matrices(scene)
    hidden = hidden_object_ids(scene) | frozen_object_ids(scene)  # a click goes through frozen objects

    if mode == "vertex":
        import numpy as np

        object_id = scene.component_object_id
        obj = scene.objects.get(object_id) if object_id else None
        if (obj is None or obj.id in hidden or scene.selection_mode != "vertex"
                or not obj.mesh.vertices):
            return None
        screen, depths, usable = _project_vertices(obj.mesh.vertices, matrices[obj.id], camera, width, height)
        distances = (screen[:, 0] - x) ** 2 + (screen[:, 1] - y) ** 2
        close = np.flatnonzero(usable & (distances <= 9.0 * 9.0))
        if obj.spline is not None:
            close = close[close % 3 == 0]  # points, not their handles
        if viewport.see_through:
            close = close[np.lexsort((distances[close], depths[close]))]
        else:
            close = close[np.lexsort((depths[close], distances[close]))]
            close = close[_first_in_sight(scene, matrices, hidden, camera, width, height, obj, screen[close],
                                          depths[close], close[:, None])]
        return (obj.id, int(close[0])) if len(close) else None

    if mode == "edge":
        import numpy as np

        object_id = scene.component_object_id
        obj = scene.objects.get(object_id) if object_id and scene.selection_mode == "edge" else None
        if obj is None or obj.id in hidden or not obj.mesh.faces:
            return None
        screen, depths, usable = _project_vertices(obj.mesh.vertices, matrices[obj.id], camera, width, height)
        counts = np.fromiter(map(len, obj.mesh.faces), np.intp, len(obj.mesh.faces))
        corners = np.fromiter((index for face in obj.mesh.faces for index in face), np.intp, int(counts.sum()))
        edges = mesh_edge_array(corners, np.concatenate(([0], np.cumsum(counts)[:-1])).astype(np.intp), counts)
        edges = edges[usable[edges].all(axis=1)]
        if not len(edges):
            return None
        first, span = screen[edges[:, 0]], screen[edges[:, 1]] - screen[edges[:, 0]]
        length_squared = (span ** 2).sum(axis=1)
        along = ((x - first[:, 0]) * span[:, 0] + (y - first[:, 1]) * span[:, 1])
        amount = np.clip(along / np.where(length_squared == 0, 1.0, length_squared), 0.0, 1.0)
        nearest = first + amount[:, None] * span
        distances = (x - nearest[:, 0]) ** 2 + (y - nearest[:, 1]) ** 2
        close = np.flatnonzero(distances <= 7.0 * 7.0)
        close = close[np.argsort(distances[close], kind="stable")]
        if not viewport.see_through and len(close):
            near, far, share = depths[edges[close, 0]], depths[edges[close, 1]], amount[close]
            if camera.perspective:  # equal steps on screen are not equal steps in depth
                away = 1.0 / ((1.0 - share) / near + share / far)
            else:
                away = near + share * (far - near)
            close = close[_first_in_sight(scene, matrices, hidden, camera, width, height, obj, nearest[close], away,
                                          edges[close])]
        return (obj.id, tuple(edges[close[0]].tolist())) if len(close) else None

    if mode == "object":  # lights and lines are drawn over everything else, so they are picked first
        near = []
        for obj in scene.objects.values():
            if obj.light is not None and obj.id not in hidden:
                spot = _project(tuple(matrices[obj.id][row][3] for row in range(3)), camera, width, height)
                away = math.hypot(spot[0][0] - x, spot[0][1] - y) if spot is not None else math.inf
                if away <= LIGHT_REACH:
                    near.append((away, obj.id))
        if near:
            return min(near)[1]
        lines = [(found.distance, obj.id) for obj in scene.objects.values()
                 if is_flat(obj) and obj.id not in hidden
                 for line in curves(obj.mesh.vertices, obj.spline)
                 for found in (_near_curve(line, matrices[obj.id], camera, width, height, x, y),)
                 if found is not None and found.distance <= LINE_REACH]
        if lines:
            return min(lines)[1]
    nearest_face = None
    point = (x, y)
    for obj in scene.objects.values():
        if obj.id in hidden:
            continue
        mesh = obj.shown_mesh() if mode == "object" else obj.mesh
        numpy_available, candidate = _pick_object_faces_numpy(
            obj, matrices[obj.id], camera, width, height, x, y, mesh
        )
        if not numpy_available:
            # NumPy is optional for source consumers. Preserve a correct scalar
            # path when it is unavailable.
            world = [_transform_point(matrices[obj.id], vertex) for vertex in mesh.vertices]
            for face_index, face in enumerate(mesh.faces):
                projected = [_project(world[index], camera, width, height) for index in face]
                if any(item is None for item in projected):
                    continue
                coordinates = tuple(item[0] for item in projected)
                if (x < min(point[0] for point in coordinates) or x > max(point[0] for point in coordinates)
                        or y < min(point[1] for point in coordinates) or y > max(point[1] for point in coordinates)):
                    continue
                if _point_in_polygon(point, coordinates):
                    depth = sum(item[1] for item in projected) / len(projected)
                    if nearest_face is None or depth < nearest_face[0]:
                        nearest_face = (depth, obj.id, face_index)
        elif candidate is not None:
            # Where two surfaces lie in the same place, the object being worked on comes first.
            depth = candidate[0] - (1e-6 * abs(candidate[0]) if obj.id == scene.active_object_id else 0.0)
            if nearest_face is None or depth < nearest_face[0]:
                nearest_face = (depth, obj.id, candidate[1])
    if nearest_face is None:
        return None
    return nearest_face[1] if mode == "object" else (nearest_face[1], nearest_face[2])


def pick_object(frame: ViewportFrame, x: float, y: float) -> str | None:
    """Return the frontmost projected mesh object under a viewport point."""
    hit = pick_face(frame, x, y)
    return hit[0] if hit is not None else None


def pick_face(frame: ViewportFrame, x: float, y: float) -> tuple[str, int] | None:
    """Return the frontmost projected object/face pair under a viewport point."""
    if not math.isfinite(x) or not math.isfinite(y):
        raise ViewportRenderError("Pick point must be finite")
    hits = [face for face in frame.faces if _point_in_polygon((x, y), face.points)]
    if not hits:
        return None
    face = min(hits, key=lambda item: item.depth)
    return face.object_id, face.face_index


def pick_vertex(frame: ViewportFrame, x: float, y: float, radius: float = 9.0) -> tuple[str, int] | None:
    """Pick the nearest visible active-mesh vertex within a screen-space radius."""
    if not all(math.isfinite(value) for value in (x, y, radius)) or radius <= 0:
        raise ViewportRenderError("Vertex pick point and radius must be finite and positive")
    hits = [vertex for vertex in frame.vertices
            if (vertex.point[0] - x) ** 2 + (vertex.point[1] - y) ** 2 <= radius * radius]
    if not hits:
        return None
    vertex = min(hits, key=lambda item: (item.depth, (item.point[0] - x) ** 2 + (item.point[1] - y) ** 2))
    return vertex.object_id, vertex.vertex_index


def pick_edge(frame: ViewportFrame, x: float, y: float, radius: float = 7.0) -> tuple[str, tuple[int, int]] | None:
    """Pick the nearest projected edge of the active mesh."""
    if not all(math.isfinite(value) for value in (x, y, radius)) or radius <= 0:
        raise ViewportRenderError("Edge pick point and radius must be finite and positive")
    hits = []
    for edge in frame.edges:
        if edge.kind != "component_edge":
            continue
        ax, ay = edge.start
        bx, by = edge.end
        dx, dy = bx - ax, by - ay
        length_squared = dx * dx + dy * dy
        amount = 0.0 if length_squared == 0 else max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / length_squared))
        distance_squared = (x - (ax + amount * dx)) ** 2 + (y - (ay + amount * dy)) ** 2
        if distance_squared <= radius * radius:
            hits.append((distance_squared, edge))
    if not hits:
        return None
    edge = min(hits, key=lambda item: item[0])[1]
    return edge.object_id, edge.edge_indices
