# SPDX-License-Identifier: GPL-2.0-or-later
"""The column on the right: its tabs, its pages, and which boxes the Modify page shows."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtCore import QSettings, Qt
    from PySide6.QtWidgets import QApplication, QPushButton, QTabWidget
    from nexus_studio.qt_app import NexusMainWindow
except (ImportError, RuntimeError) as exc:
    raise unittest.SkipTest(str(exc))


class CommandColumnTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.settings = QSettings(str(Path(self.folder.name) / "column.ini"), QSettings.Format.IniFormat)
        self.window, self.errors = self._open(), []
        self.window.report_error = self.errors.append

    def tearDown(self):
        self.window.close()
        self.app.processEvents()
        self.folder.cleanup()

    def _open(self):
        with patch("nexus_studio.qt_app.QSettings", return_value=self.settings):
            window = NexusMainWindow()
        window._confirm_discard = lambda: True
        return window

    def _box(self):
        self.window._run("create_box", {"name": "Crate", "dimensions": (1.0, 1.0, 1.0)})
        return self.window.active_object()

    def _shown(self):
        return {name for name, box in self.window.modify_boxes.boxes.items() if not box.isHidden()}

    def _page(self, name):
        tabs = self.window.command_tabs
        return next(tabs.widget(index) for index in range(tabs.count()) if tabs.tabText(index) == name)

    def test_three_tabs_at_the_bottom_and_icons_at_the_top(self):
        window = self.window
        self.assertEqual({window.nexus_dock, window.alice_dock}, set(window.tabifiedDockWidgets(window.command_dock)))
        self.assertEqual(QTabWidget.TabPosition.South, window.tabPosition(Qt.DockWidgetArea.RightDockWidgetArea))
        tabs = window.command_tabs
        for index in range(tabs.count()):
            self.assertFalse(tabs.tabIcon(index).isNull())
            self.assertTrue(tabs.tabToolTip(index).startswith(tabs.tabText(index)))
        self.assertLessEqual(tabs.tabBar().sizeHint().width(), 220)  # the narrowest column
        window.show()
        window.show_nexus_tab()
        self.app.processEvents()
        self.assertTrue(window.nexus_in_front and window.nexus_scroll.isVisible())
        self._box()
        window.set_edit_level("vertex")  # brings the Modify page back
        self.app.processEvents()
        self.assertFalse(window.nexus_in_front)
        self.assertTrue(window.modify_scroll.isVisible())
        tabs.grab()

    def test_special_features_are_in_nexus_and_avatar_keeps_its_tab(self):
        sections = self.window._command_sections()
        self.assertEqual(["Live Mesh", "Main Prim", "LOD and Physics", "Cloth"], [key[6:] for key in sections if key.startswith("Nexus/")])
        self.assertEqual(11, len([key for key in sections if key.startswith("Avatar/")]))
        self.assertTrue(self.window.nexus_scroll.isAncestorOf(self.window.live_mesh_start_button))

    def test_a_layout_saved_before_the_nexus_tab_still_opens(self):
        window = self.window
        window.removeDockWidget(window.nexus_dock)
        window.command_tabs.setCurrentIndex(0)
        window._save_application_session()
        self.settings.remove("standalone/has_nexus_tab")
        self.settings.setValue("standalone/command_tab", 6)  # Avatar, before Display was added
        window._save_application_session = lambda: None
        other = self._open()
        try:
            other.show()
            self.app.processEvents()
            self.assertEqual({other.nexus_dock, other.alice_dock}, set(other.tabifiedDockWidgets(other.command_dock)))
            self.assertFalse(other.nexus_dock.isHidden() and not other.tabifiedDockWidgets(other.nexus_dock))
            self.assertEqual("Avatar", other.command_tabs.tabText(other.command_tabs.currentIndex()))
        finally:
            other.close()

    def test_modify_shows_only_what_fits_the_selection(self):
        window = self.window
        self.assertEqual(set(), self._shown())
        self.assertFalse(window.modify_boxes.note.isHidden() or window.modifier_type.isEnabled())
        self._box()
        self.assertEqual({"shape", "selection", "geometry", "smoothing", "transform", "object"}, self._shown())
        part, buttons = window.modify_boxes.boxes["part"], window.poly_panel.actions
        for level, title, there, away in (("vertex", "Edit Vertices", "weld", "extrude"), ("edge", "Edit Edges", "chamfer", "delete"),
                                          ("border", "Edit Borders", "cap", "extrude"), ("face", "Edit Polygons", "extrude", "chamfer"),
                                          ("element", "Edit Elements", "flip", "chamfer")):
            window.set_edit_level(level)
            self.assertEqual(title, part.toggle.text())
            self.assertTrue({"selection", "soft", "part", "geometry"} <= self._shown())
            self.assertNotIn("transform", self._shown())
            self.assertFalse(buttons[there][0].isHidden())
            self.assertTrue(buttons[away][0].isHidden())
            self.assertEqual([level], [name for name, made in window.level_buttons.items() if made.isChecked()])
        window.set_edit_level("object")
        self.assertNotIn("part", self._shown())
        self.assertIn("Modify/Edit Part", window._command_sections())  # its saved name does not change with the level
        self.assertEqual([], self.errors)

    def test_line_shows_the_line_box(self):
        self.window._run("create_spline", {"name": "Line", "points": [
            [(x, 0.0, 0.0), "corner", (x, 0.0, 0.0), (x, 0.0, 0.0)] for x in (0.0, 1.0)]})
        self.assertIsNotNone(self.window.active_object().spline)
        self.assertEqual({"line", "transform", "object"}, self._shown())
        self.assertEqual([], self.errors)

    def test_choosing_in_the_modifier_list_adds_it(self):
        window, obj = self.window, self._box()
        chosen = window.modifier_type.findData("shell")
        window.modifier_type.setCurrentIndex(chosen)
        window.modifier_type.activated.emit(chosen)
        self.assertEqual(["shell"], [item["type"] for item in window.scene.objects[obj.id].modifiers])
        self.assertEqual("Modifier List", window.modifier_type.currentText())
        self.assertIn("modifier", self._shown())
        window.modifier_type.activated.emit(0)  # the title of the list does nothing
        self.assertEqual(1, len(window.scene.objects[obj.id].modifiers))
        window.modifier_stack.setCurrentRow(1)  # the box itself
        self.assertNotIn("modifier", self._shown())
        window.undo()
        self.assertEqual([], window.scene.objects[obj.id].modifiers)
        self.assertEqual([], self.errors)

    def test_typing_a_name_renames_once(self):
        window, obj = self.window, self._box()
        window.object_name.editingFinished.emit()
        steps = window.engine.generation
        window.object_name.setText("Chest")
        window.object_name.setModified(True)
        window.object_name.editingFinished.emit()
        window.object_name.editingFinished.emit()
        self.assertEqual(("Chest", steps + 1), (window.scene.objects[obj.id].name, window.engine.generation))
        window.object_name.setText("  ")
        window.object_name.setModified(True)
        window.object_name.editingFinished.emit()
        self.assertEqual("Chest", window.object_name.text())
        self.assertEqual([], self.errors)

    def test_create_page_has_kinds_and_makes_exact_sizes(self):
        window, types = self.window, self.window.object_types
        self.assertEqual("Standard Primitives", types.list.currentText())
        types.families["Shapes"].click()
        self.assertEqual(["Lines and Curves"], [types.list.itemText(index) for index in range(types.list.count())])
        for number, (_family, name, _box) in enumerate(types.kinds):
            types.show_kind(name)
            self.assertEqual([number], [place for place, kind in enumerate(types.kinds) if not kind[2].isHidden()])
        types.show_kind("Extended Primitives")
        wedge = next(made for made in types.findChildren(QPushButton) if made.text() == "Wedge")
        window.draw_in_view.setChecked(True)
        wedge.click()
        self.assertEqual("wedge", window.shape_drawing.kind)
        self.assertEqual("Create Wedge", window.create_by_size.text())
        window._leave_view_tools()
        window.dimensions[0].setValue(3.0)
        window.create_by_size.click()
        obj = window.active_object()
        self.assertEqual("wedge", obj.shape["kind"] if isinstance(obj.shape, dict) else obj.shape[0])
        width = [point[0] for point in obj.mesh.vertices]
        self.assertAlmostEqual(3.0, max(width) - min(width))
        self.assertEqual([], self.errors)

    def test_display_page_hides_freezes_and_follows_the_views(self):
        window, first = self.window, self._box()
        second = self._box()
        page = {made.text(): made for made in self._page("Display").findChildren(QPushButton)}
        page["Hide Unselected"].click()
        self.assertTrue(window.scene.objects[first.id].hidden)
        page["Unhide All"].click()
        self.assertFalse(window.scene.objects[first.id].hidden)
        page["Freeze Unselected"].click()
        self.assertEqual((True, False), tuple(window.scene.objects[item.id].frozen for item in (first, second)))
        page["Unfreeze All"].click()
        self.assertFalse(window.scene.objects[first.id].frozen)
        grid, action = window.display_switches[0]
        self.assertEqual(window._active_view().grid_visible, grid.isChecked())
        grid.click()
        self.assertEqual((grid.isChecked(),) * 2, (window._active_view().grid_visible, action.isChecked()))
        window._active_view().grid_visible = not grid.isChecked()
        window._sync_display_controls()
        self.assertEqual(window._active_view().grid_visible, grid.isChecked())
        self.assertEqual([], self.errors)


if __name__ == "__main__":
    unittest.main()
