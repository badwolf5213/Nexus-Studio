# Second Life avatar shape reference data

Aurora Nexus includes a limited, machine-readable extraction of direct bone
distortion and collision-volume effect records from the Second Life Viewer
`avatar_lad.xml` definition. The source revision is
`6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7` (viewer `develop`, inspected
2026-12-18):

- <https://github.com/secondlife/viewer/blob/6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7/indra/newview/character/avatar_lad.xml>
- <https://github.com/secondlife/viewer/blob/6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7/indra/newview/character/avatar_skeleton.xml>
- <https://github.com/secondlife/viewer/blob/6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7/indra/llappearance/llpolyskeletaldistortion.cpp>
- <https://github.com/secondlife/viewer/blob/6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7/indra/llappearance/llpolymorph.cpp>
- <https://github.com/secondlife/viewer/blob/6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7/indra/llappearance/lldriverparam.cpp>

The Second Life Viewer source is Copyright Linden Research, Inc. and is
distributed under the GNU Lesser General Public License version 2.1; see the
upstream repository's `LICENSE` and `indra/llappearance/COPYING` notices. This
small derived data file is attributed to that source. Aurora Nexus does not
include viewer source code, avatar meshes, or proprietary Avastar code, and
this attribution does not imply endorsement by Linden Research, Inc.

Only direct skeletal and collision-volume deltas are evaluated. Viewer mesh
morph targets, parameter driver graphs, gender-specific mesh data, and the
complete avatar visual-parameter system are not included. The extracted
records therefore do not establish full Second Life appearance equivalence.
