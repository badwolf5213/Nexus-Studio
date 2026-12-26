# SPDX-License-Identifier: GPL-2.0-or-later
"""Deleting many objects at once, and a mouse that selects again after drawing."""

import importlib.util
import unittest
from unittest.mock import patch

import numpy as np

from nexus_studio.operations import OperationError
from nexus_studio.viewport_render import object_world_matrix
from tests.standalone import test_shape_drawing

HAS_QT = importlib.util.find_spec("PySide6") is not None


@unittest.skipUnless(HAS_QT, "PySide6 is an optional desktop dependency")
class DeletingTests(unittest.TestCase):
    _t = test_shape_drawing.ShapeDrawingTests
    setUpClass = _t.__dict__["setUpClass"]
    setUp, tearDown, _drag = _t.setUp, _t.tearDown, _t._drag
    _view, _at, _hover, _draw, _new, _button = _t._view, _t._at, _t._hover, _t._draw, _t._new, _t._button

    def _key(self, key):
        from PySide6.QtCore import QEvent, Qt
        from PySide6.QtGui import QKeyEvent
        self.canvas.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier))

    def _boxes(self, count):
        return [self.window._run("create_shape", {"kind": "box", "name": f"B{index}", "settings": {}, "position": (3.0 * index, 0, 0)}
                                 ).created_object_ids[0] for index in range(count)]

    def _select(self, *ids):
        self.scene.set_object_selection(list(ids), ids[-1] if ids else None)
        self.window.refresh_scene()

    def test_draw_six_rubber_band_and_delete_them_with_one_key(self):
        from PySide6.QtCore import Qt
        self._view("top")
        self.canvas.state.distance = 14.0
        start = set(self.scene.objects)
        self._select(*start)
        self.window.delete_selection()
        for x in (-3, 0, 3):
            for y in (-2, 1):
                self._button("Box")
                self._draw((x, y, 0), (x + 1, y + 1, 0), (0, -40))
                self.assertFalse(self.window.shape_drawing.active)
        self.assertEqual(6, len(self.scene.objects))
        a, b = self._at((-4, -3, 0)), self._at((5, 3, 0))
        with patch("nexus_studio.qt_app.QMessageBox.question") as asked:
            self._drag(a, (b[0] - a[0], b[1] - a[1]))
            self.assertEqual((6, 6), (len(self.scene.objects), len(self.scene.selected_object_ids)))
            self._key(Qt.Key.Key_Delete)
            self.assertFalse(self.scene.objects)
            self._key(Qt.Key.Key_Delete)  # nothing left: only a hint
        asked.assert_not_called()
        self.window.undo()
        self.assertEqual(6, len(self.scene.objects))
        self.assertEqual([], self.errors)

    def test_nothing_is_selected_afterwards(self):
        from PySide6.QtCore import Qt
        self._view("top")
        one, two, three = self._boxes(3)
        self._select(one)
        self._key(Qt.Key.Key_Delete)
        self._key(Qt.Key.Key_Delete)
        self.assertNotIn(one, self.scene.objects)
        self.assertTrue({two, three} <= set(self.scene.objects))
        self.assertEqual([], self.scene.selected_object_ids)

    def test_linked_objects_stay_where_they_are(self):
        parent, child, grandchild = self._boxes(3)
        self.scene.set_parent(child, parent, keep_world=True)
        self.scene.set_parent(grandchild, child, keep_world=True)
        before = np.array(object_world_matrix(self.scene, child))
        self.window._run("delete_objects", {"object_ids": [parent]})
        np.testing.assert_allclose(before, object_world_matrix(self.scene, child), atol=1e-9)
        self.assertIsNone(self.scene.objects[child].parent_id)
        self.window._run("delete_objects", {"object_ids": [child, grandchild]})
        self.assertFalse({child, grandchild} & set(self.scene.objects))
        self.assertEqual([], self.errors)

    def test_groups_go_whole_and_frozen_or_protected_ones_refuse(self):
        one, two, three, four = self._boxes(4)
        head = self.window._run("group_objects", {"object_ids": [one, two]}).created_object_ids[0]
        self.window._run("delete_objects", {"object_ids": [head, three]})
        self.assertFalse({one, two, head, three} & set(self.scene.objects))
        self.window._run("set_objects_frozen", {"object_ids": [four], "frozen": True})
        before = self.scene.to_dict()
        for ids in ([four], [], "x", ["gone"]):
            with self.assertRaises(OperationError):
                self.window.engine.execute("delete_objects", {"object_ids": ids})
        self.assertEqual(before, self.scene.to_dict())

    def test_delete_all_asks_once_and_keeps_frozen_ones(self):
        from PySide6.QtWidgets import QMessageBox
        one, two, three = self._boxes(3)
        self.window._run("set_objects_hidden", {"object_ids": [two], "hidden": True})
        self.window._run("set_objects_frozen", {"object_ids": [three], "frozen": True})
        total = len(self.scene.objects)
        with patch("nexus_studio.qt_app.QMessageBox.question", return_value=QMessageBox.StandardButton.No) as asked:
            self.window.delete_all_objects()
            self.assertEqual(total, len(self.scene.objects))
            asked.return_value = QMessageBox.StandardButton.Yes
            self.window.delete_all_objects()
        self.assertEqual(2, asked.call_count)
        self.assertIn("1 of them is hidden", asked.call_args.args[2])
        self.assertEqual([three], list(self.scene.objects))
        self.window.undo()
        self.assertEqual(total, len(self.scene.objects))

    def test_menu_has_one_selection_and_all(self):
        ids = self._boxes(3)
        self._select(*ids)
        actions = {action.text(): action for action in self.window.object_context_menu(ids[0]).actions()}
        self.assertTrue({"Delete Object", "Delete Selection (3 objects)", "Delete All Objects…"} <= set(actions))
        total = len(self.scene.objects)
        actions["Delete Object"].trigger()
        self.assertEqual(total - 1, len(self.scene.objects))
        self._select(*ids[1:])
        self.window.delete_selected_objects()
        self.assertEqual(total - 3, len(self.scene.objects))

    def test_the_key_works_on_parts_and_never_on_the_whole_object(self):
        from PySide6.QtCore import Qt
        self._view("top")
        for level, chosen, left in (("face", [0], 5), ("vertex", [0], 3), ("edge", [(0, 1)], 4)):
            item = self._boxes(1)[0]
            self.window.set_edit_level(level)
            self._key(Qt.Key.Key_Delete)  # nothing chosen
            self.assertEqual(6, len(self.scene.objects[item].mesh.faces))
            if level == "edge":
                face = self.scene.objects[item].mesh.faces[0]
                chosen = [tuple(sorted(face[:2]))]
            self.scene.set_component_selection(item, level, chosen)
            self._key(Qt.Key.Key_Delete)
            self.assertEqual(left, len(self.scene.objects[item].mesh.faces), level)
            self.window.set_edit_level("object")
        self.assertEqual([], self.errors)


if __name__ == "__main__":
    unittest.main()
