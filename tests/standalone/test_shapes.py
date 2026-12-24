# SPDX-License-Identifier: GPL-2.0-or-later
"""Starter shapes that can be resized later, and copying objects in steps."""

import json
import unittest

import numpy as np

from nexus_studio.operations import OperationEngine, OperationError
from nexus_studio.scene import Scene, SceneError
from nexus_studio.shapes import LINE_SHAPES, SHAPES, default_settings, size_handles
from nexus_studio.viewport_render import object_bounds, object_world_origin


def _volume(mesh):
    """Signed volume: positive only when a closed mesh faces outward everywhere it matters."""
    points, total = np.array(mesh.vertices), 0.0
    for face in mesh.faces:
        for second, third in zip(face[1:], face[2:]):
            total += np.dot(points[face[0]], np.cross(points[second], points[third])) / 6
    return total


class ShapeTests(unittest.TestCase):
    def test_every_shape_is_valid_closed_and_faces_outward_with_any_segments(self):
        for kind, settings in SHAPES.items():
            if kind in LINE_SHAPES:  # no surface, see test_splines.py
                continue
            for extra in (0, 2):
                with self.subTest(kind, extra=extra):
                    values = default_settings(kind)
                    values.update({s.key: max(s.low, min(s.default, 6)) + extra for s in settings if s.is_count})
                    obj = Scene().add_shape(kind, "Shape", values)
                    obj.mesh.validate()
                    self.assertEqual(len(set(obj.mesh.vertices)), len(obj.mesh.vertices))
                    sides = {}
                    for face in obj.mesh.faces:
                        for edge in zip(face, face[1:] + face[:1]):
                            self.assertNotIn(edge, sides)  # neighbors run along a shared edge in opposite ways
                            sides[edge] = True
                    if kind != "plane":
                        self.assertTrue(all((b, a) in sides for a, b in sides))
                        self.assertGreater(_volume(obj.mesh), 0)

    def test_segments_do_not_change_the_size(self):
        scene = Scene()
        box = scene.add_shape("box", "Box", {"width": 2.0, "depth": 3.0, "height": 4.0, "width_segments": 2,
                                             "depth_segments": 3, "height_segments": 4})
        self.assertEqual(2 * (2 * 3 + 3 * 4 + 2 * 4), len(box.mesh.faces))
        self.assertEqual(((-1, -1.5, -2), (1, 1.5, 2)), tuple(map(tuple, object_bounds(scene, box.id))))
        self.assertAlmostEqual(24, _volume(box.mesh))

    def test_resizing_keeps_the_base_in_place_and_survives_saving(self):
        scene = Scene()
        box = scene.add_box("Box", (1, 1, 1))
        box.rotation_degrees, box.scale = (90.0, 0.0, 0.0), (1.0, 1.0, 2.0)
        low = max(v[1] for v in object_bounds(scene, box.id))  # the base faces +Y after the turn
        scene = Scene.from_dict(json.loads(json.dumps(scene.to_dict())))
        self.assertEqual("box", scene.shape_settings(box.id)[0])
        scene.set_shape(box.id, {"height": 3.0, "width_segments": 4})
        self.assertAlmostEqual(low, max(v[1] for v in object_bounds(scene, box.id)))
        self.assertEqual(4, scene.shape_settings(box.id)[1]["width_segments"])
        scene.validate()

    def test_hand_edits_lock_the_settings_and_undo_unlocks_them(self):
        scene = Scene()
        engine = OperationEngine(scene)
        result = engine.execute("create_shape", {"kind": "box", "name": "Box", "settings": {"width": 2.0},
                                                 "position": (0, 0, 0.5)})
        box = result.created_object_ids[0]
        engine.execute("set_component_positions", {"object_id": box, "vertex_indices": [0], "positions": [(9, 9, 9)]})
        self.assertIsNone(scene.shape_settings(box))
        with self.assertRaisesRegex(OperationError, "by hand"):
            engine.execute("set_shape", {"object_id": box, "settings": {"width": 5.0}})
        self.assertEqual((9.0, 9.0, 9.0), scene.objects[box].mesh.vertices[0])
        engine.undo()
        engine.execute("set_shape", {"object_id": box, "settings": {"width": 5.0}})
        self.assertEqual(5.0, scene.shape_settings(box)[1]["width"])
        engine.undo()
        self.assertEqual(2.0, scene.shape_settings(box)[1]["width"])

    def test_textures_stay_when_only_the_size_changes(self):
        scene = Scene()
        box = scene.add_box("Box", (1, 1, 1))
        box.mesh.uv_maps = {"UVMap": [[(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)] for _ in box.mesh.faces]}
        box.mesh.active_uv_map = "UVMap"
        self.assertFalse(scene.set_shape(box.id, {"width": 2.0}))
        self.assertIn("UVMap", scene.objects[box.id].mesh.uv_maps)
        self.assertTrue(scene.set_shape(box.id, {"width_segments": 2}))
        self.assertEqual({}, scene.objects[box.id].mesh.uv_maps)
        scene.validate()

    def test_bad_settings_are_refused_and_impossible_sizes_are_fitted(self):
        scene = Scene()
        for settings in ({"width": 0.0}, {"width": float("nan")}, {"color": 1}, {"width_segments": 1.5},
                         {"width_segments": 200, "depth_segments": 200, "height_segments": 200}):
            with self.assertRaises(SceneError):
                scene.add_shape("box", "Box", settings)
        self.assertEqual({}, scene.objects)
        capsule = scene.add_shape("capsule", "Capsule", {"radius": 2.0, "height": 1.0})
        self.assertEqual(4.0, scene.shape_settings(capsule.id)[1]["height"])
        torus = scene.add_shape("torus", "Torus", {"major_radius": 1.0, "minor_radius": 3.0})
        self.assertLess(scene.shape_settings(torus.id)[1]["minor_radius"], 1.0)
        data = scene.to_dict()
        for item in data["objects"]:
            item["shape"] = {"kind": "teapot"}  # a newer or damaged project still opens
        self.assertIsNone(Scene.from_dict(data).objects[capsule.id].shape)

    def test_size_handles_sit_on_the_surface(self):
        for kind in SHAPES:
            scene = Scene()
            obj = scene.add_shape(kind, "Shape", {})
            low, high = object_bounds(scene, obj.id)
            for handle in size_handles(kind, scene.shape_settings(obj.id)[1]):
                self.assertIn(handle.key, default_settings(kind))
                self.assertTrue(all(low[i] - 1e-9 <= handle.place[i] <= high[i] + 0.16 for i in range(3)), handle)


class CopyTests(unittest.TestCase):
    def test_copies_are_evenly_spaced_and_numbered(self):
        scene = Scene()
        engine = OperationEngine(scene)
        chair = scene.add_box("Chair_004", (1, 1, 1))
        made = engine.execute("copy_objects", {"object_ids": [chair.id], "count": 3,
                                               "value": (2.0, 0.0, 0.0)}).created_object_ids
        self.assertEqual([2.0, 4.0, 6.0], [scene.objects[item].position[0] for item in made])
        self.assertEqual(["Chair_001", "Chair_002", "Chair_003"], [scene.objects[item].name for item in made])
        self.assertEqual(list(made), scene.selected_object_ids)
        self.assertIsNotNone(scene.shape_settings(made[0]))
        engine.undo()
        self.assertEqual([chair.id], list(scene.objects))

    def test_turned_and_scaled_copies_continue_the_step(self):
        scene = Scene()
        box = scene.add_box("Box", (1, 1, 1))
        made = scene.copy_objects([box.id], 2, "rotate", (0, 0, 30))
        self.assertEqual([30, 60], [scene.objects[item].rotation_degrees[2] for item in made])
        made = scene.copy_objects([box.id], 2, "scale", (2, 1, 1))
        self.assertEqual([2, 4], [scene.objects[item].scale[0] for item in made])

    def test_children_follow_the_copied_parent(self):
        scene = Scene()
        table, lamp = scene.add_box("Table", (1, 1, 1)), scene.add_box("Lamp", (1, 1, 1))
        lamp.position, lamp.parent_id = (0.0, 0.0, 1.0), table.id
        made = scene.copy_objects([table.id, lamp.id], 1, "move", (5, 0, 0))
        self.assertEqual(made[0], scene.objects[made[1]].parent_id)
        self.assertEqual((5.0, 0.0, 1.0), tuple(object_world_origin(scene, made[1])))
        scene.validate()

    def test_rigged_mesh_can_be_copied(self):
        scene = Scene()
        box, rig = scene.add_box("Body", (1, 1, 1)), scene.create_skeleton("Rig")
        scene.bind_mesh(box.id, rig.id)
        made = scene.copy_objects([box.id], 2)
        scene.validate()
        self.assertEqual([box.id, *made], scene.skeletons[rig.id].bound_object_ids())

    def test_limits(self):
        scene = Scene()
        box = scene.add_box("Box", (1, 1, 1))
        for count in (0, 201, 1.5):
            with self.assertRaises(SceneError):
                scene.copy_objects([box.id], count)
        self.assertEqual([box.id], list(scene.objects))


if __name__ == "__main__":
    unittest.main()
