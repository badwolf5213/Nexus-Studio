# SPDX-License-Identifier: GPL-2.0-or-later
"""Text can be converted, extruded, beveled and given a shell like any other model."""

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from nexus_studio.line_models import is_flat
from nexus_studio.mesh_ops import _edge_uses, unify_normals
from nexus_studio.operations import OperationEngine, OperationError
from nexus_studio.scene import MeshData, Scene

ARIAL = Path(r"C:\Windows\Fonts\arial.ttf")


def volume(mesh):
    total = 0.0
    for face in mesh.faces:
        a = mesh.vertices[face[0]]
        for one, two in zip(face[1:], face[2:]):
            b, c = mesh.vertices[one], mesh.vertices[two]
            total += (a[0] * (b[1] * c[2] - b[2] * c[1]) + a[1] * (b[2] * c[0] - b[0] * c[2])
                      + a[2] * (b[0] * c[1] - b[1] * c[0])) / 6.0
    return total


def borders(mesh):
    return [edge for edge, pair in _edge_uses(mesh).items() if len(pair) != 2]


def odd(mesh):
    return [edge for edge, pair in _edge_uses(mesh).items() if len(pair) == 2 and pair[0][:2] == pair[1][:2]]


class UnifyNormalsTests(unittest.TestCase):
    def box(self, *flipped):
        scene = Scene()
        obj = scene.add_box("Box", (1, 1, 1))
        scene.create_planar_uv_map(obj.id, "UVMap")
        right = [set(zip(face, uvs)) for face, uvs in zip(obj.mesh.faces, obj.mesh.uv_maps["UVMap"])]
        for index in flipped:
            obj.mesh.faces[index] = obj.mesh.faces[index][::-1]
            obj.mesh.uv_maps["UVMap"][index].reverse()
        return scene, obj, right

    def test_odd_polygons_turn_and_keep_their_texture(self):
        for flipped in ((0,), (1, 3, 4), tuple(range(6))):  # the last one is wholly inside out
            with self.subTest(flipped):
                scene, obj, right = self.box(*flipped)
                engine = OperationEngine(scene)
                before = scene.to_dict()
                result = engine.execute("unify_normals", {"object_id": obj.id})
                mesh = scene.objects[obj.id].mesh
                self.assertEqual(len(flipped), result.details["flipped_faces"])
                self.assertAlmostEqual(1.0, volume(mesh))
                self.assertEqual([], odd(mesh))
                self.assertEqual(right, [set(zip(face, map(tuple, uvs)))
                                         for face, uvs in zip(mesh.faces, mesh.uv_maps["UVMap"])])
                engine.undo()
                self.assertEqual(before, scene.to_dict())

    def test_a_good_model_stays_as_it_is(self):
        _scene, obj, _right = self.box()
        faces = list(obj.mesh.faces)
        self.assertEqual(0, unify_normals(obj.mesh))
        self.assertEqual(faces, obj.mesh.faces)

    def test_an_open_surface_follows_most_of_its_polygons(self):
        mesh = MeshData([(x, y, 0.0) for y in (0.0, 1.0) for x in (0.0, 1.0, 2.0, 3.0)],
                        [(0, 1, 5, 4), (5, 6, 2, 1), (2, 3, 7, 6)])
        self.assertEqual(1, unify_normals(mesh))
        self.assertEqual([], odd(mesh))
        self.assertEqual((0, 1, 5, 4), mesh.faces[0])

    def test_shell_says_what_to_do(self):
        scene, obj, _right = self.box(2)
        engine = OperationEngine(scene)
        with self.assertRaisesRegex(OperationError, "Click Unify Normals"):
            engine.execute("solidify_mesh", {"object_id": obj.id, "thickness": 0.1})
        engine.execute("unify_normals", {"object_id": obj.id})
        engine.execute("solidify_mesh", {"object_id": obj.id, "thickness": 0.1})


@unittest.skipUnless(ARIAL.is_file(), "Arial is not on this computer")
class TextTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])
        from PySide6.QtGui import QFontDatabase
        cls.font = QFontDatabase.applicationFontFamilies(QFontDatabase.addApplicationFont(str(ARIAL)))[0]

    def solid(self, text="Nexus Studio"):
        from nexus_studio.text_geometry import create_text_mesh
        return create_text_mesh(ARIAL, text, 2.0, 0.6, "Text")

    def test_3d_text_is_closed_and_faces_outward(self):
        mesh = self.solid("Bag 8&%")
        self.assertEqual([], borders(mesh))
        self.assertEqual([], odd(mesh))
        self.assertGreater(volume(mesh), 0.0)
        copy = MeshData(list(mesh.vertices), list(mesh.faces))
        self.assertEqual(0, unify_normals(copy))

    def test_letter_faces_are_whole(self):
        for text, wanted in (("T", 1), ("S", 1), ("A", 2), ("B", 2)):
            with self.subTest(text):
                mesh = self.solid(text)
                self.assertEqual(wanted, sum(all(corner % 2 == 0 for corner in face) for face in mesh.faces))

    def test_the_tools_work_on_3d_text(self):
        made = self.solid()
        front = [index for index, face in enumerate(made.faces) if all(corner % 2 == 0 for corner in face)]
        for operation, values in (("solidify_mesh", {"thickness": 0.02}), ("bevel_mesh", {"width": 0.01}),
                                  ("extrude_faces", {"face_indices": front, "distance": 0.1}),
                                  ("extrude_faces", {"face_indices": front[:1], "distance": 0.1}),
                                  ("bevel_faces", {"face_indices": front, "height": 0.02, "outline": -0.03})):
            with self.subTest(operation):
                scene = Scene()
                engine = OperationEngine(scene)
                item = engine.execute("create_custom_mesh", {
                    "name": "Text", "vertices": made.vertices, "faces": made.faces}).created_object_ids[0]
                engine.execute(operation, {"object_id": item, **values})
                mesh = scene.objects[item].mesh
                self.assertGreater(len(mesh.faces), len(made.faces))
                self.assertEqual([], borders(mesh))
                self.assertEqual([], odd(mesh))

    def line_text(self, engine, text="Nexus"):
        return engine.execute("create_shape", {"kind": "text", "name": "Sign", "settings": {
            "text": text, "font": self.font}}).created_object_ids[0]

    def test_flat_text_converts_to_filled_letters(self):
        scene = Scene()
        engine = OperationEngine(scene)
        item = self.line_text(engine)
        engine.execute("convert_to_editable_poly", {"object_id": item})
        obj = scene.objects[item]
        self.assertIsNone(obj.spline)
        self.assertEqual(6, len(obj.mesh.faces))  # the e takes two
        self.assertEqual([], odd(obj.mesh))
        engine.execute("solidify_mesh", {"object_id": item, "thickness": 0.02})
        self.assertEqual([], borders(scene.objects[item].mesh))
        engine.undo()
        engine.undo()
        self.assertTrue(is_flat(scene.objects[item]))

    def test_solid_line_text_gets_whole_letters_when_converted(self):
        scene = Scene()
        engine = OperationEngine(scene)
        item = self.line_text(engine)
        engine.execute("extrude_spline", {"object_id": item, "amount": 0.1})
        shown = scene.objects[item].shown_mesh()
        engine.execute("convert_to_editable_poly", {"object_id": item})
        mesh = scene.objects[item].mesh
        top = [face for face in mesh.faces if all(abs(mesh.vertices[corner][2] - 0.1) < 1e-9 for corner in face)]
        self.assertEqual(6, len(top))
        self.assertEqual(([], []), (borders(mesh), odd(mesh)))
        self.assertAlmostEqual(volume(shown), volume(mesh))

    def test_open_and_bent_lines_say_why_they_cannot_be_filled(self):
        engine = OperationEngine(Scene())
        for kind, words in (("arc", "open line"), ("helix", "open line")):
            item = engine.execute("create_shape", {"kind": kind, "name": kind, "settings": {}}).created_object_ids[0]
            with self.subTest(kind), self.assertRaisesRegex(OperationError, words):
                engine.execute("convert_to_editable_poly", {"object_id": item})

    def test_menus_and_buttons_in_the_window(self):
        from PySide6.QtCore import QSettings
        from nexus_studio.qt_app import NexusMainWindow
        with tempfile.TemporaryDirectory() as folder, patch(
                "nexus_studio.qt_app.QSettings",
                side_effect=lambda *_args: QSettings(str(Path(folder) / "settings.ini"), QSettings.Format.IniFormat)):
            window = NexusMainWindow()
            errors = []
            window.report_error = errors.append
            try:
                def menu(item):
                    return {action.text(): action for action in window.object_context_menu(item).actions()}

                def modifier(item, kind):
                    window.scene.set_object_selection([item], item)
                    window.refresh_scene()
                    window.modifier_type.setCurrentIndex(window.modifier_type.findData(kind))
                    window.add_modifier()
                    return window.scene.objects[item].modifiers

                window.font_path.setText(str(ARIAL))
                window.text_content.setText("Nexus Studio")
                window.create_text_object()
                solid = window.scene.active_object_id
                self.assertTrue({"Convert to Editable Poly", "Convert to Editable Mesh"} <= set(menu(solid)))
                self.assertEqual("bevel", modifier(solid, "bevel")[-1]["type"])
                self.assertLess(window.scene.objects[solid].modifiers[-1]["parameters"]["width"], 0.05)
                menu(solid)["Convert to Editable Poly"].trigger()
                self.assertEqual([], window.scene.objects[solid].modifiers)
                self.assertEqual("face", window.scene.selection_mode)
                menu(solid)["Convert to Editable Mesh"].trigger()
                self.assertEqual("vertex", window.scene.selection_mode)
                window.scene.objects[solid].mesh.faces[0] = window.scene.objects[solid].mesh.faces[0][::-1]
                window.unify_normals()
                self.assertEqual([], odd(window.scene.objects[solid].mesh))
                self.assertEqual("shell", modifier(solid, "shell")[-1]["type"])
                self.assertEqual([], errors)

                sign = self.line_text(window.engine)
                window.scene.set_object_selection([sign], sign)
                window.refresh_scene()
                window.solidify_active_mesh()
                self.assertIn("Extrude", errors.pop())
                self.assertIn("Convert to Editable Poly", menu(sign))
                window.engine.execute("extrude_spline", {"object_id": sign, "amount": 0.1})
                window.solidify_active_mesh()
                self.assertEqual(["extrude", "shell"], [item["type"] for item in window.scene.objects[sign].modifiers])
                menu(sign)["Convert to Editable Poly"].trigger()
                self.assertIsNone(window.scene.objects[sign].spline)
                self.assertEqual("face", window.scene.selection_mode)
                self.assertEqual([], errors)
            finally:
                window.dirty = False
                window.deleteLater()


if __name__ == "__main__":
    unittest.main()
