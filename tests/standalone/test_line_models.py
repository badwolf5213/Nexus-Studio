# SPDX-License-Identifier: GPL-2.0-or-later
"""Extrude for lines: the models it makes, and dragging the height in a view."""

import importlib.util
import json
import math
from pathlib import Path
import tempfile
import unittest
import uuid

import numpy as np

from nexus_studio.collada_export import export_collada
from nexus_studio.gpu_viewport import MeshDisplayCache, build_mesh_geometry
from nexus_studio.live_mesh import build_snapshot
from nexus_studio.obj_io import export_obj
from nexus_studio.operations import OperationEngine, OperationError
from nexus_studio.scene import Scene
from nexus_studio.smoothing import mesh_corner_normals
from nexus_studio.soft_selection import world_points
from nexus_studio.snapping import SnapGeometry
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

    def test_convert_attach_and_refusals(self):
        item, other = self._line(L_FORM), self._line(L_FORM, name="M")
        self._raise(item)
        shown = self.scene.objects[item].shown_mesh()
        for operation, values in (("bevel_mesh", {"width": 0.1}), ("make_cloth", {})):
            with self.assertRaises((OperationError, KeyError)):
                self._run(operation, object_id=item, **values)
        with self.assertRaisesRegex(OperationError, "Use Extrude"):
            self._run("convert_to_editable_poly", object_id=other)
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
        self.assertFalse(window.line_panel.to_poly.isEnabled())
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
