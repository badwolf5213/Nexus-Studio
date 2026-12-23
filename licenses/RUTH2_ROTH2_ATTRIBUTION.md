# Ruth2 v4 and Roth2 v2 weight data

Nexus Studio includes the shapes, bone names, bind matrices and skin weights of
two open source mesh avatars in a compact form. They are used only to work out
ready-made weights; the bodies are never added to a project.

- **Ruth2 v4** is Copyright 2018 by Shin Ingen and 2020 by Ada Radius:
  <https://github.com/RuthAndRoth/Ruth2>
- **Roth2 v2** (Roth 2.0) is Copyright 2018 by Shin Ingen and 2020 by Ada Radius:
  <https://github.com/RuthAndRoth/Roth2>

The mesh bodies are licensed AGPL-3.0-or-later. The complete text is in
`AGPL-3.0-or-later.txt`. The upstream projects also state:

- The UV maps are CC-BY Linden Lab. The UV maps are not included here.
- The Roth2 mesh head is CC-BY Linden Lab.
- The Avastar rigs contain components licensed CC-BY-3.0 by Machinimatrix.org.
- Fingernails and toenails use a separate license. They are not included here.

Contributors named upstream: Ada Radius, Ai Austin, Chimera Firecaster, Duck
Girl, Elenia Boucher, Fred Beckhusen, Fritigern Gothly, Joe Builder, Kayaker
Magic, Lelani Carver, Leona Morro, Linden Lab, Mike Dickson, Noxluna Nightfire,
Sean Heavy, Serie Sumei, Shin Ingen, Sundance Haiku, and members of the
OpenSimulator Community. This attribution does not imply their endorsement.

## Files

Both data files keep the AGPL-3.0-or-later license of their sources.

| File in `nexus_studio/data` | SHA-256 |
| --- | --- |
| `ruth2_v4_weights.npz` | `a8b06405247fe56f5958046861eaf8fa233300d4f711736d154d1446ce30f203` |
| `roth2_v2_weights.npz` | `ff507cafb7ee42c8c8518f35eaf948e24707d3d9fa64bc0a3f0cfeaac34b306b` |

They were made from these unmodified official files by
`build_files/standalone/make_ready_made_weight_data.py`. Changes: positions and
weights are stored as 32-bit numbers, polygons as triangles, and materials,
normals and UV maps are left out.

Ruth2, revision `2d33007c41a097d30e39b2ee5504bdfe0acce693`, folder `Mesh/Ruth2_v4/DAE`:

| Source file | SHA-256 |
| --- | --- |
| `Ruth2v4.dae` | `734d5885cc26e6a63c3943331302cf11e81c1f4b6ea4d43dd75268a2e94d3f99` |
| `Ruth2v4FeetFlat.dae` | `e2099597494b7c6fd914d865b8981114ff4f3faa78ea21e5192b44ebf2f7f510` |
| `Ruth2v4FeetMedium.dae` | `0ddba9ae7276b30dcec780fb722f67ef9d9dfbda0ba923d8e1ba298cba6f5d18` |
| `Ruth2v4FeetHigh.dae` | `eaa8a321f20d3f7e90577c0d7e62398636edbf060d5433b1d645320a06277158` |

Roth2, revision `8dfb8b200dd6fdeb40358ac4753b01cc2de15bee`, folder `Mesh/DAE`:

| Source file | SHA-256 |
| --- | --- |
| `Roth2-v2-Full_Body-Feet-Hands-Head.dae` | `280cdaf9bc37a5e3310306f8a8870c92751030f64c9f4a7da282402e45fff87c` |
