# SPDX-License-Identifier: GPL-2.0-or-later
"""Aurora's standard Second Life/OpenSim classic avatar skeleton profile.

The joint labels, hierarchy and approximate bind positions follow the public
Second Life avatar skeleton data used by Northern Lights Grid Viewer. See
``licenses/AVATAR_SKELETON_ATTRIBUTION.md`` for source and license provenance.
This profile is the classic 26-joint skin skeleton; it is not a Bento/fitted
mesh collision skeleton.
"""

from __future__ import annotations

import uuid

from .rigging import Bone, Skeleton


CLASSIC_PROFILE_ID = "opensim_sl_classic_26"
MAX_CLASSIC_JOINTS = 26

# Joint positions are in meters, Z-up. The four Bento spine joints are folded
# out so classic mPelvis -> mTorso -> mChest hierarchy is retained.
CLASSIC_JOINTS = (
    ("mPelvis", None, (0, 0, 1.067), (0, 0, 1.151)),
    ("mTorso", "mPelvis", (0, 0, 1.151), (-0.015, 0, 1.356)),
    ("mChest", "mTorso", (-0.015, 0, 1.356), (-0.025, 0, 1.606)),
    ("mNeck", "mChest", (-0.025, 0, 1.607), (-0.025, 0, 1.684)),
    ("mHead", "mNeck", (-0.025, 0, 1.683), (-0.025, 0, 1.762)),
    ("mSkull", "mHead", (-0.025, 0, 1.762), (-0.025, 0, 1.795)),
    ("mEyeRight", "mHead", (0.073, -0.036, 1.762), (0.098, -0.036, 1.762)),
    ("mEyeLeft", "mHead", (0.073, 0.036, 1.762), (0.098, 0.036, 1.762)),
    ("mCollarLeft", "mChest", (-0.036, 0.085, 1.521), (-0.036, 0.164, 1.521)),
    ("mShoulderLeft", "mCollarLeft", (-0.036, 0.164, 1.521), (-0.036, 0.411, 1.521)),
    ("mElbowLeft", "mShoulderLeft", (-0.036, 0.412, 1.521), (-0.036, 0.617, 1.521)),
    ("mWristLeft", "mElbowLeft", (-0.036, 0.617, 1.521), (-0.036, 0.677, 1.521)),
    ("mCollarRight", "mChest", (-0.036, -0.085, 1.521), (-0.036, -0.164, 1.521)),
    ("mShoulderRight", "mCollarRight", (-0.036, -0.164, 1.521), (-0.036, -0.411, 1.521)),
    ("mElbowRight", "mShoulderRight", (-0.036, -0.412, 1.521), (-0.036, -0.617, 1.521)),
    ("mWristRight", "mElbowRight", (-0.036, -0.617, 1.521), (-0.036, -0.677, 1.521)),
    ("mHipLeft", "mPelvis", (0.034, 0.127, 1.026), (0.033, 0.081, 0.535)),
    ("mKneeLeft", "mHipLeft", (0.033, 0.081, 0.535), (0.004, 0.082, 0.066)),
    ("mAnkleLeft", "mKneeLeft", (0.004, 0.082, 0.067), (0.116, 0.082, 0.006)),
    ("mFootLeft", "mAnkleLeft", (0.116, 0.082, 0.006), (0.221, 0.09, 0.007)),
    ("mToeLeft", "mFootLeft", (0.225, 0.082, 0.006), (0.245, 0.082, 0.006)),
    ("mHipRight", "mPelvis", (0.034, -0.129, 1.026), (0.033, -0.08, 0.535)),
    ("mKneeRight", "mHipRight", (0.033, -0.08, 0.535), (0.004, -0.08, 0.066)),
    ("mAnkleRight", "mKneeRight", (0.004, -0.08, 0.067), (0.116, -0.08, 0.006)),
    ("mFootRight", "mAnkleRight", (0.116, -0.08, 0.006), (0.221, -0.09, 0.006)),
    ("mToeRight", "mFootRight", (0.225, -0.08, 0.006), (0.245, -0.08, 0.006)),
)


def create_classic_skeleton(name: str) -> Skeleton:
    ids = {joint_name: str(uuid.uuid4()) for joint_name, *_ in CLASSIC_JOINTS}
    bones = [
        Bone(ids[joint_name], joint_name, ids.get(parent_name), head, tail)
        for joint_name, parent_name, head, tail in CLASSIC_JOINTS
    ]
    skeleton = Skeleton(str(uuid.uuid4()), name, bones=bones,
                        profile_id=CLASSIC_PROFILE_ID)
    skeleton.validate()
    return skeleton
