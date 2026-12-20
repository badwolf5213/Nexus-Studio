# Avatar skeleton profile attribution

Aurora Nexus's `opensim_sl_classic_26` profile uses joint names, hierarchy,
and approximate bind positions based on the Second Life avatar skeleton data
(`avatar_skeleton.xml`) distributed with Northern Lights Grid Viewer. The
profile folds the four Bento spine joints out of the hierarchy to produce the
classic 26-joint chain.

The source data originates from the Second Life Viewer sources and is
Copyright Linden Research, Inc., originally distributed under the GNU Lesser
General Public License version 2.1. The source reference used during profile
authoring is:

- Northern Lights Grid Viewer: `crates/aurora-viewer/assets/character/avatar_skeleton.xml`
- Second Life Viewer source: <https://github.com/secondlife/viewer>
- Public rigging reference: <https://wiki.secondlife.com/wiki/Mesh/Troubleshooting>

Aurora Nexus retains this attribution for the derived profile data. The
repository does not include the original XML, avatar mesh artwork, or a
fitted-mesh rig. The rigged DAE exporter uses the published standard
joint/collision-volume labels to validate selected target profiles; the
compatibility catalog documented below is reference metadata and never
replaces user skeleton data. It does not imply endorsement by Linden Research,
Inc.

## Pinned compatibility reference

Aurora Nexus also ships a derived, read-only compatibility catalog at
`aurora_standalone/data/viewer_skeleton_compatibility.json`. It records the
133 Viewer bone names, parents, support classes, and local position/rotation/
scale values, plus the 26 collision-volume names, parents, and local transforms.
The catalog is derived from the pinned Second Life Viewer revision
`6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7`:

- <https://github.com/secondlife/viewer/blob/6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7/indra/newview/character/avatar_skeleton.xml>

Classic is compared against the 26 `support="base"` joints with extended
spine intermediates folded out. Bento and Fitted Mesh compare to the full
133-joint reference; Fitted Mesh collision-volume transforms are reported
separately. This derived catalog contains no avatar mesh artwork and does not
rewrite or stand in for an imported skeleton.

## Viewer BVH aliases

The optional canonical animation-target data in `aurora_standalone/data/viewer_bvh_animation_aliases.json` is derived from the pinned Viewer `avatar_skeleton.xml` bone aliases at revision `6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7`. The Viewer upload preview obtains the dummy avatar's joint-alias map and passes it to `LLBVHLoader`; the loader requires the BVH root name or alias to resolve to `hip` (`mPelvis`). The 133 bone-joint alias records do not include the separate collision-volume joints. Sources:

- <https://github.com/secondlife/viewer/blob/6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7/indra/newview/character/avatar_skeleton.xml>
- <https://github.com/secondlife/viewer/blob/6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7/indra/llcharacter/llbvhloader.cpp>
- <https://github.com/secondlife/viewer/blob/6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7/indra/newview/llfloaterbvhpreview.cpp>

This is derived Viewer skeleton/alias metadata; it does not include Viewer artwork and does not imply Viewer or NLG runtime acceptance.
