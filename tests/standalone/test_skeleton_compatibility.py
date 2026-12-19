import copy
import unittest
import uuid

from aurora_standalone.rigging import Bone, Skeleton
from aurora_standalone.skeleton_compatibility import (
    _expected_bones,
    _reference_matrix,
    format_skeleton_compatibility_report,
    skeleton_compatibility_report,
    viewer_skeleton_reference,
)


def _reference_rig(family="bento", *, include_volumes=True, omit_transforms=False):
    records = _expected_bones(family)
    reference = viewer_skeleton_reference()
    volumes = reference["collision_volumes"] if include_volumes else []
    all_records = [*records, *volumes]
    ids = {item["name"]: str(uuid.uuid4()) for item in all_records}
    matrix_by_name = {}
    bones = []
    for item in records:
        name = item["name"]
        parent_name = item["profile_parent"]
        local = item["expected_local_matrix"]
        matrix = (_reference_matrix(item["position"], item["rotation_degrees"], item["scale"])
                  if family != "classic" else local)
        # _expected_bones has already folded omitted spine joints for Classic.
        if parent_name:
            matrix = tuple(tuple(sum(matrix_by_name[parent_name][r][k] * local[k][c]
                                     for k in range(4))
                                 for c in range(4)) for r in range(4))
        matrix_by_name[name] = matrix
        head = tuple(matrix[row][3] for row in range(3))
        rest_matrix = None if omit_transforms else matrix
        bones.append(Bone(ids[name], name, ids.get(parent_name), head,
                          (head[0], head[1], head[2] + 0.05),
                          rest_matrix=rest_matrix,
                          rest_transform_source="unknown" if omit_transforms else "source"))
    if include_volumes:
        for item in volumes:
            name = item["name"]
            parent_name = item["parent"]
            local = _reference_matrix(item["position"], item["rotation_degrees"], item["scale"])
            matrix = _multiply(matrix_by_name[parent_name], local)
            matrix_by_name[name] = matrix
            head = tuple(matrix[row][3] for row in range(3))
            rest_matrix = None if omit_transforms else matrix
            bones.append(Bone(ids[name], name, ids[parent_name], head,
                              (head[0], head[1], head[2] + 0.05),
                              rest_matrix=rest_matrix,
                              rest_transform_source="unknown" if omit_transforms else "source"))
    return Skeleton(str(uuid.uuid4()), f"Synthetic {family}", bones=bones)


def _multiply(a, b):
    return tuple(tuple(sum(a[row][k] * b[k][column] for k in range(4))
                       for column in range(4)) for row in range(4))


class SkeletonCompatibilityTests(unittest.TestCase):
    def test_exact_pinned_classic_bento_and_fitted_references(self):
        for family in ("classic", "bento", "fitted_mesh"):
            with self.subTest(family=family):
                report = skeleton_compatibility_report(_reference_rig(family))
                item = report["families"][family]
                self.assertEqual("verified_match", item["status"])
                self.assertEqual(item["expected_bones"], item["matched_names"])
                self.assertEqual([], item["missing_bones"])
                self.assertEqual([], item["extra_bones"])
                self.assertEqual([], item["parent_mismatches"])
                self.assertEqual(item["expected_bones"], item["transform_matches"])
                self.assertEqual((26, 26), (report["collision_volume_baseline"]["matched"],
                                             report["collision_volume_baseline"]["expected"]))

    def test_partial_unknown_transforms_and_extra_bones_are_not_full_match(self):
        rig = _reference_rig("classic", include_volumes=False, omit_transforms=True)
        rig.bones.pop()
        rig.bones.append(Bone(str(uuid.uuid4()), "CreatorExtra", None,
                              (0, 0, 0), (0, 0, 0.1)))
        report = skeleton_compatibility_report(rig)
        item = report["families"]["classic"]
        self.assertEqual("partial", item["status"])
        self.assertEqual(1, len(item["missing_bones"]))
        self.assertEqual(["CreatorExtra"], item["extra_bones"])
        self.assertTrue(item["transform_unknown_or_ambiguous"])

    def test_parent_and_rest_transform_differences_are_reported(self):
        rig = _reference_rig("classic", include_volumes=False)
        by_name = {bone.name: bone for bone in rig.bones}
        torso = by_name["mTorso"]
        torso.parent_id = None
        # Reparenting to root preserves a valid acyclic skeleton but must show.
        rig.validate()
        report = skeleton_compatibility_report(rig)
        item = report["families"]["classic"]
        self.assertTrue(any(value["bone"] == "mTorso" for value in item["parent_mismatches"]))
        rig = _reference_rig("classic", include_volumes=False)
        by_name = {bone.name: bone for bone in rig.bones}
        matrix = [list(row) for row in by_name["mHead"].rest_matrix]
        matrix[0][3] += 0.02
        by_name["mHead"].rest_matrix = tuple(tuple(row) for row in matrix)
        report = skeleton_compatibility_report(rig)
        self.assertTrue(any(value["bone"] == "mHead"
                            for value in report["families"]["classic"]["transform_differences"]))

    def test_collision_volume_differences_are_separate_and_read_only(self):
        rig = _reference_rig("bento")
        volume = next(bone for bone in rig.bones if bone.name == "BELLY")
        matrix = [list(row) for row in volume.rest_matrix]
        matrix[1][3] += 0.01
        volume.rest_matrix = tuple(tuple(row) for row in matrix)
        before = copy.deepcopy(rig.to_dict())
        report = skeleton_compatibility_report(rig)
        collision = report["collision_volume_baseline"]
        self.assertEqual(25, collision["matched"])
        self.assertEqual(26, collision["expected"])
        self.assertEqual("verified_difference", next(item["status"] for item in collision["volumes"]
                                                       if item["name"] == "BELLY"))
        self.assertEqual("verified_match", report["families"]["bento"]["status"])
        self.assertEqual(before, rig.to_dict())

    def test_report_keeps_transform_provenance_unknown_and_is_formatable(self):
        rig = _reference_rig("classic", include_volumes=False, omit_transforms=True)
        report = skeleton_compatibility_report(rig)
        self.assertEqual(0, report["transform_provenance"]["source_bind"])
        self.assertEqual(0, report["transform_provenance"]["source_joint_offsets"])
        text = format_skeleton_compatibility_report(report)
        self.assertIn(report["viewer_revision"], text)
        self.assertIn("Collision-volume baseline", text)
        self.assertIn("unknown", text.casefold())


if __name__ == "__main__":
    unittest.main()
