# Second Life avatar shape reference data

Nexus Studio includes a limited, machine-readable extraction of direct bone
distortion and collision-volume effect records from the Second Life Viewer
`avatar_lad.xml` definition. The source revision is
`6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7` (viewer `develop`, inspected
2026-12-18):

- <https://github.com/secondlife/viewer/blob/6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7/indra/newview/character/avatar_lad.xml>
- <https://github.com/secondlife/viewer/blob/6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7/indra/newview/character/avatar_skeleton.xml>
- <https://github.com/secondlife/viewer/blob/6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7/indra/llappearance/llavatarappearance.cpp>
- <https://github.com/secondlife/viewer/blob/6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7/indra/llmath/xform.cpp>
- <https://github.com/secondlife/viewer/blob/6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7/indra/llappearance/llpolyskeletaldistortion.cpp>
- <https://github.com/secondlife/viewer/blob/6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7/indra/llappearance/llpolymorph.cpp>
- <https://github.com/secondlife/viewer/blob/6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7/indra/llappearance/lldriverparam.cpp>

The Second Life Viewer source is Copyright Linden Research, Inc. and is
distributed under the GNU Lesser General Public License version 2.1; see the
upstream repository's `LICENSE` and `indra/llappearance/COPYING` notices. This
small derived data file is attributed to that source. Nexus Studio does not
include viewer source code, avatar meshes, or proprietary Avastar code, and
this attribution does not imply endorsement by Linden Research, Inc.

The separate viewer_collision_baselines.json catalog contains the 24 exact
collision-volume transforms referenced by the currently evaluated direct
shape-effect subset. The other two Viewer collision-volume transforms are not
needed by that subset. Records include exact parent names and local position,
Euler rotation in degrees, and scale, and identify the source revision. Viewer
llavatarappearance.cpp reads these fields into collision-volume joints using
mayaQ(..., XYZ) and applies their local transform hierarchy; xform.cpp defines
parent/world transform composition. The data is reference-only: Nexus does not
overwrite imported transforms and enables collision deltas only after an exact
hierarchy/transform match or fingerprinted creator approval.

Viewer mesh morph targets, unimplemented parameter driver targets,
appearance/material effects, and the complete avatar visual-parameter system
are not included. The extracted records therefore do not establish full
Second Life appearance equivalence.
