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
small derived data file is attributed to that source. Nexus Studio includes
seven unmodified LOD 0 Viewer mesh assets from the same pinned revision. Each
was checked byte-for-byte against its file at the upstream pinned revision;
the hashes and sizes are recorded in
`nexus_studio/data/viewer/reference_mesh_catalog.json` and below. These meshes
are Second Life Viewer artwork under the notice reproduced below, CC BY-SA 3.0.
Nexus Studio does not include proprietary Avastar code, and this attribution
does not imply endorsement by Linden Research, Inc.

| Pinned asset | Bytes | SHA-256 |
| --- | ---: | --- |
| [`avatar_head.llm`](https://github.com/secondlife/viewer/blob/6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7/indra/newview/character/avatar_head.llm) | 1,665,493 | `2cee010a3b15cff6e6489d34bed7fe6127167ce82fe98dadce49f6936231939e` |
| [`avatar_hair.llm`](https://github.com/secondlife/viewer/blob/6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7/indra/newview/character/avatar_hair.llm) | 690,581 | `656f945bd2a53beecefe6123db2ce68f0e8cabadd39c9f4d9d8a98a163334c3d` |
| [`avatar_eyelashes.llm`](https://github.com/secondlife/viewer/blob/6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7/indra/newview/character/avatar_eyelashes.llm) | 65,637 | `74ffea80b75254eeffc997517b6d683656692d08aa71e32a77b15e840bf2143b` |
| [`avatar_upper_body.llm`](https://github.com/secondlife/viewer/blob/6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7/indra/newview/character/avatar_upper_body.llm) | 929,297 | `6a6e6598783e08cd68b34418fd8b9c9c24cab7d8e2383524ac3445f6df1e0df4` |
| [`avatar_lower_body.llm`](https://github.com/secondlife/viewer/blob/6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7/indra/newview/character/avatar_lower_body.llm) | 337,125 | `836a2c65c5b3516f7323a27abfde26f2e7e55162fe12caeb72d8d83bf724dd72` |
| [`avatar_eye.llm`](https://github.com/secondlife/viewer/blob/6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7/indra/newview/character/avatar_eye.llm) | 16,011 | `58b30161e822a245bad3fd9089b231da150b073f041b79b3e9d079e8ccbe2618` |
| [`avatar_skirt.llm`](https://github.com/secondlife/viewer/blob/6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7/indra/newview/character/avatar_skirt.llm) | 72,497 | `55ed21d4e45500ba1d350693492b95f824c578dbab90bbef16d8932bffc0b01b` |

The mesh-to-parameter mapping is derived from the pinned upstream
`avatar_lad.xml`, whose SHA-256 is
`ace7a7aebac5bee593d2ec2f5a487404cf53859e54537d00e53173c8fa1ee2cd` (354,436
bytes). The `avatar_lad.xml` in the sibling NLG Viewer checkout differs from
this pinned file: its NLG copy is 371,349 bytes with SHA-256
`33e0a61703cd757e641adb8e0a0a336357daf103cb774653c9391e4264da2d28`. The NLG
copy was not used for the map. NLG's seven mesh files above matched the pinned
Viewer files byte-for-byte. Only exact payload names listed under a matching
pinned `avatar_lad.xml` mesh are exposed. Mesh-specific IDs and ranges are
retained, so ID 664 `Pop_Eye` has separate head and eyelash ranges rather than
using a global range guess.

The new parser and morph application code are original Nexus Studio code. The
bounded reference preview reads sparse morph records from seven pinned assets
and applies one selected, unmasked, exact-name target's position,
softened-normal, and UV deltas to copied arrays. It preserves source assets and
does not claim full Viewer morph behavior. Exact per-mesh target names, IDs,
ranges, geometry counts, and asset hashes are recorded in
`nexus_studio/data/viewer/reference_mesh_catalog.json`.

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

The preview includes these source-listed LOD 0 targets: head (92 unique names,
94 parameter IDs), hair (47/47), eyelashes (33/33), upper body (26/27), lower
body (19/19), eye (1/4), and skirt (12/12). Seven morph names in the pinned
`morph_masks` section are not exposed because their per-vertex masks are
generated from active baked-region alpha composites, including wearable
textures and alpha parameters: `Displace_Hair_Facial`,
`Displace_Loose_Upperbody`, `Shirtsleeve_flair`, `Displace_Loose_Lowerbody`,
`Leg_Longcuffs`, `Leg_Pantflair`, and `Low_Crotch`. The pinned XML and LLM
payloads do not contain those per-avatar composite pixels; exact pinned
wearable texture and layer-state fixtures are unavailable. Payloads without an exact per-mesh
`param_morph` entry are also excluded. Viewer driver combinations,
appearance/material effects, seams, masked/physics morph behavior, and the
complete avatar visual-parameter system are not included. The extracted records
therefore do not establish full Second Life appearance equivalence.

Five pinned LOD 1 face-only meshes are also bundled for separate reference
previews: `avatar_head_1.llm`, `avatar_hair_1.llm`,
`avatar_upper_body_1.llm`, `avatar_lower_body_1.llm`, and
`avatar_skirt_1.llm`. Their exact byte counts and SHA-256 values, and each
pinned XML `reference` mapping to its LOD 0 vertex source, are recorded in
`nexus_studio/data/viewer/reference_mesh_catalog.json`. The LOD1 files supply
their own faces; Viewer source references the declared LOD0 arrays for vertex
attributes. No cross-LOD correspondence is inferred. The eye LOD1 asset has no
usable reference/morph mapping, and no eyelashes LOD1 asset exists in the
pinned revision, so neither is exposed. Existing Linden attribution above
covers these additional Viewer mesh assets.

Five LOD 2 face-only meshes are also bundled for separate reference previews:
`avatar_head_2.llm`, `avatar_hair_2.llm`, `avatar_upper_body_2.llm`,
`avatar_lower_body_2.llm`, and `avatar_skirt_2.llm`. The pinned XML explicitly
references each corresponding LOD 0 vertex source. Their byte counts and
SHA-256 values are recorded in `nexus_studio/data/viewer/reference_mesh_catalog.json`.
Each LOD keeps its own face topology and selector entry; no vertex mapping is
inferred. Eye LOD 2 has no pinned file/reference, and no eyelashes LOD 2 asset
or XML mesh entry exists, so neither is exposed.

Five LOD 3 face-only meshes are bundled for separate reference previews:
`avatar_head_3.llm`, `avatar_hair_3.llm`, `avatar_upper_body_3.llm`,
`avatar_lower_body_3.llm`, and `avatar_skirt_3.llm`. Each has an explicit
`reference` attribute in the pinned `avatar_lad.xml` naming its LOD 0 vertex
source. The assets retain separate face sets and selector entries; no
cross-LOD vertex mapping is inferred. Their sizes and SHA-256 values are
recorded in the catalog and below. No pinned eye or eyelashes LOD 3 mapping is
included.

| Pinned asset | Bytes | SHA-256 |
| --- | ---: | --- |
| [`avatar_head_3.llm`](https://github.com/secondlife/viewer/blob/6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7/indra/newview/character/avatar_head_3.llm) | 1,797 | `877049a7ddaabce74e5bed4414aa13085c71c06b13502374bb90e520be72d1cd` |
| [`avatar_hair_3.llm`](https://github.com/secondlife/viewer/blob/6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7/indra/newview/character/avatar_hair_3.llm) | 1,845 | `8e8414703f8800129215e01c90b3ab1827b682c8dcc2b29349df5ebc0e231bcf` |
| [`avatar_upper_body_3.llm`](https://github.com/secondlife/viewer/blob/6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7/indra/newview/character/avatar_upper_body_3.llm) | 4,557 | `e50e97d1a03928f1e5ebabd2737d25d030885296a48e7aa0fea6055f21ada680` |
| [`avatar_lower_body_3.llm`](https://github.com/secondlife/viewer/blob/6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7/indra/newview/character/avatar_lower_body_3.llm) | 2,115 | `d4283f20871fdea044d0602089e7717d7a481187885c23c5cc6d4eee24852eba` |
| [`avatar_skirt_3.llm`](https://github.com/secondlife/viewer/blob/6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7/indra/newview/character/avatar_skirt_3.llm) | 1,191 | `232f11049767ecc3191a0d43075b2d514562669ab724dc8b62355adf544b0069` |
