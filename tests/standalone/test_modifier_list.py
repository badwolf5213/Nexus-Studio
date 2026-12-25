# SPDX-License-Identifier: GPL-2.0-or-later
"""The Modifier Stack: clicking through, renaming, copying, ordering and collapsing."""

import unittest
import uuid

from nexus_studio.operations import OperationEngine, OperationError
from nexus_studio.scene import Scene
from tests.standalone import test_line_models
from tests.standalone.test_cuts import HAS_QT

if HAS_QT:
    from PySide6.QtCore import QMimeData, QPointF, Qt
    from PySide6.QtGui import QDropEvent


def modifier(kind, name=None, **parameters):
    return {"id": str(uuid.uuid4()), "name": name or kind.title(), "type": kind, "enabled": True, "parameters": parameters}


def three():
    return [modifier("subdivision", levels=1), modifier("shell", thickness=0.1),
            modifier("mirror", axis="X", merge_distance=0.0)]


class CollapseTests(unittest.TestCase):
    def setUp(self):
        self.scene = Scene()
        self.engine = OperationEngine(self.scene)
        self.box = self.scene.add_box("b", (2, 2, 2))

    def test_collapse_to_keeps_the_model_and_the_later_ones(self):
        stack = three()
        self.scene.set_object_modifiers(self.box.id, stack)
        before = self.box.shown_mesh()
        result = self.engine.execute("collapse_modifiers", {"object_id": self.box.id, "modifier_id": stack[1]["id"]})
        obj = self.scene.objects[self.box.id]
        self.assertEqual((2, [stack[2]]), (result.details["collapsed"], obj.modifiers))
        self.assertEqual((before.vertices, before.faces), (obj.shown_mesh().vertices, obj.shown_mesh().faces))
        self.assertIsNone(obj.shape)
        self.engine.execute("collapse_modifiers", {"object_id": self.box.id})
        obj = self.scene.objects[self.box.id]
        self.assertEqual(([], before.vertices), (obj.modifiers, obj.mesh.vertices))
        self.engine.undo()
        self.engine.undo()
        self.assertEqual(stack, self.scene.objects[self.box.id].modifiers)
        self.assertEqual(8, len(self.scene.objects[self.box.id].mesh.vertices))

    def test_a_line_becomes_a_model(self):
        line = self.engine.execute("create_shape", {
            "kind": "rectangle", "name": "r", "settings": {"width": 2.0, "depth": 2.0}}).created_object_ids[0]
        with self.assertRaisesRegex(OperationError, "no modifiers"):
            self.engine.execute("collapse_modifiers", {"object_id": line})
        self.engine.execute("extrude_spline", {"object_id": line, "amount": 1.0})
        first = self.scene.objects[line].modifiers[0]
        self.scene.set_object_modifiers(line, [first, modifier("subdivision", levels=1)])
        before = self.scene.objects[line].shown_mesh()
        self.engine.execute("collapse_modifiers", {"object_id": line, "modifier_id": first["id"]})
        obj = self.scene.objects[line]
        self.assertEqual((None, ["subdivision"], 6), (obj.spline, [item["type"] for item in obj.modifiers],
                                                     len(obj.mesh.faces)))
        self.assertEqual(before.vertices, obj.shown_mesh().vertices)

    def test_refused(self):
        with self.assertRaisesRegex(OperationError, "no modifiers"):
            self.engine.execute("collapse_modifiers", {"object_id": self.box.id})
        self.scene.set_object_modifiers(self.box.id, three())
        with self.assertRaisesRegex(OperationError, "any more"):
            self.engine.execute("collapse_modifiers", {"object_id": self.box.id, "modifier_id": str(uuid.uuid4())})
        self.assertEqual(3, len(self.scene.objects[self.box.id].modifiers))


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class ModifierListTests(unittest.TestCase):
    _tests = test_line_models.LineModelWindowTests
    setUpClass = classmethod(_tests.setUpClass.__func__)
    tearDown = _tests.tearDown

    def setUp(self):
        self._tests.setUp(self)
        self.list, self.actions = self.window.modifier_stack, self.window.modifier_actions
        self.stack = three()
        self.scene.set_object_selection([self.box.id], self.box.id)
        self.window._run("set_object_modifiers", {"object_id": self.box.id, "modifiers": self.stack})

    def _rows(self):
        return [self.list.item(row).text() for row in range(self.list.count())]

    def _names(self):
        return [item["name"] for item in self.scene.objects[self.box.id].modifiers]

    def test_rows_and_clicking_through(self):
        self.assertEqual(["Mirror", "Shell", "Subdivision"], self._rows()[:3])
        self.assertIn(self._rows()[3], ("Box", "Editable Poly"))
        form = self.window.modifier_form
        for row, field in ((0, self.window.modifier_axis), (1, self.window.modifier_shell_thickness),
                           (2, self.window.modifier_subdivision_levels)):
            self.list.setCurrentRow(row)
            self.assertTrue(form.isRowVisible(field))
            self.assertEqual(self.stack[2 - row]["id"], self.list.currentData())
        self.list.setCurrentRow(3)
        self.assertIsNone(self.window._selected_modifier()[1])
        self.assertFalse(form.isRowVisible(self.window.modifier_axis))
        self.window.refresh_scene()
        self.assertEqual(3, self.list.currentRow())
        self.scene.set_object_selection([])
        self.window.refresh_scene()
        self.assertEqual(0, self.list.count())
        self.assertFalse(self.window.modifier_collapse.isEnabled())

    def test_check_box_and_name(self):
        steps = self.window.engine.generation
        self.list.item(1).setCheckState(Qt.CheckState.Unchecked)
        self.assertEqual([True, False, True], [item["enabled"] for item in self.scene.objects[self.box.id].modifiers])
        self.list.item(1).setText("Wall")
        self.assertEqual(["Subdivision", "Wall", "Mirror"], self._names())
        self.assertEqual(steps + 2, self.window.engine.generation)
        self.list.item(1).setText("  ")
        self.assertEqual(("Wall", steps + 2), (self.list.item(1).text(), self.window.engine.generation))
        self.assertEqual([], self.errors)

    def test_order(self):
        def drop(row, at):
            self.list.setCurrentRow(row)
            place = self.list.visualItemRect(self.list.item(at))
            event = QDropEvent(QPointF(place.center().x(), place.top() + 1), Qt.DropAction.MoveAction, QMimeData(),
                               Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
            self.list.dropEvent(event)
        self.list.resize(200, 200)
        drop(2, 0)
        self.assertEqual(["Shell", "Mirror", "Subdivision"], self._names())
        self.assertEqual("Subdivision", self.list.currentItem().text())
        drop(0, 3)  # in front of the object itself: the lowest place
        self.assertEqual(["Subdivision", "Shell", "Mirror"], self._names())
        steps = self.window.engine.generation
        drop(1, 1)
        self.assertEqual(steps, self.window.engine.generation)
        self.list.setCurrentRow(2)
        self.window.move_modifier(1)  # Up
        self.assertEqual(["Shell", "Subdivision", "Mirror"], self._names())
        self.assertEqual((1, "Subdivision"), (self.list.currentRow(), self.list.currentItem().text()))

    def test_menu(self):
        self.list.setCurrentRow(1)
        menu = {action.text(): action for action in self.actions.menu().actions() if action.text()}
        self.assertEqual(["Rename", "Turn Off", "Make a Copy", "Collapse To", "Collapse All", "Delete"], list(menu))
        self.actions.duplicate(self.stack[1]["id"])
        self.assertEqual(["Subdivision", "Shell", "Shell", "Mirror"], self._names())
        self.assertEqual(1, self.list.currentRow())  # the copy, right above the original
        self.window.remove_modifier()
        self.list.setCurrentRow(1)
        self.actions.collapse(self.list.currentData())
        self.assertEqual(["Mirror"], self._names())
        self.assertEqual("Editable Poly", self._rows()[-1])
        self.actions.collapse()
        self.assertEqual([], self._names())
        self.assertEqual([], self.errors)

    def test_a_refused_order_goes_back(self):
        line = self.window._run("create_shape", {"kind": "rectangle", "name": "r", "settings": {"width": 1.0, "depth": 1.0}})
        line = line.created_object_ids[0]
        self.window._run("extrude_spline", {"object_id": line, "amount": 1.0})
        self.scene.set_object_modifiers(line, [*self.scene.objects[line].modifiers, modifier("shell", thickness=0.1)])
        self.scene.set_object_selection([line], line)
        self.window.refresh_scene()
        self.list.setCurrentRow(1)
        self.window.move_modifier(1)
        self.assertEqual(1, len(self.errors))
        self.assertEqual(["Shell", "Extrude", "Rectangle"], self._rows())
