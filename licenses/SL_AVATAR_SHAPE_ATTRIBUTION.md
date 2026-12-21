# Second Life avatar shape reference data

Nexus Studio includes a limited, machine-readable extraction of direct bone
distortion and collision-volume effect records from the Second Life Viewer
`avatar_lad.xml` definition. The source revision is
`6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7` (viewer `develop`, inspected
2026-12-18):

- <https://github.com/secondlife/viewer/blob/6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7/indra/newview/character/avatar_lad.xml>
- <https://github.com/secondlife/viewer/blob/6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7/indra/newview/character/avatar_head.llm>
- <https://github.com/secondlife/viewer/blob/6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7/indra/newview/character/avatar_skeleton.xml>
- <https://github.com/secondlife/viewer/blob/6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7/indra/llappearance/llavatarappearance.cpp>
- <https://github.com/secondlife/viewer/blob/6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7/indra/llmath/xform.cpp>
- <https://github.com/secondlife/viewer/blob/6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7/indra/llappearance/llpolyskeletaldistortion.cpp>
- <https://github.com/secondlife/viewer/blob/6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7/indra/llappearance/llpolymorph.cpp>
- <https://github.com/secondlife/viewer/blob/6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7/indra/llappearance/lldriverparam.cpp>

The Second Life Viewer source is Copyright Linden Research, Inc. and is
distributed under the GNU Lesser General Public License version 2.1; see the
upstream repository's `LICENSE` and `indra/llappearance/COPYING` notices. This
small derived data file is attributed to that source. Nexus Studio also
includes the unmodified `avatar_head.llm` mesh from the same pinned revision at
`nexus_studio/data/viewer/avatar_head.llm`. Its SHA-256 is
`2cee010a3b15cff6e6489d34bed7fe6127167ce82fe98dadce49f6936231939e`; it was
checked byte-for-byte against the pinned upstream file. The mesh is Second Life
Viewer artwork under the notice reproduced below, CC BY-SA 3.0. Nexus Studio
does not include other Viewer meshes or proprietary Avastar code, and this
attribution does not imply endorsement by Linden Research, Inc.

The new parser and morph application code are original Nexus Studio code. The
bounded reference slice reads the head mesh's sparse morph data and applies the
`Big_Brow` position, softened-normal, and UV deltas to copied arrays. It
preserves the asset unchanged and does not claim full Viewer morph behavior.

## Second Life viewer artwork notice

Second Life(TM) Viewer Artwork. Copyright (C) 2008 Linden Research, Inc.

Linden Research, Inc. ("Linden Lab") licenses the Second Life viewer artwork
and other works in the files distributed with this Notice under the Creative
Commons Attribution-Share Alike 3.0 License, available at
http://creativecommons.org/licenses/by-sa/3.0/legalcode. For the license
summary, see http://creativecommons.org/licenses/by-sa/3.0/.

If you distribute any copies or adaptations of the Second Life viewer artwork
or any other works in these files, you must include this Notice and clearly
identify any changes made to the original works. Include this Notice and
information where copyright notices are usually included, for example, after
your own copyright notice acknowledging your use of the Second Life viewer
artwork, in a text file distributed with your program, in your application's
About window, or on a credits page for your work.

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

Only the pinned head mesh is included for a first sparse-morph data-layer
increment. Other Viewer mesh morph targets, unimplemented parameter driver targets,
appearance/material effects, and the complete avatar visual-parameter system
are not included. The extracted records therefore do not establish full
Second Life appearance equivalence.
