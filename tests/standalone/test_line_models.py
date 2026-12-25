# SPDX-License-Identifier: GPL-2.0-or-later
"""Extrude for lines: the models it makes, and dragging the height in a view."""

import importlib.util
import json
import math
import random
from pathlib import Path
import tempfile
import unittest
import uuid

import numpy as np

from nexus_studio.collada_export import export_collada
from nexus_studio.gpu_viewport import MeshDisplayCache, build_mesh_geometry
from nexus_studio.line_models import DEFAULTS, _crosses, crosses_axis, extruded
from nexus_studio.live_mesh import build_snapshot
from nexus_studio.obj_io import export_obj
from nexus_studio.operations import OperationEngine, OperationError
from nexus_studio.scene import Scene
from nexus_studio.smoothing import mesh_corner_normals
from nexus_studio.soft_selection import world_points
from nexus_studio.snapping import SnapGeometry
from nexus_studio.splines import record
from nexus_studio.stl_io import export_stl
from nexus_studio.viewport import ViewportState
from nexus_studio.viewport_render import object_bounds, object_world_matrix, pick_scene, project_world_point
from tests.standalone import test_splines
from tests.standalone.test_modeling_results import closed, volume

HAS_QT = importlib.util.find_spec("PySide6") is not None
L_FORM = ((0, 0), (3, 0), (3, 1), (1, 1), (1, 2), (0, 2))  # area 4


def _camera_view():
    return ViewportState(str(uuid.uuid4()), "perspective", "perspective", distance=9.0)


def size(mesh):
    return volume(mesh.vertices, mesh.faces)


class LineModelTests(unittest.TestCase):
    def setUp(self):
        self.engine = OperationEngine(Scene())

    @property
    def scene(self):
        return self.engine.scene

    def _run(self, operation, **values):
        return self.engine.execute(operation, values)

    def _line(self, spots, closed=True, kind="corner", name="L"):
        points = [[(*spot, 0.0), kind, (*spot, 0.0), (*spot, 0.0)] for spot in spots]
        return self._run("create_spline", name=name, points=points, closed=closed).created_object_ids[0]

    def _shape(self, kind="rectangle", **settings):
        return self._run("create_shape", kind=kind, name=kind, settings=settings).created_object_ids[0]

    def _raise(self, item, amount=2.0, **more):
        self._run("extrude_spline", object_id=item, amount=amount, **more)
        return self.scene.objects[item].shown_mesh()

    def _world(self, item):
        return world_points(object_world_matrix(self.scene, item), self.scene.objects[item].shown_mesh().vertices)

    def test_closed_lines_become_solids_facing_outward(self):
        for spots in (L_FORM, L_FORM[::-1]):
            for amount in (2.0, -2.0):
                for segments in (1, 3):
                    mesh = self._raise(self._line(spots), amount, segments=segments)
                    self.assertTrue(closed(mesh))
                    self.assertAlmostEqual(8.0, size(mesh))  # negative when it is inside out
                    self.assertEqual(6 * segments + 2, len(mesh.faces))
                    heights = np.array(mesh.vertices)[:, 2]
                    self.assertEqual((min(0.0, amount), max(0.0, amount)), (heights.min(), heights.max()))

    def test_open_lines_become_walls_and_caps_can_be_left_out(self):
        mesh = self._raise(self._line(L_FORM, closed=False), segments=2)
        self.assertEqual((18, 10), (len(mesh.vertices), len(mesh.faces)))
        item = self._line(L_FORM)
        self.assertEqual(7, len(self._raise(item, cap_end=False).faces))
        self.assertEqual(6, len(self._raise(item, cap_start=False).faces))  # the other one stays off
        self.assertEqual(8, len(self._raise(item, cap_start=True, cap_end=True).faces))

    def test_curves_are_round_and_corners_sharp(self):
        def hard_edges(item):
            mesh = self._raise(item)
            normals, count, start = mesh_corner_normals(mesh), 0, 0
            seen = {}
            for face in mesh.faces:
                for offset, index in enumerate(face):
                    if len(face) == 4 and mesh.vertices[index][2] == 0.0:
                        seen.setdefault(index, []).append(normals[start + offset])
                start += len(face)
            return sum(float(np.dot(*pair)) < 0.9999 for pair in seen.values() if len(pair) == 2)
        circle = self._shape("circle", radius=1.0)
        self.assertEqual(0, hard_edges(circle))
        self.assertAlmostEqual(2 * math.pi, size(self.scene.objects[circle].shown_mesh()), delta=0.06)
        self.assertEqual(0, hard_edges(self._shape(width=2.0, depth=1.0, corner_radius=0.2)))
        self.assertEqual(3, hard_edges(self._line(((0, 0), (2, 0), (1, 2)))))  # an odd number of sides
        self.assertEqual(6, hard_edges(self._line(L_FORM)))
        self.assertEqual(0, hard_edges(self._line(((0, 0), (2, 0), (2, 2), (0, 2)), kind="smooth")))
        item = self._line(((0, 0), (2, 0), (2, 2), (0, 2)), kind="smooth")
        self._run("set_spline_point_type", object_id=item, points=[2], type="corner")
        self.assertEqual(1, hard_edges(item))

    def test_the_model_follows_its_line(self):
        item = self._shape(width=2.0, depth=1.0)
        self._raise(item, 3.0)
        self._run("set_shape", object_id=item, settings={"width": 4.0})
        self.assertAlmostEqual(12.0, size(self.scene.objects[item].shown_mesh()))
        self._run("insert_spline_point", object_id=item, segment=0, amount=0.5)
        self._run("set_component_positions", object_id=item, vertex_indices=[3, 4, 5], positions=[(0.0, -1.5, 0.0)] * 3)
        self.assertAlmostEqual(18.0, size(self.scene.objects[item].shown_mesh()))
        self._run("delete_spline_points", object_id=item, points=[1])
        self.assertAlmostEqual(12.0, size(self.scene.objects[item].shown_mesh()))
        self._run("set_spline_closed", object_id=item, closed=False)
        self.assertEqual(3, len(self.scene.objects[item].shown_mesh().faces))
        for _step in range(5):
            self.engine.undo()
        self.assertAlmostEqual(6.0, size(self.scene.objects[item].shown_mesh()))
        self.engine.undo()
        self.assertEqual([], self.scene.objects[item].shown_mesh().faces)

    def test_crossing_bent_and_flat_outlines_never_break(self):
        for spots in (((0, 0), (2, 2), (2, 0), (0, 2)), ((0, 0), (1, 0), (2, 0)), ((0, 0), (2, 0), (1, 0), (1, 1)),
                      ((0, 0), (2, 0), (2, 1), (1, 0), (0, 1))):
            mesh = self._raise(self._line(spots))
            self.assertTrue(all(len(face) == 4 for face in mesh.faces), spots)  # sides only
        item = self._line(((0, 0), (0, 0), (2, 0), (2, 2), (2, 2), (0, 2), (0, 0)))  # points on top of each other
        self.assertEqual(6, len(self._raise(item).faces))
        self.assertAlmostEqual(8.0, size(self.scene.objects[item].shown_mesh()))
        item = self._line(L_FORM)
        self._raise(item)
        self._run("set_component_positions", object_id=item, vertex_indices=[3, 4, 5], positions=[(3.0, 0.0, 0.5)] * 3)
        mesh = self.scene.objects[item].shown_mesh()
        self.assertTrue(closed(mesh))
        self.assertAlmostEqual(8.0, size(mesh))  # no longer level, so the ends are triangles
        self.assertTrue(all(len(face) == 3 for face in mesh.faces[6:]))

    def test_other_modifiers_come_after_it(self):
        item = self._shape(width=2.0, depth=2.0)
        shell = {"id": "11111111-1111-4111-8111-111111111111", "name": "Shell", "type": "shell", "enabled": True,
                 "parameters": {"thickness": 0.1}}
        with self.assertRaisesRegex(OperationError, "Use Extrude on it first"):
            self._run("set_object_modifiers", object_id=item, modifiers=[shell])
        self._raise(item, cap_start=False, cap_end=False)
        before = len(self.scene.objects[item].shown_mesh().faces)
        stack = self.scene.objects[item].modifiers + [shell]
        self._run("set_object_modifiers", object_id=item, modifiers=stack)
        self.assertGreater(len(self.scene.objects[item].shown_mesh().faces), before)
        for wrong in (stack[::-1], [shell], stack + [dict(stack[0], id=item)]):
            with self.assertRaises(OperationError):
                self._run("set_object_modifiers", object_id=item, modifiers=wrong)
        self._raise(item, 5.0)
        self.assertEqual(["extrude", "shell"], [part["type"] for part in self.scene.objects[item].modifiers])
        box = self._run("create_box", name="B", dimensions=(1, 1, 1)).created_object_ids[0]
        for amount, target in ((1.0, box), (0.0, item), (float("nan"), item)):
            with self.assertRaises(OperationError):
                self._raise(target, amount)
        with self.assertRaisesRegex(OperationError, "not a line"):
            self._run("set_object_modifiers", object_id=box, modifiers=stack[:1])
        with self.assertRaisesRegex(OperationError, "Steps"):
            circle = self._shape("circle")
            self._raise(circle)
            for _time in range(3):
                for segment in range(0, 8, 2):
                    self._run("insert_spline_point", object_id=circle, segment=segment, amount=0.5)
            self._run("set_spline_steps", object_id=circle, steps=100)

    def test_saving_copying_and_the_pivot_keep_the_model(self):
        item = self._line(L_FORM)
        self._raise(item, 1.5, segments=2)
        self._run("rotate_object", object_id=item, delta_degrees=(30.0, 20.0, 10.0))
        self._run("scale_object", object_id=item, factors=(1.0, 2.0, 0.5))
        before = self._world(item)
        again = Scene.from_dict(json.loads(json.dumps(self.scene.to_dict())))
        self.assertEqual(self.scene.objects[item].shown_mesh().to_dict(), again.objects[item].shown_mesh().to_dict())
        for action, value in (("move", (1.0, 2.0, 3.0)), ("rotate", (40.0, 0.0, 25.0)), ("center", None),
                              ("world", None), ("reset", None)):
            self._run("set_pivot", object_id=item, action=action, value=value)
            np.testing.assert_allclose(self._world(item), before, atol=1e-9)
        copy, = self._run("copy_objects", object_ids=[item], count=1, change="move",
                          value=(5.0, 0.0, 0.0)).created_object_ids
        np.testing.assert_allclose(self._world(copy), before + (5.0, 0.0, 0.0), atol=1e-9)

    def test_views_picking_snapping_and_bounds(self):
        item = self._shape(width=2.0, depth=2.0)
        flat = build_mesh_geometry(self.scene, _camera_view())
        self.assertEqual(0, flat.triangle_vertices)
        self._raise(item, 3.0)
        np.testing.assert_allclose(object_bounds(self.scene, item), ((-1, -1, 0), (1, 1, 3)))
        state = _camera_view()
        spot = project_world_point(state, 500, 400, (0.0, -1.0, 1.5))[0]
        self.assertEqual(item, pick_scene(self.scene, state, 500, 400, *spot))
        for selecting in (False, True):  # the model stays in sight while its points are edited
            if selecting:
                self.scene.set_component_selection(item, "vertex", [3])
            drawn = build_mesh_geometry(self.scene, state)
            self.assertEqual((36, 0), (drawn.triangle_vertices, drawn.point_vertices))
        circle = self._shape("circle", radius=1.0)
        self._run("set_spline_steps", object_id=circle, steps=24)  # 100 corners, cut only once
        self._raise(circle)
        for place in ((0.0, 0.0, 0.0), (4.0, 1.0, 0.0)):
            self._run("move_object", object_id=circle, delta=place)
            drawn = np.frombuffer(build_mesh_geometry(self.scene, state).triangles, dtype=np.float32)
            corners = drawn.reshape(-1, 3, len(drawn) // (3 * (36 + 600 + 2 * 98 * 3) // 3))[-196:, :, :3]
            area = np.linalg.norm(np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0]), axis=1) / 2
            self.assertAlmostEqual(2 * math.pi, float(area.sum()), delta=0.01)
        self.scene.set_object_selection([], None)
        spots = SnapGeometry(self.scene, MeshDisplayCache()).spots["vertex"]
        self.assertIn((1.0, 1.0, 3.0), set(map(tuple, spots.tolist())))

    def _frame(self, holes=2):
        """A 10 x 6 rectangle with 2 x 2 holes, one of them drawn the other way round."""
        frame = self._shape(width=10.0, depth=6.0)
        for index in range(holes):
            spots = ((-1, -1), (1, -1), (1, 1), (-1, 1))
            hole = self._line(spots[::-1] if index % 2 else spots, name=f"Hole{index}")
            self._run("move_object", object_id=hole, delta=(3.0 * index - 2.0, 0.0, 0.0))
            self._run("attach_objects", target_id=frame, object_ids=[frame, hole])
        return frame

    def test_a_line_inside_another_becomes_a_hole(self):
        frame = self._frame()
        self.assertEqual([frame], list(self.scene.objects))
        for amount in (2.0, -2.0):
            for segments in (1, 2):
                mesh = self._raise(frame, amount, segments=segments)
                self.assertTrue(closed(mesh))
                self.assertAlmostEqual((60.0 - 8.0) * 2.0, size(mesh))
        self.assertIsNone(pick_scene(self.scene, *self._from_top(frame, (-2.0, 0.0))))
        self.assertEqual(frame, pick_scene(self.scene, *self._from_top(frame, (-4.0, 0.0))))
        island = self._shape("circle", radius=0.5)  # inside a hole it is solid again
        self._run("move_object", object_id=island, delta=(-2.0, 0.0, 0.0))
        self._raise(frame, 1.0)
        self._run("attach_objects", target_id=frame, object_ids=[island])
        mesh = self.scene.objects[frame].shown_mesh()
        self.assertTrue(closed(mesh))
        self.assertAlmostEqual(52.0 + math.pi / 4.0, size(mesh), delta=0.01)
        again = Scene.from_dict(json.loads(json.dumps(self.scene.to_dict())))
        self.assertEqual(mesh.to_dict(), again.objects[frame].shown_mesh().to_dict())

    def _from_top(self, item, spot):
        state = ViewportState(str(uuid.uuid4()), "top", "orthographic", distance=20.0)
        return state, 500, 400, *project_world_point(state, 500, 400, (*spot, 0.0))[0]

    def test_editing_a_line_with_holes(self):
        frame = self._frame()
        self._raise(frame, 1.0)
        spline = self.scene.objects[frame].spline
        self.assertEqual([[4, True]] * 3, spline["parts"])
        self._run("insert_spline_point", object_id=frame, segment=7, amount=0.5)  # the last side of the first hole
        self.assertEqual([[4, True], [5, True], [4, True]], self.scene.objects[frame].spline["parts"])
        self.assertAlmostEqual(52.0, size(self.scene.objects[frame].shown_mesh()))
        self._run("set_spline_point_type", object_id=frame, points=[4], type="smooth")
        self._run("set_spline_closed", object_id=frame, closed=False, points=[10])
        self.assertEqual([True, True, False], [part[1] for part in self.scene.objects[frame].spline["parts"]])
        self.assertFalse(self.scene.objects[frame].spline["closed"])
        with self.assertRaises(OperationError):
            self._run("insert_spline_point", object_id=frame, segment=12, amount=0.5)  # the end of an open line
        self._run("delete_spline_points", object_id=frame, points=[4, 5, 6, 7, 8])
        self.assertEqual([[4, True], [4, False]], self.scene.objects[frame].spline["parts"])
        self._run("delete_spline_points", object_id=frame, points=[4, 5, 6])
        self.assertNotIn("parts", self.scene.objects[frame].spline)
        self.assertAlmostEqual(60.0, size(self.scene.objects[frame].shown_mesh()))
        spots = SnapGeometry(self.scene, MeshDisplayCache()).spots["midpoint"]
        self.assertIn((0.0, -3.0, 0.0), set(map(tuple, spots.tolist())))

    def test_attaching_keeps_places_heights_and_can_be_undone(self):
        hole, frame = self._line(((0, 0), (1, 0), (1, 1), (0, 1)), name="Hole"), self._shape(width=8.0, depth=8.0)
        self._run("rotate_object", object_id=hole, delta_degrees=(0.0, 0.0, 30.0))
        self._raise(frame, 3.0)
        self._run("attach_objects", target_id=hole, object_ids=[frame])  # the other way round
        self.assertAlmostEqual(63.0 * 3.0, size(self.scene.objects[hole].shown_mesh()))
        np.testing.assert_allclose(object_bounds(self.scene, hole), ((-4, -4, 0), (4, 4, 3)), atol=1e-9)
        self.engine.undo()
        self.assertEqual({hole, frame}, set(self.scene.objects))
        self._run("attach_objects", target_id=frame, object_ids=[hole])
        self._run("separate_pieces", object_id=frame)
        sizes = sorted(size(obj.shown_mesh()) for obj in self.scene.objects.values())
        np.testing.assert_allclose(sizes, (3.0, 192.0))
        box = self._run("create_box", name="B", dimensions=(1, 1, 1)).created_object_ids[0]
        flat = self._line(L_FORM)
        for target, source in ((box, flat), (flat, box)):
            with self.assertRaises(OperationError):
                self._run("attach_objects", target_id=target, object_ids=[source])
        across = self._shape(width=2.0, depth=20.0)
        self._run("attach_objects", target_id=flat, object_ids=[across])  # outlines that cross
        self.assertEqual(10, len(self._raise(flat).faces))

    def test_random_holes_always_close(self):
        chance = random.Random(7)

        def ring(x, y, radius, count):
            turns = sorted(chance.uniform(0.0, 2 * math.pi) for _corner in range(count))
            return [(x + radius * chance.uniform(0.5, 1.0) * math.cos(turn),
                     y + radius * chance.uniform(0.5, 1.0) * math.sin(turn), 0.0) for turn in turns]

        def area(spots):
            return abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(spots, spots[1:] + spots[:1]))) / 2.0
        checked = 0
        while checked < 60:
            outer = [(10.0 * math.cos(index / 12 * math.pi), 10.0 * math.sin(index / 12 * math.pi), 0.0)
                     for index in range(24)]
            rings = [outer] + [ring(3.0 * x, 3.0 * y, 1.4, chance.randint(3, 12))
                               for x in (-1, 0, 1) for y in (-1, 0, 1) if chance.random() < 0.6]
            if min(map(area, rings)) < 0.01 or any(_crosses([np.array(ring)[:, :2]]) for ring in rings):
                continue
            checked += 1
            wanted = area(outer) - sum(map(area, rings[1:]))
            chance.shuffle(rings)
            types = ["corner"] * sum(map(len, rings))
            mesh = extruded(tuple(spot for ring in rings for spot in ring for _part in range(3)),
                            record(types, parts=[[len(ring), True] for ring in rings]), DEFAULTS["extrude"])
            self.assertTrue(closed(mesh))
            self.assertAlmostEqual(wanted, size(mesh))

    def test_lathe_makes_round_models_facing_outward(self):
        for spots, volume_all in ((((0, 0), (2, 0), (2, 1), (0, 1)), 4 * math.pi),
                                  (((1, 0), (2, 0), (2, 1), (1, 1)), 3 * math.pi)):
            for order in (spots, spots[::-1]):
                for degrees in (360.0, 90.0):
                    item = self._line(order)
                    self._run("lathe_spline", object_id=item, degrees=degrees, segments=90, align="min",
                              axis=(0.0, 0.0, 0.0))
                    mesh = self.scene.objects[item].shown_mesh()
                    self.assertTrue(closed(mesh))
                    self.assertAlmostEqual(volume_all * degrees / 360.0, size(mesh), delta=0.02)
                    self.assertEqual(len(mesh.vertices), len({index for face in mesh.faces for index in face}))
        vase = self._line(((0, 0), (1, 0), (1.5, 1), (0.5, 2)), closed=False)  # half an outline
        self._run("lathe_spline", object_id=vase)
        mesh = self.scene.objects[vase].shown_mesh()
        self.assertEqual(16 * 3, len(mesh.faces))
        self.assertEqual(1, sum(1 for spot in mesh.vertices if spot[0] == spot[2] == 0.0))
        self.assertGreater(size(mesh), 0.0)
        self._run("lathe_spline", object_id=vase, flip=True)
        self.assertLess(size(self.scene.objects[vase].shown_mesh()), 0.0)

    def test_lathe_axis_choices_and_changes(self):
        item = self._line(((0, 0), (-1, 0), (-1.5, 1), (0, 2)), closed=False)
        self._run("lathe_spline", object_id=item)  # the axis goes where the line starts and ends
        axis = lambda: self.scene.objects[item].modifiers[0]["parameters"]["axis"]
        self.assertAlmostEqual(0.0, axis()[0])
        for align, place in (("min", -1.5), ("center", -0.75), ("max", 0.0)):
            self._run("lathe_spline", object_id=item, align=align)
            self.assertAlmostEqual(place, axis()[0])
            self.assertEqual(align == "center", crosses_axis(self.scene.objects[item]))
        self._run("lathe_spline", object_id=item, direction="x", segments=8)
        self.assertAlmostEqual(0.0, axis()[1])
        self._run("lathe_spline", object_id=item, degrees=180.0)
        self.assertEqual((8, 180.0), tuple(self.scene.objects[item].modifiers[0]["parameters"][key]
                                           for key in ("segments", "degrees")))
        self._raise(item)  # replaces it
        self.assertEqual(["extrude"], [part["type"] for part in self.scene.objects[item].modifiers])
        self._run("lathe_spline", object_id=item)
        self.assertEqual(["lathe"], [part["type"] for part in self.scene.objects[item].modifiers])
        for wrong in ({"degrees": 0.0}, {"segments": 2}, {"direction": "up"}, {"align": "top"}, {"flip": 3},
                      {"axis": (0.0, 1.0)}):
            with self.assertRaises(OperationError):
                self._run("lathe_spline", object_id=item, **wrong)
        straight = self._line(((0, 0), (0, 2)), closed=False)
        with self.assertRaisesRegex(OperationError, "on the axis"):
            self._run("lathe_spline", object_id=straight)
        box = self._run("create_box", name="B", dimensions=(1, 1, 1)).created_object_ids[0]
        with self.assertRaisesRegex(OperationError, "not a line"):
            self._run("lathe_spline", object_id=box)

    def test_lathe_survives_the_pivot_saving_and_holes(self):
        item = self._frame()
        self._run("lathe_spline", object_id=item, degrees=120.0, axis=(8.0, 0.0, 0.0))
        mesh = self.scene.objects[item].shown_mesh()
        self.assertTrue(closed(mesh))
        self.assertGreater(size(mesh), 0.0)
        self._run("rotate_object", object_id=item, delta_degrees=(30.0, 20.0, 10.0))
        self._run("scale_object", object_id=item, factors=(2.0, 2.0, 2.0))
        before = self._world(item)
        for action, value in (("move", (1.0, 2.0, 3.0)), ("rotate", (40.0, 0.0, 25.0)), ("center", None), ("reset", None)):
            self._run("set_pivot", object_id=item, action=action, value=value)
            np.testing.assert_allclose(self._world(item), before, atol=1e-8)
        again = Scene.from_dict(json.loads(json.dumps(self.scene.to_dict())))
        self.assertEqual(self.scene.objects[item].shown_mesh().to_dict(), again.objects[item].shown_mesh().to_dict())

    def test_convert_attach_and_refusals(self):
        item, other = self._line(L_FORM), self._line(L_FORM, name="M")
        self._raise(item)
        shown = self.scene.objects[item].shown_mesh()
        for operation, values in (("bevel_mesh", {"width": 0.1}), ("make_cloth", {})):
            with self.assertRaises((OperationError, KeyError)):
                self._run(operation, object_id=item, **values)
        self._run("convert_to_editable_poly", object_id=other)  # a flat closed line is filled, as in 3ds Max
        self.assertEqual(1, len(self.scene.objects[other].mesh.faces))
        self.engine.undo()
        self._run("convert_to_editable_poly", object_id=item)
        obj = self.scene.objects[item]
        self.assertEqual((None, [], None), (obj.spline, obj.modifiers, obj.shape))
        self.assertEqual(shown.to_dict(), obj.mesh.to_dict())
        self._run("bevel_faces", object_id=item, face_indices=[7], height=1.0, outline=0.0, separate=False)
        self.assertAlmostEqual(12.0, size(self.scene.objects[item].mesh))
        self.engine.undo()
        self.engine.undo()
        self.assertIsNotNone(self.scene.objects[item].spline)
        self._raise(other, 1.0)
        self._run("attach_objects", target_id=item, object_ids=[item, other])
        self.assertIsNone(self.scene.objects[item].spline)
        self.assertAlmostEqual(12.0, size(self.scene.objects[item].mesh))

    def test_export_and_live_mesh(self):
        item, flat = self._line(L_FORM), self._line(L_FORM, name="Flat")
        self._raise(item)
        with tempfile.TemporaryDirectory() as folder:
            for name, export in (("a.dae", export_collada), ("a.obj", export_obj), ("a.stl", export_stl)):
                target = Path(folder, name)
                export(target, self.scene, object_ids=(item, flat))
                self.assertGreater(target.stat().st_size, 400)
        self.scene.set_object_selection([item, flat], item)
        sent = build_snapshot(self.scene)
        self.assertEqual(1, len(sent["meshes"]))
        self.assertIsNotNone(self.scene.objects[item].spline)


@unittest.skipUnless(HAS_QT, "PySide6 is an optional desktop dependency")
class LineModelWindowTests(unittest.TestCase):
    _tests = test_splines.SplineWindowTests
    setUpClass = classmethod(_tests.setUpClass.__func__)
    setUp, tearDown, _drag, _view, _at, _hover, _click, _pull, _square, _paint, _right_click = (
        _tests.setUp, _tests.tearDown, _tests._drag, _tests._view, _tests._at, _tests._hover, _tests._click,
        _tests._pull, _tests._square, _tests._paint, _tests._right_click)

    def _flat_square(self):
        item = self._square()
        self.window.tool_row.points.click()  # stop editing its points
        return item

    def _amount(self, item):
        found = [part["parameters"]["amount"] for part in self.scene.objects[item].modifiers]
        return found[0] if found else 0.0

    def test_dragging_the_arrow_makes_and_changes_the_model(self):
        for view in ("perspective", "top", "front"):
            with self.subTest(view=view):
                self._view(view)
                item = self._flat_square()
                self.assertFalse(self.window.tool_row.pulls["raise"].isHidden())
                self.window.tool_row.pulls["raise"].click()
                tools, seen = self.window.drag_tools, []
                refresh = self.window._refresh_transform_preview
                self.window._refresh_transform_preview = lambda: (
                    seen.append(len(self.scene.objects[item].shown_mesh().faces)), refresh())
                steps = self.window.engine.generation
                for way in (-40, -30):
                    (what, spot, *_rest), = tools.handles(self.canvas)
                    self.assertEqual("amount", what)
                    before = self._amount(item)
                    self._paint()
                    self._drag(spot, (0, way))
                    self.assertGreater(self._amount(item), before + 0.05)
                    steps += 1
                    self.assertEqual(steps, self.window.engine.generation)  # one undo step each
                self.assertIn(6, seen)
                self.window._refresh_transform_preview = refresh
                high = self._amount(item)
                self._drag(tools.handles(self.canvas)[0][1], (0, 25))
                self.assertLess(self._amount(item), high)
                self._right_click()
                self.assertIsNone(tools.tool)
                self.window.engine.undo()
                self.window.engine.undo()
                self.window.engine.undo()
                self.assertEqual(0.0, self._amount(item))
                self.window.refresh_scene()
                self.window._run("delete_object", {"object_id": item})
        self.assertEqual([], self.errors)

    def test_grid_steps_escape_and_dragging_the_model_itself(self):
        from PySide6.QtCore import QPointF
        self._view("perspective")
        item = self._flat_square()
        tools = self.window.drag_tools
        self.window._run("extrude_spline", {"object_id": item, "amount": 1.0})
        tools.toggle("raise")
        spot = tools.handles(self.canvas)[0][1]
        self.assertTrue(tools.press(self.canvas, QPointF(*spot)))
        tools.move(QPointF(spot[0], spot[1] - 30))
        self.assertNotEqual(1.0, self._amount(item))
        self.assertIn("Extrude", tools.readout())
        tools.cancel()
        self.assertEqual(1.0, self._amount(item))
        self.window.snap_toggle.setChecked(True)
        self._drag(spot, (0, -33))
        step = self.window.snap_spacing.value()
        self.assertAlmostEqual(0.0, self._amount(item) / step - round(self._amount(item) / step))
        self.window.snap_toggle.setChecked(False)
        before = self._amount(item)
        self._drag(self._at((-1.0, -1.0, 0.4)), (0, -30))
        self.assertGreater(self._amount(item), before)
        self.scene.set_active(self.box.id)
        self.window.refresh_scene()
        self.assertIsNone(tools.tool)
        self.assertTrue(self.window.tool_row.pulls["raise"].isHidden())
        self.assertEqual([], self.errors)

    def _lathe(self, item):
        return next(part["parameters"] for part in self.scene.objects[item].modifiers if part["type"] == "lathe")

    def test_lathe_button_and_both_handles(self):
        from PySide6.QtCore import QPointF
        self._view("perspective")
        item = self._flat_square()
        row, tools = self.window.tool_row, self.window.drag_tools
        steps = self.window.engine.generation
        row.pulls["lathe"].click()
        self.assertEqual(("lathe", steps + 1), (tools.tool, self.window.engine.generation))
        self.assertAlmostEqual(-1.0, self._lathe(item)["axis"][0])
        self._paint()
        spots = {what: spot for what, spot, *_rest in tools.handles(self.canvas)}
        self.assertEqual({"axis", "degrees"}, set(spots))
        a, b = self._at((-1.0, 0.0, 0.0)), self._at((-2.0, 0.0, 0.0))
        self._drag(spots["axis"], (b[0] - a[0], b[1] - a[1]))
        self.assertAlmostEqual(-2.0, self._lathe(item)["axis"][0], delta=0.05)
        self.assertEqual(steps + 2, self.window.engine.generation)
        for travel in range(-400, 401, 50):  # all the way round and back never leaves 1 to 360
            spot = {what: spot for what, spot, *_rest in tools.handles(self.canvas)}["degrees"]
            tools.press(self.canvas, QPointF(*spot))
            tools.move(QPointF(spot[0] + travel, spot[1] + travel))
            self.assertTrue(1.0 <= self._lathe(item)["degrees"] <= 360.0)
            if travel == -400:
                self.assertIn("Degrees", tools.readout())
            tools.cancel()
        self.assertEqual(360.0, self._lathe(item)["degrees"])
        self.window._run("lathe_spline", {"object_id": item, "degrees": 90.0})
        spot = {what: spot for what, spot, *_rest in tools.handles(self.canvas)}["degrees"]
        self._drag(spot, (25, 25))
        self.assertNotEqual(90.0, self._lathe(item)["degrees"])
        self._right_click()
        self.assertIsNone(tools.tool)
        window = self.window
        window.modifier_stack.setCurrentIndex(0)
        window.modifier_lathe_segments.setValue(24)
        window.modifier_lathe_degrees.setValue(270.0)
        window.apply_modifier_parameters()
        self.assertEqual((24, 270.0), (self._lathe(item)["segments"], self._lathe(item)["degrees"]))
        window.modifier_lathe_buttons["align"]["max"].click()
        self.assertAlmostEqual(1.0, self._lathe(item)["axis"][0])
        window.modifier_lathe_buttons["align"]["center"].click()
        self.assertIn("runs across", window.line_panel.note.text())
        window.modifier_lathe_buttons["direction"]["x"].click()
        self.assertEqual([1.0, 0.0, 0.0], self._lathe(item)["direction"])
        self.assertTrue(window.modifier_form.isRowVisible(window.modifier_lathe_segments))
        self.assertFalse(window.modifier_form.isRowVisible(window.modifier_bevel_width))
        self.assertEqual([], self.errors)

    def test_attach_button_makes_a_hole(self):
        self._view("top")
        outer = self._flat_square()
        inner = self.window._run("create_shape", {"kind": "circle", "name": "Hole", "settings": {"radius": 0.4}})
        inner = inner.created_object_ids[0]
        self.scene.set_object_selection([outer], outer)
        self.window.refresh_scene()
        self.assertFalse(self.window.tool_row.attach.isHidden())
        self.window.tool_row.attach.click()
        self._click((0.4, 0.0, 0.0))
        self.assertNotIn(inner, self.scene.objects)
        self.window._leave_view_tools()
        self.window._run("extrude_spline", {"object_id": outer, "amount": 1.0})
        self.assertAlmostEqual(4.0 - math.pi * 0.16, size(self.scene.objects[outer].shown_mesh()), delta=0.01)
        self.window.tool_row.points.click()
        self._paint()
        self._pull((0.4, 0.0, 0.0), (0.7, 0.0, 0.0))
        self.assertLess(size(self.scene.objects[outer].shown_mesh()), 4.0 - math.pi * 0.16 - 0.05)
        self.assertEqual([[4, True], [4, True]], self.scene.objects[outer].spline["parts"])
        self.assertEqual([], self.errors)

    def test_points_can_still_be_dragged_and_modify_tab_works(self):
        self._view("top")
        item = self._flat_square()
        self.window._run("extrude_spline", {"object_id": item, "amount": 1.0})
        self.window.tool_row.points.click()
        before = size(self.scene.objects[item].shown_mesh())
        self._pull((-1, -1, 0), (-1.5, -1.5, 0))
        self.assertGreater(size(self.scene.objects[item].shown_mesh()), before)
        self.window.line_panel.extrude.click()  # also from the point level
        self.assertEqual(("object", "raise"), (self.scene.selection_mode, self.window.drag_tools.tool))
        self.window.drag_tools.set_tool(None)
        window = self.window
        window.modifier_stack.setCurrentIndex(0)
        window.modifier_extrude_amount.setValue(2.5)
        window.modifier_extrude_segments.setValue(4)
        window.modifier_cap_end.setChecked(False)
        window.apply_modifier_parameters()
        self.assertEqual(2.5, self._amount(item))
        self.assertEqual(4 * 4 + 1, len(self.scene.objects[item].shown_mesh().faces))
        window.modifier_enabled.setChecked(False)
        self.assertEqual([], self.scene.objects[item].shown_mesh().faces)
        self.assertTrue(window.line_panel.to_poly.isEnabled())  # a flat closed line converts to a filled shape
        window.modifier_enabled.setChecked(True)
        window.remove_modifier()
        self.assertEqual([], self.scene.objects[item].modifiers)
        window.modifier_type.setCurrentIndex(window.modifier_type.findData("extrude"))
        window.add_modifier()
        self.assertEqual(1.0, self._amount(item))
        self.assertEqual([], self.errors)
        window.set_edit_level("face")
        self.assertIn("Convert to Editable Poly", self.errors.pop())
        names = [action.text() for action in window.object_context_menu(item).actions()]
        self.assertIn("Convert to Editable Poly", names)
        window.line_panel.to_poly.click()
        window.set_edit_level("face")
        self.assertEqual("face", self.scene.selection_mode)
        self.assertEqual([], self.errors)


if __name__ == "__main__":
    unittest.main()
