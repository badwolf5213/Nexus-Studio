# SPDX-License-Identifier: GPL-2.0-or-later
"""Lights like the standard lights of 3ds Max: Omni, Spot and Direct.

A light is an object without a surface. It shines along its own downward direction, the way 3ds Max
does it, so turning the object turns the light. ``strength`` is the one rule for how bright a spot
gets. The views without a graphics card and Paint Light use it, and the shader below repeats it.
"""

from __future__ import annotations

from dataclasses import dataclass
import math

import numpy as np

KINDS = {"omni": "Omni", "spot": "Spot", "direct": "Direct"}
MOST = 8  # how many lights a view shows at once
BACKGROUND = 0.3  # how bright everything is where no light reaches
_FAR = 100_000.0
DEFAULTS = {"kind": "omni", "on": True, "color": [1.0, 0.86, 0.66], "multiplier": 1.0, "shadows": True,
            "limited": True, "start": 0.5, "end": 5.0,  # far attenuation, in meters
            "hotspot": 40.0, "falloff": 60.0,  # the whole angle of a spot, in degrees
            "inner": 0.8, "outer": 1.0,  # the beam of a direct light: its radius in meters
            "reach": 2.0}  # how far away the square to aim it with is
_RANGES = {"multiplier": (0.0, 100.0), "start": (0.0, _FAR), "end": (0.001, _FAR), "hotspot": (0.5, 175.0),
           "falloff": (1.0, 179.0), "inner": (0.0, _FAR), "outer": (0.001, _FAR), "reach": (0.001, _FAR)}
_PAIRS = (("start", "end"), ("hotspot", "falloff"), ("inner", "outer"))  # the first never passes the second


def _number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def problem(record) -> str | None:
    """Why this cannot be the settings of a light, or ``None``."""
    if not isinstance(record, dict) or set(record) != set(DEFAULTS) or record["kind"] not in KINDS:
        return "The settings of a light are invalid"
    if any(type(record[key]) is not bool for key in ("on", "shadows", "limited")):
        return "On, Shadows and Limit Distance must be on or off"
    color = record["color"]
    if not isinstance(color, list) or len(color) != 3 or not all(_number(part) and 0.0 <= part <= 1.0 for part in color):
        return "The color of a light needs three numbers from 0 to 1"
    for key, (low, high) in _RANGES.items():
        if not _number(record[key]) or not low <= record[key] <= high:
            return f"A light needs a {key} from {low:g} to {high:g}"
    if any(record[one] > record[two] for one, two in _PAIRS):
        return "The bright part of a light cannot be larger than the whole light"
    return None


def changed(record, settings) -> dict:
    """The settings of a light after some of them changed. The other one of a pair moves along if it has to."""
    if not isinstance(settings, dict) or not set(settings) <= set(DEFAULTS):
        raise ValueError("Unknown light setting")
    made = {**record, **settings}
    made["color"] = list(made["color"]) if isinstance(made["color"], (list, tuple)) else made["color"]
    for key, (low, high) in _RANGES.items():
        if not _number(made[key]):
            raise ValueError(f"A light needs a number for {key}")
        made[key] = min(max(float(made[key]), low), high)
    for one, two in _PAIRS:
        if made[one] > made[two]:
            if one in settings and two not in settings:
                made[two] = min(made[one], _RANGES[two][1])
            made[one] = min(made[one], made[two])
    wrong = problem(made)
    if wrong:
        raise ValueError(wrong)
    return made


@dataclass(frozen=True)
class Lamp:
    """A light in the world, ready to shine."""

    kind: str
    place: tuple
    way: tuple  # where it shines to
    color: tuple  # times its strength
    start: float
    end: float  # 0: no limit
    inner: float  # half the angle of a spot as a cosine, or the radius of a beam
    outer: float
    shadows: bool


def direction(matrix) -> np.ndarray:
    """Where a light with this world matrix shines to: its own downward direction."""
    way = -np.asarray(matrix, dtype=float)[:3, 2]
    length = np.linalg.norm(way)
    return way / length if length > 1e-12 else np.array((0.0, 0.0, -1.0))


def lamp(record, matrix) -> Lamp:
    matrix = np.asarray(matrix, dtype=float)
    spot = record["kind"] == "spot"
    inner, outer = ((math.cos(math.radians(record[key]) / 2.0) for key in ("hotspot", "falloff")) if spot
                    else (record["inner"], record["outer"]))
    return Lamp(record["kind"], tuple(matrix[:3, 3].tolist()), tuple(direction(matrix).tolist()),
                tuple(part * record["multiplier"] for part in record["color"]),
                record["start"], record["end"] if record["limited"] else 0.0, inner, outer, record["shadows"])


def shining(scene) -> list[Lamp]:
    """Every light that is on. As in 3ds Max, a hidden light goes on shining."""
    found = [obj for obj in scene.objects.values() if obj.light is not None and obj.light["on"]]
    if not found:
        return []
    from .viewport_render import _world_matrices
    matrices = _world_matrices(scene)
    return [lamp(obj.light, matrices[obj.id]) for obj in found]


def _soft(low, high, value):
    """0 below ``low``, 1 above ``high``, and a smooth way between."""
    share = np.clip((value - low) / np.maximum(high - low, 1e-6), 0.0, 1.0)
    return share * share * (3.0 - 2.0 * share)


def strength(light: Lamp, points, normals) -> np.ndarray:
    """How much of a light reaches points on surfaces that face along ``normals``, without shadows."""
    points, normals = np.asarray(points, dtype=float), np.asarray(normals, dtype=float)
    away, way = points - np.array(light.place), np.array(light.way)
    along = (away * way).sum(axis=-1)
    if light.kind == "direct":
        far, toward = along, np.broadcast_to(-way, away.shape)
    else:
        far = np.sqrt((away ** 2).sum(axis=-1))
        toward = -away / np.maximum(far, 1e-9)[..., None]
    result = np.maximum((normals * toward).sum(axis=-1), 0.0)
    if light.end > 0.0:
        result = result * (1.0 - _soft(light.start, light.end, far))
    if light.kind == "spot":
        result = result * _soft(light.outer, light.inner, along / np.maximum(far, 1e-9))
    elif light.kind == "direct":
        side = np.sqrt(np.maximum((away ** 2).sum(axis=-1) - along ** 2, 0.0))
        result = result * (1.0 - _soft(light.inner, light.outer, side)) * (along > 0.0)
    return result


def shine(lamps, background: float, point, normal) -> tuple[float, float, float]:
    """What a color is multiplied with at one point."""
    total = np.full(3, background)
    for light in lamps:
        total += np.array(light.color) * float(strength(light, point, normal))
    return tuple(total.tolist())


# -- for the graphics card ---------------------------------------------------

VERTEX = """
    attribute vec3 a_position;
    attribute vec3 a_normal;
    attribute vec4 a_color;
    attribute vec2 a_uv;
    uniform mat4 u_mvp;
    varying vec3 v_place;
    varying vec3 v_normal;
    varying vec4 v_color;
    varying vec2 v_uv;
    void main() {
        gl_Position = u_mvp * vec4(a_position, 1.0);
        v_place = a_position;
        v_normal = a_normal;
        v_color = a_color;
        v_uv = a_uv;
    }
"""
# A normal twice as long marks a model whose picture has the light in it already.
FRAGMENT = """
    varying vec3 v_place;
    varying vec3 v_normal;
    varying vec4 v_color;
    varying vec2 v_uv;
    uniform int u_use_texture;
    uniform sampler2D u_diffuse_texture;
    uniform int u_light_count;
    uniform float u_background;
    uniform vec4 u_light_place[8];
    uniform vec4 u_light_way[8];
    uniform vec4 u_light_color[8];
    uniform vec4 u_light_shape[8];
    float soft(float low, float high, float value) {
        float share = clamp((value - low) / max(high - low, 0.000001), 0.0, 1.0);
        return share * share * (3.0 - 2.0 * share);
    }
    void main() {
        vec3 total = vec3(1.0);
        float size = length(v_normal);
        if (size < 1.5) {
            vec3 normal = v_normal / max(size, 0.000001);
            total = vec3(u_background);
            for (int i = 0; i < 8; i++) {
                if (i < u_light_count) {
                    vec3 away = v_place - u_light_place[i].xyz;
                    vec3 way = u_light_way[i].xyz;
                    float kind = u_light_place[i].w;
                    float along = dot(away, way);
                    float far = kind > 1.5 ? along : length(away);
                    vec3 toward = kind > 1.5 ? -way : -away / max(far, 0.000001);
                    float part = max(dot(normal, toward), 0.0);
                    if (u_light_shape[i].y > 0.0) {
                        part *= 1.0 - soft(u_light_shape[i].x, u_light_shape[i].y, far);
                    }
                    if (kind > 1.5) {
                        float side = sqrt(max(dot(away, away) - along * along, 0.0));
                        part *= (1.0 - soft(u_light_shape[i].z, u_light_shape[i].w, side)) * (along > 0.0 ? 1.0 : 0.0);
                    } else if (kind > 0.5) {
                        part *= soft(u_light_shape[i].w, u_light_shape[i].z, along / max(far, 0.000001));
                    }
                    total += u_light_color[i].rgb * part;
                }
            }
        }
        vec4 color = u_use_texture == 0 ? v_color : texture2D(u_diffuse_texture, v_uv) * v_color;
        gl_FragColor = vec4(color.rgb * total, color.a);
    }
"""


def uniforms(lamps) -> dict[str, tuple]:
    """Name and four numbers of everything the shader needs to know about the lights."""
    found = {}
    for index, light in enumerate(lamps[:MOST]):
        found[f"u_light_place[{index}]"] = (*light.place, float(("omni", "spot", "direct").index(light.kind)))
        found[f"u_light_way[{index}]"] = (*light.way, 0.0)
        found[f"u_light_color[{index}]"] = (*light.color, 1.0)
        found[f"u_light_shape[{index}]"] = (light.start, light.end, light.inner, light.outer)
    return found


# -- changing the scene ------------------------------------------------------

def add(scene, kind: str, name: str, settings=None):
    from .scene import MeshData, SceneError
    if kind not in KINDS:
        raise SceneError("A light can be Omni, Spot or Direct")
    try:
        record = changed({**DEFAULTS, "kind": kind}, settings or {})
    except ValueError as exc:
        raise SceneError(str(exc)) from exc
    obj = scene._add_object(name, MeshData([], []))
    obj.light = record
    return obj


def _light(scene, object_id: str):
    from .scene import SceneError
    obj = scene._object(object_id)
    if obj.light is None:
        raise SceneError(f"{obj.name} is not a light")
    return obj


def set_light(scene, object_id: str, settings) -> None:
    from .scene import SceneError
    obj = _light(scene, object_id)
    try:
        obj.light = changed(obj.light, dict(settings))
    except (TypeError, ValueError) as exc:
        raise SceneError(str(exc)) from exc


def aim(scene, object_id: str, target) -> None:
    """Turn a light so it shines at a point in the world."""
    from .scene import SceneError, _vector
    from .viewport_render import object_world_matrix, rotate_object_world
    obj, target = _light(scene, object_id), np.array(_vector(target, 3, "Aim point"), dtype=float)
    matrix = np.array(object_world_matrix(scene, object_id), dtype=float)
    new, old = target - matrix[:3, 3], direction(matrix)
    far = float(np.linalg.norm(new))
    if far < 1e-6:
        raise SceneError("A light cannot shine at its own place")
    new /= far
    axis = np.cross(old, new)
    degrees = math.degrees(math.atan2(float(np.linalg.norm(axis)), float(old @ new)))
    if degrees > 179.999:  # straight back: any way around will do
        axis = np.cross(old, np.eye(3)[int(np.argmin(np.abs(old)))])
    length = float(np.linalg.norm(axis))
    if length > 1e-9:
        rotate_object_world(scene, object_id, axis / length * degrees)
    obj.light = changed(obj.light, {"reach": far})


# -- light that was painted onto a model --------------------------------------

LIGHT_MAP = "Painted Light"  # the UV map a model gets when its own has no room for light


def painted_problem(record) -> str | None:
    if (not isinstance(record, dict) or set(record) != {"material", "base", "faces", "map"}
            or not isinstance(record["material"], str) or not record["material"]
            or not (record["base"] is None or isinstance(record["base"], str))
            or not (record["map"] is None or isinstance(record["map"], str))
            or not (record["faces"] is None or isinstance(record["faces"], list)
                    and all(item is None or isinstance(item, str) for item in record["faces"]))):
        return "The record of the painted light is invalid"
    return None


def is_painted(obj) -> bool:
    """Whether the model still wears the picture with the light in it."""
    return (obj.painted_light is not None and obj.material_id == obj.painted_light["material"]
            and not any(obj.mesh.face_material_ids))


def without_paint(obj):
    """The object as it was before light was painted onto it. The object itself stays as it is."""
    from dataclasses import replace
    if not is_painted(obj):
        return obj
    record, mesh = obj.painted_light, obj.mesh
    fits = record["faces"] is not None and len(record["faces"]) == len(mesh.faces)
    maps, active = dict(mesh.uv_maps), mesh.active_uv_map
    if record["map"] in maps and active == LIGHT_MAP:
        maps.pop(LIGHT_MAP)
        active = record["map"]
    return replace(obj, material_id=record["base"], painted_light=None, mesh=replace(
        mesh, uv_maps=maps, active_uv_map=active, face_material_ids=list(record["faces"]) if fits else []))


def paint(scene, object_id: str, asset_id: str, uv_faces=None) -> str:
    """Let a model wear a picture of itself with light on it. Returns the new material."""
    from .scene import Material, SceneError
    from .uv_layouts import set_layout
    obj = scene._object(object_id)
    if not isinstance(asset_id, str) or not asset_id.strip():
        raise SceneError("The painted light must be a picture of this project")
    old = obj.painted_light["material"] if is_painted(obj) else None
    before = without_paint(obj)
    if before.material_id not in scene.materials:
        before.material_id = None
    record = {"material": "", "base": before.material_id, "map": None,
              "faces": list(before.mesh.face_material_ids) if any(before.mesh.face_material_ids) else None}
    obj.material_id, obj.mesh = before.material_id, before.mesh
    if uv_faces is not None:
        record["map"] = before.mesh.active_uv_map
        set_layout(scene, object_id, LIGHT_MAP, uv_faces)
    made = Material(name=f"{obj.name[:480]} with light", diffuse_color=(1.0, 1.0, 1.0, 1.0), texture_maps={"diffuse": asset_id})
    made.validate()
    scene.materials[made.id] = made
    record["material"] = made.id
    obj.material_id, obj.painted_light = made.id, record
    if obj.mesh.face_material_ids:
        from dataclasses import replace
        obj.mesh = replace(obj.mesh, face_material_ids=[])
    _drop(scene, old)
    return made.id


def take_off(scene, object_id: str) -> None:
    """Give a model the look back that it had before Paint Light."""
    from .scene import SceneError
    obj = scene._object(object_id)
    if not is_painted(obj):
        raise SceneError(f"{obj.name} has no painted light")
    old, before = obj.painted_light["material"], without_paint(obj)
    obj.material_id = before.material_id if before.material_id in scene.materials else None
    obj.mesh, obj.painted_light = before.mesh, None
    if any(item is not None and item not in scene.materials for item in obj.mesh.face_material_ids):
        obj.mesh.face_material_ids = [item if item in scene.materials else None for item in obj.mesh.face_material_ids]
    _drop(scene, old)


def _drop(scene, material_id) -> None:
    """Forget a picture with light in it that nothing wears any more."""
    if material_id in scene.materials and not any(
            obj.material_id == material_id or material_id in obj.mesh.face_material_ids for obj in scene.objects.values()):
        del scene.materials[material_id]
