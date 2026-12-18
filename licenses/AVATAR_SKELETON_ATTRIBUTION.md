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

Aurora Nexus retains this attribution for the derived profile data. This file
does not include the original XML, avatar mesh artwork, collision-volume
transforms, or a fitted-mesh rig. The rigged DAE exporter uses the published
standard joint/collision-volume labels to validate selected target profiles;
it does not ship the viewer XML or replace user skeleton data. It does not
imply endorsement by Linden Research, Inc.
