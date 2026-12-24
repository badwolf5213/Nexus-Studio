# SPDX-License-Identifier: GPL-2.0-or-later
"""Copying polygons, exact values for a selected part, and the right-click menu of every edit level."""

import importlib.util
import unittest
from unittest.mock import patch

import numpy as np

from nexus_studio.joining import used_points
from nexus_studio.operations import OperationEngine, OperationError
from nexus_studio.scene import Scene
from nexus_studio.viewport_render import _transform_point, object_world_matrix
from tests.standalone import test_part_editing

HAS_QT = importlib.util.find_spec("PySide6") is not None


class CopyFacesTests(unittest.TestCase):
    def setUp(self):
        self.scene = Scene()
        self.box = self.scene.add_box("Box", (2, 2, 2))
        self.engine = OperationEngine(self.scene)
        self.points = used_points(self.box.mesh, [1])
        self.raised = [tuple(np.add(self.box.mesh.vertices[index], (0, 0, 5))) for index in self.points]

    def _copy(self, **extra):
        return self.engine.execute("detach_faces", {
            "object_id": self.box.id, "face_indices": [1], "keep_original": True, "vertex_indices": self.points,
            "positions": self.raised, **extra})

    def test_copy_becomes_an_object_or_a_loose_piece(self):
        before = list(self.box.mesh.vertices), list(self.box.mesh.faces)
        made = self.scene.objects[self._copy(name="Lid").created_object_ids[0]]
        self.assertEqual(("Lid", self.raised, 1), (made.name, made.mesh.vertices, len(made.mesh.faces)))
        box = self.scene.objects[self.box.id]
        self.assertEqual(before, (box.mesh.vertices, box.mesh.faces))
        self.assertTrue(self.engine.undo())
        self.assertEqual([self.box.id], list(self.scene.objects))
        self._copy(to_element=True)
        box = self.scene.objects[self.box.id]
        self.assertEqual((len(before[0]) + 4, 7), (len(box.mesh.vertices), len(box.mesh.faces)))
        self.assertEqual(before[0] + self.raised, box.mesh.vertices)
        self.assertEqual([6], list(self.scene.selected_face_indices))

    def test_wrong_places_change_nothing(self):
        for extra in ({"positions": self.raised[:-1]}, {"vertex_indices": [0, 1, 2, 99]},
                      {"positions": [(0, 0, float("nan"))] * 4}):
            with self.subTest(extra), self.assertRaises(OperationError):
                self._copy(**extra)
        self.assertEqual(1, len(self.scene.objects))


@unittest.skipUnless(HAS_QT, "PySide6 is an optional desktop dependency")
class PartToolsWindowTests(unittest.TestCase):
    setUpClass = classmethod(test_part_editing.PartEditingWindowTests.setUpClass.__func__)
    setUp = test_part_editing.PartEditingWindowTests.setUp
    tearDown = test_part_editing.PartEditingWindowTests.tearDown
    _drag = test_part_editing.PartEditingWindowTests._drag
    _select_top = test_part_editing.PartEditingWindowTests._select_top

    def _world(self, obj):
        matrix = object_world_matrix(self.scene, obj.id)
        return np.array([_transform_point(matrix, point) for point in obj.mesh.vertices])

    def _pull(self, answer, modifiers=None, release=True):
        _center, axes = self.window._transform_gizmo(self.canvas)
        with patch.object(self.window.part_tools, "_ask", return_value=answer) as ask:
            self._drag(axes[2][0], (0, -40), release, modifiers)
            self.app.processEvents()
        return 40 * self.canvas.state.distance / 400, ask

    # -- copying ---------------------------------------------------------------

    def test_shift_drag_copies_polygons_into_a_new_object(self):
        from PySide6.QtCore import Qt
        self.window._set_transform_tool("move")
        above = self._select_top("face")
        before, places = list(self.box.mesh.vertices), self._world(self.box)[above]
        rise, ask = self._pull((True, "Lid"), Qt.KeyboardModifier.ShiftModifier)
        ask.assert_called_once()
        self.assertEqual(before, self.scene.objects[self.box.id].mesh.vertices)
        made = self.scene.objects[self.scene.active_object_id]
        self.assertEqual(("Lid", "object", 2), (made.name, self.scene.selection_mode, len(self.scene.objects)))
        np.testing.assert_allclose(sorted(self._world(made).tolist()), sorted((places + (0, 0, rise)).tolist()), atol=1e-9)
        self.assertTrue(self.window.engine.undo())
        self.assertEqual([self.box.id], list(self.scene.objects))
        self.assertEqual([], self.errors)

    def test_copy_button_makes_a_loose_piece_and_switches_itself_off(self):
        row = self.window.tool_row
        self._select_top("vertex")
        self.assertTrue(row.copy.isHidden())
        self._select_top("face")
        self.assertFalse(row.copy.isHidden())
        row.copy.click()
        self.assertTrue(row.copy.isChecked())
        rise, _ask = self._pull((False, ""))
        self.assertFalse(row.copy.isChecked())
        box = self.scene.objects[self.box.id]
        self.assertEqual((1, 12, 7), (len(self.scene.objects), len(box.mesh.vertices), len(box.mesh.faces)))
        self.assertAlmostEqual(self.top + rise, box.mesh.vertices[-1][2])
        self.assertEqual(("face", [6]), (self.scene.selection_mode, list(self.scene.selected_face_indices)))
        self._pull(None)  # without Copy the same handle just moves the piece
        self.assertEqual(7, len(self.scene.objects[self.box.id].mesh.faces))

    def test_preview_escape_and_cancel_leave_everything_as_it_was(self):
        from PySide6.QtCore import Qt
        shift = Qt.KeyboardModifier.ShiftModifier
        self._select_top("face")
        before = list(self.box.mesh.vertices)
        origin = self.window._gizmo_origin(self.box.id)
        rise, _ask = self._pull(None, shift, release=False)
        self.assertEqual(2, len(self.scene.objects))  # the box and the copy in the air
        self.assertEqual(before, self.box.mesh.vertices)
        self.assertAlmostEqual(origin[2] + rise, self.window._gizmo_origin(self.box.id)[2])
        self.window._cancel_transform_drag(self.canvas)
        self.assertEqual([self.box.id], list(self.scene.objects))
        _rise, ask = self._pull(None, shift)
        ask.assert_called_once()
        self.assertEqual([self.box.id], list(self.scene.objects))
        self.assertEqual(before, self.scene.objects[self.box.id].mesh.vertices)
        self.assertFalse(self.window.engine.undo())

    def test_the_question_after_copying(self):
        from PySide6.QtWidgets import QCheckBox, QDialog, QLineEdit

        def answer(inside, code):
            def exec_(dialog):
                dialog.findChild(QCheckBox).setChecked(inside)
                self.assertEqual(not inside, dialog.findChild(QLineEdit).isEnabled())
                return code
            with patch.object(QDialog, "exec", exec_):
                return self.window.part_tools._ask("Lid")

        self.assertEqual((True, "Lid"), answer(False, QDialog.DialogCode.Accepted))
        self.assertEqual((False, "Lid"), answer(True, QDialog.DialogCode.Accepted))
        self.assertIsNone(answer(False, QDialog.DialogCode.Rejected))

    def test_soft_selection_does_not_bend_the_copy(self):
        from PySide6.QtCore import Qt
        self.window.soft_falloff.setValue(5.0)
        self.window.soft_enabled.setChecked(True)
        self._select_top("face")
        self._pull((True, ""), Qt.KeyboardModifier.ShiftModifier)
        self.assertEqual(4, len(self.scene.objects[self.scene.active_object_id].mesh.vertices))
        self.assertEqual([], self.errors)

    def test_points_are_moved_and_not_copied(self):
        from PySide6.QtCore import Qt
        self._select_top("vertex")
        self._pull((True, ""), Qt.KeyboardModifier.ShiftModifier)
        self.assertEqual(1, len(self.scene.objects))
        self.assertGreater(max(point[2] for point in self.scene.objects[self.box.id].mesh.vertices), self.top)

    def test_rigged_models_say_why_they_cannot_be_copied(self):
        from PySide6.QtCore import Qt
        rig = self.scene.create_skeleton("Rig")
        self.scene.bind_mesh(self.box.id, rig.id)
        self._select_top("face")
        _rise, ask = self._pull((True, ""), Qt.KeyboardModifier.ShiftModifier)
        ask.assert_not_called()
        self.assertIn("skeleton", self.window.statusBar().currentMessage())
        self.assertIsNone(self.window._move_drag)
        self.assertTrue(self.window.part_tools.can_copy())  # still selected

    # -- exact values ----------------------------------------------------------

    def _type(self, what, axis, value):
        self.window.tool_row.part_panel.refresh()
        self.window.tool_row.part_panel.fields[what, axis].setValue(value)
        return self._world(self.scene.objects[self.box.id])

    def test_typed_numbers_place_move_turn_and_size_the_selection(self):
        panel = self.window.tool_row.part_panel
        above = self._select_top("face")  # the box is 4 x 2 x 2 in the world, with its middle at X 1
        below = [index for index in range(8) if index not in above]
        still = self._world(self.box)[below]
        points = self._type("position", 2, 3.0)
        np.testing.assert_allclose(points[above][:, 2], 3.0)
        points = self._type("move", 0, 0.5)
        self.assertAlmostEqual(1.5, points[above][:, 0].mean())
        self.assertEqual(0.0, panel.fields["move", 0].value())
        self.assertAlmostEqual(1.5, panel.fields["position", 0].value())
        self.assertAlmostEqual(4.0, panel.fields["size", 0].value())
        points = self._type("size", 0, 1.0)
        np.testing.assert_allclose((points[above][:, 0].min(), points[above][:, 0].max()), (1.0, 2.0))
        points = self._type("scale", 1, 50.0)
        self.assertAlmostEqual(1.0, np.ptp(points[above][:, 1]))
        self.assertEqual(100.0, panel.fields["scale", 1].value())
        points = self._type("scale", 3, 300.0)
        np.testing.assert_allclose(np.ptp(points[above], axis=0), (3.0, 3.0, 0.0), atol=1e-9)
        points = self._type("turn", 0, 90.0)
        np.testing.assert_allclose(np.ptp(points[above], axis=0), (3.0, 0.0, 3.0), atol=1e-9)
        self.assertEqual(0.0, panel.fields["turn", 0].value())
        np.testing.assert_allclose(points[below], still)
        for _step in range(6):
            self.assertTrue(self.window.engine.undo())  # one step for every number
        self.assertFalse(self.window.engine.undo())
        self.assertEqual([], self.errors)

    def test_values_follow_units_axes_and_the_selection(self):
        panel, row = self.window.tool_row.part_panel, self.window.tool_row
        self.assertTrue(row.part_exact.isHidden())
        self.window.set_edit_level("face")
        self.assertFalse(row.part_exact.isHidden())
        self.assertFalse(row.part_exact.isEnabled())
        panel.refresh()
        self.assertFalse(panel.fields["position", 0].isEnabled())
        self._select_top("face")
        self.assertTrue(row.part_exact.isEnabled())
        panel.refresh()
        self.assertFalse(panel.fields["size", 2].isEnabled())  # a flat polygon has no height
        self.window.units_combo.setCurrentIndex(self.window.units_combo.findData("cm"))
        self.assertEqual("cm", self.window.display_unit)
        panel.refresh()
        self.assertAlmostEqual(400.0, panel.fields["size", 0].value())
        self.assertAlmostEqual(2.0, self._type("position", 0, 200.0)[:, 0][self._select_top("face")].mean())
        self.box = self.scene.objects[self.box.id]
        self.box.rotation_degrees = (0.0, 0.0, 90.0)
        self.window.refresh_scene()
        panel.refresh()
        self.assertAlmostEqual(400.0, panel.fields["size", 0].value())
        self.window.axis_tools.choose("world")
        panel.refresh()
        self.assertAlmostEqual(400.0, panel.fields["size", 1].value())
        self.assertIn("World", panel.note.text())

    def test_points_of_a_line_take_exact_values(self):
        line = self.window._run("create_spline", {"name": "Line", "points": [
            (spot, "corner", spot, spot) for spot in ((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (1.0, 1.0, 0.0))]})
        item = line.created_object_ids[0]
        self.scene.set_component_selection(item, "vertex", [3])
        self.window.refresh_scene()
        row = self.window.tool_row
        self.assertFalse(row.part_exact.isHidden())
        self.assertLessEqual(row.minimumSizeHint().width(), row.fontMetrics().horizontalAdvance("n" * 130))
        self.assertTrue(self.window.part_tools.change("position", 0, 2.5))
        self.assertAlmostEqual(2.5, self.scene.objects[item].mesh.vertices[3][0])
        self.assertEqual([], self.errors)

    # -- right-click menu ------------------------------------------------------

    def _menu(self):
        from PySide6.QtWidgets import QMenu
        menu = self.window.part_tools.fill_menu(QMenu(self.window))
        found = {}
        for action in menu.actions():
            if action.menu():
                found.update({f"{action.text()}/{item.text()}": item for item in action.menu().actions()})
            elif action.text():
                found[action.text()] = action
        self.kept = menu
        return found

    def test_every_level_has_its_own_tools(self):
        wanted = {"vertex": {"Connect", "Target Weld", "Delete Points", "Relax"},
                  "edge": {"Chamfer", "Connect", "Bridge", "Cap Hole", "Select/Ring"},
                  "face": {"Extrude", "Inset", "Bevel", "Copy", "Detach…", "Flip", "Delete Polygons"}}
        for level, names in wanted.items():
            with self.subTest(level):
                self._select_top(level)
                menu = self._menu()
                self.assertLessEqual(names | {"Exact Values…", "Collapse", "Select/Grow"}, set(menu))
                self.assertTrue(all(menu[name].isEnabled() for name in names))
                self.assertTrue(menu["Edit Level/" + {"vertex": "Vertex", "edge": "Edge", "face": "Polygon"}[level]].isChecked())
                self.scene.set_component_selection(self.box.id, level, [])
                menu = self._menu()
                self.assertFalse(menu["Collapse"].isEnabled())
                self.assertFalse(menu["Exact Values…"].isEnabled())
        self.window.set_edit_level("element")
        self.assertTrue(self._menu()["Edit Level/Element"].isChecked())

    def test_menu_entries_do_their_work(self):
        self._select_top("face")
        self._menu()["Extrude"].trigger()
        self.assertEqual("extrude", self.window.drag_tools.tool)
        self.window.drag_tools.set_tool(None)
        self._menu()["Copy"].trigger()
        self.assertTrue(self.window._copy_next)
        self._menu()["Edit Level/Border"].trigger()
        self.assertEqual(("edge", "border", False),
                         (self.scene.selection_mode, self.window._whole_part, self.window._copy_next))
        self._select_top("face")
        self._menu()["Delete Polygons"].trigger()
        self.assertEqual(5, len(self.scene.objects[self.box.id].mesh.faces))
        self._menu()["Stop Editing Polygons"].trigger()
        self.assertEqual("object", self.scene.selection_mode)
        self.assertEqual([], self.errors)

    def test_right_click_keeps_the_selection_while_editing(self):
        from PySide6.QtCore import QPoint
        self._select_top("face")
        chosen = list(self.scene.selected_face_indices)
        with patch.object(self.window.part_tools, "fill_menu") as parts, \
                patch.object(self.window, "object_context_menu") as whole:
            self.window.show_viewport_context_menu(self.canvas, QPoint(5, 5))
            parts.return_value.exec.assert_called_once()
            whole.assert_not_called()
        self.assertEqual(("face", chosen), (self.scene.selection_mode, list(self.scene.selected_face_indices)))

    def test_the_row_stays_short(self):
        row = self.window.tool_row
        room = row.fontMetrics().horizontalAdvance("n" * 130)
        for level in ("vertex", "edge", "face"):
            self._select_top(level)
            self.assertLessEqual(row.minimumSizeHint().width(), room, level)


if __name__ == "__main__":
    unittest.main()
