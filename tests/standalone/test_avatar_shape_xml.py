# SPDX-License-Identifier: GPL-2.0-or-later
"""Bounded Linden archetype XML, parameter driver, and source round-trip tests."""
from __future__ import annotations

import base64
import tempfile
import unittest
import uuid
from pathlib import Path
from xml.dom import minidom

from nexus_studio.avatar_shape import (
    REFERENCE_ID, _driver_graph, driver_edges, evaluate_parameter_drivers,
    export_shape_xml, parse_shape_xml, parameter_catalog, parameter_map,
)
from nexus_studio.operations import OperationEngine
from nexus_studio.rigging import Bone, RiggingError, Skeleton
from nexus_studio.scene import Scene
from nexus_studio.scene_project import load_scene_project, save_scene_project


SAMPLE = b'''<?xml version="1.0" encoding="US-ASCII" standalone="yes"?>
<linden_genepool version="1.0"><archetype name="Test shape" creator="Nikki">
  <!-- preserve this note -->
  <param id="637" name="Body Fat" value="0.500" type="param_driver" wearable="shape" />
  <param id="634" name="Fat Torso" value="0.125" u8="32" type="param_skeleton" />
  <param id="999001" name="Future extension" value="4.25" vendor="test" />
  <texture te="3" uuid="00000000-0000-4000-8000-000000000000" />
  <future_record payload="untouched" />
</archetype></linden_genepool>'''


def _empty_skeleton_scene():
    scene = Scene()
    bone = Bone(str(uuid.uuid4()), "mPelvis", None, (0, 0, 0), (0, 0, 1),
                rest_matrix=((1, 0, 0, 0), (0, 1, 0, 0),
                             (0, 0, 1, 0), (0, 0, 0, 1)))
    rig = Skeleton(str(uuid.uuid4()), "Shape XML rig", bones=[bone])
    scene.skeletons[rig.id] = rig
    scene.validate()
    return scene, rig


class AvatarShapeXmlTests(unittest.TestCase):
    def test_import_native_ranges_duplicate_names_unknown_records_and_textures(self):
        parsed = parse_shape_xml(SAMPLE)
        self.assertEqual("female", parsed["sex"])
        self.assertEqual(0.5, parsed["values"]["637"])
        self.assertEqual(4.25, parsed["values"]["999001"])
        self.assertEqual(2, parsed["recognized_count"])
        self.assertEqual(1, parsed["direct_count"])
        self.assertEqual(3, parsed["evaluated_count"])
        self.assertGreater(parsed["default_driver_input_count"], 0)
        self.assertEqual(1, parsed["preserved_unsupported_count"])
        self.assertEqual("00000000-0000-4000-8000-000000000000", parsed["textures"][0]["uuid"])
        self.assertTrue(any("future_record" in warning for warning in parsed["warnings"]))
        matching_ids = {ident for ident, variants in parameter_catalog().items()
                        if any(record["name"].casefold() == "big_brow" for record in variants)}
        self.assertTrue({"1", "20001", "30001"}.issubset(matching_ids))

    def test_driver_piecewise_mapping_and_source_values_remain_separate(self):
        input_values = {"637": 0.5, "634": 0.125}
        evaluated, report = evaluate_parameter_drivers(input_values, "female")
        self.assertEqual(0.125, input_values["634"])
        self.assertAlmostEqual(0.5, evaluated["634"])
        self.assertAlmostEqual(0.5, report["generated"]["634"])
        self.assertEqual(0.0, evaluate_parameter_drivers({"637": 0.0}, "female")[0]["634"])
        self.assertAlmostEqual(1.0, evaluate_parameter_drivers({"637": 1.0}, "female")[0]["634"])

    def test_omitted_driver_sources_use_viewer_defaults_only_when_requested(self):
        explicit_only, explicit_report = evaluate_parameter_drivers({}, "female")
        with_defaults, default_report = evaluate_parameter_drivers({}, "female", include_defaults=True)
        self.assertNotIn("655", explicit_only)
        self.assertNotIn("655", explicit_report["generated"])
        self.assertIn("682", default_report["default_inputs"])
        self.assertAlmostEqual(0.5, default_report["default_inputs"]["682"])
        self.assertAlmostEqual(-0.075, with_defaults["655"])
        self.assertEqual({}, explicit_only)

    def test_explicit_direct_value_without_driver_keeps_previous_behavior(self):
        evaluated, report = evaluate_parameter_drivers({"634": 0.75}, "female")
        self.assertEqual(0.75, evaluated["634"])
        self.assertNotIn("634", report["generated"])

    def test_driver_chain_is_ordered_and_sex_specific_edges_are_skipped(self):
        chained = [
            {"source": "1", "target": "2", "source_min": 0.0, "source_max": 1.0,
             "min1": 0.0, "max1": 1.0, "max2": 1.0, "min2": 1.0, "source_sex": "both"},
            {"source": "2", "target": "634", "source_min": -0.8, "source_max": 2.5,
             "min1": -0.8, "max1": 2.5, "max2": 2.5, "min2": 2.5, "source_sex": "both"},
        ]
        evaluated, report = evaluate_parameter_drivers({"1": 0.5}, "female", chained)
        self.assertIn("2", report["generated"])
        self.assertIn("634", report["generated"])
        self.assertEqual(report["generated"]["634"], evaluated["634"])
        female_only = [{**chained[0], "source_sex": "female"}]
        male_result, male_report = evaluate_parameter_drivers({"1": 0.5}, "male", female_only)
        self.assertNotIn("2", male_result)
        self.assertEqual({}, male_report["generated"])

    def test_pinned_driver_graph_ranges_are_unambiguous_for_each_sex(self):
        edges = driver_edges()
        self.assertEqual(359, len(edges))
        _graph, conflicts, order = _driver_graph(edges)
        self.assertEqual([], conflicts)
        driver_ids = {edge[role] for edge in edges for role in ("source", "target")}
        self.assertEqual(len(driver_ids), len(order))

        catalog = parameter_catalog()
        for sex in ("female", "male"):
            applicable = [edge for edge in edges
                          if edge.get("source_sex", "both") in {"both", sex}]
            for edge in applicable:
                for role in ("source", "target"):
                    ident = edge[role]
                    variants = [record for record in catalog.get(ident, [])
                                if record.get("sex", "both") in {"both", sex}]
                    signatures = {(item["minimum"], item["maximum"], item["default"])
                                  for item in variants}
                    self.assertEqual(
                        1, len(signatures),
                        f"pinned {sex} driver {role} {ident} must have one Viewer range",
                    )

    def test_sex_specific_parameters_are_keyed_by_numeric_id(self):
        female = parse_shape_xml(
            b'<linden_genepool version="1.0"><archetype><param id="107" value="0.7"/>'
            b'<param id="106" value="0.4"/></archetype></linden_genepool>'
        )
        self.assertIn("106", female["values"])
        self.assertIn("107", female["values"])
        # The male-only value remains present, but is not conflated with the
        # female definition just because the viewer name is shared.
        self.assertEqual(2, female["parameter_count"])
        self.assertEqual("male", parameter_catalog()["106"][0]["sex"])
        self.assertEqual("female", parameter_catalog()["107"][0]["sex"])

    def test_viewer_male_skeleton_switch_controls_shape_sex(self):
        male = parse_shape_xml(
            b'<linden_genepool version="1.0"><archetype>'
            b'<param id="32" value="1"/><param id="106" value="0.4"/>'
            b'</archetype></linden_genepool>'
        )
        female = parse_shape_xml(
            b'<linden_genepool version="1.0"><archetype>'
            b'<param id="80" value="1"/><param id="107" value="0.4"/>'
            b'</archetype></linden_genepool>'
        )
        self.assertEqual("male", male["sex"])
        self.assertEqual("female", female["sex"])

    def test_cycles_and_conflicting_breakpoints_are_rejected(self):
        edge = {"source": "1", "target": "2", "source_min": 0.0, "source_max": 1.0,
                "min1": 0.0, "max1": 1.0, "max2": 1.0, "min2": 1.0, "source_sex": "both"}
        cycle = [edge, {**edge, "source": "2", "target": "1"}]
        with self.assertRaisesRegex(RiggingError, "cycle"):
            _driver_graph(cycle)
        with self.assertRaisesRegex(RiggingError, "unordered"):
            _driver_graph([{**edge, "max1": 0.9, "max2": 0.8}])

    def test_unsupported_versions_malformed_duplicate_conflict_and_entities_fail_closed(self):
        with self.assertRaisesRegex(RiggingError, "Unsupported"):
            parse_shape_xml(b'<linden_genepool version="2.0"><archetype/></linden_genepool>')
        with self.assertRaisesRegex(RiggingError, "malformed"):
            parse_shape_xml(b'<linden_genepool')
        duplicate = b'<linden_genepool version="1.0"><archetype><param id="1" value="0"/><param id="1" value="1"/></archetype></linden_genepool>'
        with self.assertRaisesRegex(RiggingError, "conflicting duplicate"):
            parse_shape_xml(duplicate)
        out_of_range = b'<linden_genepool version="1.0"><archetype><param id="637" value="1.1"/></archetype></linden_genepool>'
        with self.assertRaisesRegex(RiggingError, "between"):
            parse_shape_xml(out_of_range)
        entity = b'<!DOCTYPE x [<!ENTITY boom "expanded">]><linden_genepool version="1.0"><archetype/></linden_genepool>'
        with self.assertRaisesRegex(RiggingError, "entity"):
            parse_shape_xml(entity)
        with self.assertRaisesRegex(RiggingError, "4 MiB"):
            parse_shape_xml(b" " * (4 * 1024 * 1024 + 1))

    def test_non_utf8_markup_and_excessive_record_count_fail_closed(self):
        utf16 = ('<!DOCTYPE x [<!ENTITY boom "expanded">]>'
                 '<linden_genepool version="1.0"><archetype/></linden_genepool>').encode("utf-16")
        with self.assertRaisesRegex(RiggingError, "UTF-16"):
            parse_shape_xml(utf16)
        oversized = (b'<linden_genepool version="1.0"><archetype>'
                     + b'<future_record />' * 100_001
                     + b'</archetype></linden_genepool>')
        with self.assertRaisesRegex(RiggingError, "record-count"):
            parse_shape_xml(oversized)

    def test_original_xml_is_exact_and_current_export_preserves_unknown_semantics(self):
        parsed = parse_shape_xml(SAMPLE)
        self.assertEqual(SAMPLE, base64.b64decode(parsed["raw_b64"], validate=True))
        changed = dict(parsed["values"])
        changed["634"] = 0.875
        output = export_shape_xml(changed, parsed["raw_b64"])
        self.assertTrue(output.startswith(
            b'<?xml version="1.0" encoding="US-ASCII" standalone="yes"?>'
        ))
        document = minidom.parseString(output)
        self.assertEqual("1.0", document.documentElement.getAttribute("version"))
        archetype = document.getElementsByTagName("archetype")[0]
        self.assertEqual("Nikki", archetype.getAttribute("creator"))
        parameters = {element.getAttribute("id"): element for element in document.getElementsByTagName("param")}
        self.assertEqual("0.875", parameters["634"].getAttribute("value"))
        self.assertEqual("223", parameters["634"].getAttribute("u8"))
        self.assertEqual("Future extension", parameters["999001"].getAttribute("name"))
        self.assertEqual("test", parameters["999001"].getAttribute("vendor"))
        self.assertEqual("untouched", document.getElementsByTagName("future_record")[0].getAttribute("payload"))
        self.assertEqual("00000000-0000-4000-8000-000000000000",
                         document.getElementsByTagName("texture")[0].getAttribute("uuid"))
        reparsed = parse_shape_xml(output)
        self.assertEqual(0.875, reparsed["values"]["634"])
        self.assertEqual(4.25, reparsed["values"]["999001"])

    def test_project_save_reopen_and_undo_keep_original_xml_attachment(self):
        scene, rig = _empty_skeleton_scene()
        parsed = parse_shape_xml(SAMPLE)
        engine = OperationEngine(scene)
        engine.execute("set_avatar_shape", {"skeleton_id": rig.id, "values": parsed["values"],
                       "sex": parsed["sex"], "source_xml_b64": parsed["raw_b64"], "object_ids": []})
        self.assertTrue(engine.undo())
        self.assertIsNone(scene.skeletons[rig.id].avatar_shape_xml_source_b64)
        self.assertTrue(engine.redo())
        with tempfile.TemporaryDirectory() as folder:
            project = Path(folder) / "shape.nexus"
            save_scene_project(project, name="XML", scene=scene)
            reopened = load_scene_project(project).scene.skeletons[rig.id]
            self.assertEqual(parsed["values"], reopened.avatar_shape_values)
            self.assertEqual(SAMPLE, base64.b64decode(reopened.avatar_shape_xml_source_b64, validate=True))
            self.assertEqual(REFERENCE_ID, reopened.avatar_shape_reference)

    def test_export_without_source_writes_standard_empty_archetype(self):
        document = minidom.parseString(export_shape_xml({"634": 0.5}, archetype_name="Nexus"))
        self.assertEqual("1.0", document.documentElement.getAttribute("version"))
        self.assertEqual("Nexus", document.getElementsByTagName("archetype")[0].getAttribute("name"))
        self.assertEqual("0.5", document.getElementsByTagName("param")[0].getAttribute("value"))


if __name__ == "__main__":
    unittest.main()
