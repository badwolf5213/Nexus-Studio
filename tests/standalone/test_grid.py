# SPDX-License-Identifier: GPL-2.0-or-later
"""The grid of the views: squares of a real size that stay in place in the world."""

import json
import unittest
import uuid

from nexus_studio.gpu_viewport import build_grid_buffer
from nexus_studio.scene import Scene
from nexus_studio.viewport import ViewportError, ViewportState, grid_lines
from nexus_studio.viewport_render import project_scene
from tests.standalone import test_line_models
from tests.standalone.test_line_models import HAS_QT


def view(kind="perspective", **values):
    return ViewportState(str(uuid.uuid4()), kind, "perspective" if kind == "perspective" else "orthographic", **values)


class GridTests(unittest.TestCase):
    def test_squares_are_one_meter_at_every_zoom_and_stay_in_place(self):
        for kind, (across, along) in (("perspective", (0, 1)), ("top", (0, 1)), ("front", (0, 2)), ("left", (1, 2))):
            for distance in (0.5, 6.0, 37.0, 900.0):
                for target in ((0.0, 0.0, 0.0), (3.4, -7.7, 2.2)):
                    with self.subTest(kind, distance=distance, target=target):
                        lines = grid_lines(view(kind, distance=distance, target=target))
                        places = sorted({start[across] for start, end, _kind in lines if start[across] == end[across]})
                        self.assertTrue(all(place == round(place) for place in places))
                        self.assertEqual({1.0}, {b - a for a, b in zip(places, places[1:])})
                        self.assertLess(abs(sum(places) / len(places) - target[across]), 0.51)
                        self.assertLessEqual(len(places), 201)

    def test_the_colored_lines_are_the_real_axes(self):
        lines = {kind: (start, end) for start, end, kind in grid_lines(view(target=(2.3, 4.1, 1.0)))}
        self.assertEqual((0.0, 0.0), (lines["x"][0][1], lines["x"][0][2]))
        self.assertEqual((0.0, 0.0), (lines["y"][0][0], lines["y"][0][2]))
        self.assertIn("ten", lines)
        far = grid_lines(view(target=(500.0, 500.0, 0.0), distance=5.0))
        self.assertFalse({"x", "y"} & {kind for *_ends, kind in far})

    def test_another_size_is_saved_with_the_view(self):
        state = view(grid_square=0.25)
        again = ViewportState.from_dict(json.loads(json.dumps(state.to_dict())))
        self.assertEqual(0.25, again.grid_square)
        self.assertNotIn("grid_square", view().to_dict())
        self.assertEqual(0.25, sorted({start[0] for start, *_rest in grid_lines(state)})[1]
                         - sorted({start[0] for start, *_rest in grid_lines(state)})[0])
        for wrong in (0, -1.0, True, "1", float("nan"), 5000.0):
            with self.subTest(wrong), self.assertRaises(ViewportError):
                view(grid_square=wrong).validate()

    def test_both_ways_of_drawing_have_all_lines(self):
        for kind in ("perspective", "top", "front", "right"):
            state = view(kind, distance=6.0)
            count = len(grid_lines(state))
            self.assertEqual(2 * count, build_grid_buffer(state)[1])
            self.assertGreater(len(project_scene(Scene(), state, 400, 300).grid), 0 if kind == "perspective" else count - 1)
            state.grid_visible = False
            self.assertEqual((b"", 0), build_grid_buffer(state))


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class GridWindowTests(unittest.TestCase):
    _tests = test_line_models.LineModelWindowTests
    setUpClass = classmethod(_tests.setUpClass.__func__)
    setUp, tearDown = _tests.setUp, _tests.tearDown

    def test_the_size_is_chosen_for_every_view(self):
        window, field = self.window, self.window.grid_square
        self.assertEqual("1 m", field.currentText())
        field.setCurrentIndex(field.findText("50 cm"))
        field.activated.emit(field.currentIndex())
        self.assertEqual({0.5}, {state.grid_square for state in window.layout.viewports})
        self.assertTrue(window.dirty)
        window.set_grid_square(10.0)
        window._sync_display_controls()
        self.assertEqual("10 m", field.currentText())
        self.assertEqual([], self.errors)


if __name__ == "__main__":
    unittest.main()
