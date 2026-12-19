# Ruth2 binding evidence inventory

Inspection date: 2026-12-19. The repository fixture below is the authoritative available real-world Blender test asset. This is a local-source diagnostic, not a binding certification.

## Source file and skeleton

| Property | Observed value |
| --- | --- |
| Fixture | `Test Files/Ruth2v4Dev_PartialLindenSkeleton (1).blend` |
| Size | 11,321,928 bytes |
| SHA-256 | `ea9c523da81753687c27e15000c77e27ec7f77ecaba7fded0b258a30eaddbdcb` |
| Imported mesh objects | 18 |
| Imported armature objects | 1, `Ruth2v4Dev_PartialLindenSkeleton (1)` |
| Imported bones | 128 |
| Operational mesh bindings after import | 0 |
| Source object-to-armature relations | 12 Armature modifiers; 6 direct armature-parent links |
| Armature custom data noted by prior SDNA inspection | OpenSim `osl_object_linden_skeleton` descriptor (133 reference bones, 26 collision-volume definitions) |
| Raw influence records retained | 66,406; no duplicate group indices were observed in this file |
| Mesh totals | 38,057 vertices; 40,668 faces |
| Candidate sets | 18 detached map records are exposed for each mesh: 324 possible mesh/map pairings |
| Distinct ordered group-map contents | 13 of the 18 detached map records |
| Original source attachment | Retained in `.nexus`; the source hash above identifies the inspected file |

## Per-mesh inventory

All vertices in these meshes have at least one stored indexed weight. The “armature link” column confirms only the source mesh-to-skeleton relationship. The Blender per-mesh `defbase.first` group-map pointer is missing for every listed mesh, so none has source-authoritative weight-map ownership.

| Source mesh object | Vertices | Faces | Source armature link | Candidate maps | Binding result |
| --- | ---: | ---: | --- | ---: | --- |
| `Ruth2v4Body` | 6,227 | 6,182 | Armature parent | 18 | Unresolved |
| `Ruth2v4BusinessBody` | 6,227 | 6,182 | Armature parent | 18 | Unresolved |
| `Ruth2v4EyeBall_L` | 145 | 272 | Armature modifier | 18 | Unresolved |
| `Ruth2v4Eyeball_R` | 145 | 272 | Armature modifier | 18 | Unresolved |
| `Ruth2v4Eyelashes` | 102 | 60 | Armature modifier | 18 | Unresolved |
| `Ruth2v4FeetFlat` | 2,018 | 2,002 | Armature parent | 18 | Unresolved |
| `Ruth2v4FeetFlatToenails` | 1,624 | 1,710 | Armature modifier | 18 | Unresolved |
| `Ruth2v4FeetHigh` | 2,444 | 2,430 | Armature parent | 18 | Unresolved |
| `Ruth2v4FeetHighToenails` | 1,590 | 1,666 | Armature modifier | 18 | Unresolved |
| `Ruth2v4FeetMedium` | 2,488 | 2,480 | Armature parent | 18 | Unresolved |
| `Ruth2v4FeetMedToenails` | 1,624 | 1,710 | Armature modifier | 18 | Unresolved |
| `Ruth2v4FingernailsLong` | 2,010 | 3,900 | Armature modifier | 18 | Unresolved |
| `Ruth2v4FingernailsMed` | 1,630 | 1,748 | Armature modifier | 18 | Unresolved |
| `Ruth2v4FingernailsOval` | 2,150 | 2,220 | Armature modifier | 18 | Unresolved |
| `Ruth2v4FingernailsPointed` | 1,640 | 1,780 | Armature modifier | 18 | Unresolved |
| `Ruth2v4FingernailsShort` | 1,412 | 1,488 | Armature modifier | 18 | Unresolved |
| `Ruth2v4Hands` | 3,052 | 3,032 | Armature parent | 18 | Unresolved |
| `Ruth2v4Head` | 1,529 | 1,534 | Armature modifier | 18 | Unresolved |

The total raw indexed influences above are retained alongside a legacy aggregate view used by the existing skin evaluator. Raw per-vertex record order and duplicate group-index records are now retained so diagnostics can detect a duplicate or conflicting source record instead of treating it as unremarkable. The supplied Ruth2 file has no duplicate raw records; a synthetic regression confirms duplicates block preview and survive serialization.

## Source relationship reinspection - 2026-12-19

The current importer was rerun against the replacement fixture and each imported object's retained source identifiers and candidate evidence were examined. All 18 unique mesh object records point to the same exact source armature object record (`blend-object:2545df99d08`): 12 links are Armature modifiers and 6 are armature parenting. This proves the mesh-to-skeleton relationship, not the mesh-to-weight-map relationship. The 18 mesh objects and their 18 mesh-data records are individually distinct, while every object's candidate set references the same 18 detached group-list records. There are 13 distinct ordered name-map contents among those records.

Every candidate group name maps exactly to an imported bone name, including all candidate maps for every mesh. This is strong structural correspondence only. Blender's per-object `defbase.first` pointer is absent, so none of the maps can be assigned to a mesh from the available source links. The OpenSim `osl_object_linden_skeleton` descriptor identifies the skeleton family but carries no per-mesh weight-map ownership. The imported skeleton also has no recognized source bind matrix or explicit joint-position offset, and its collision-volume transforms match 0/24 Viewer baselines. No Viewer baseline is applied.

The real-asset regression now asserts the exact link counts and shared armature record ID, distinct object/data IDs, identical candidate-record sets, 13 unique map contents, exact-name correspondence without ownership, missing owner evidence on all 324 candidates, unchanged raw records and embedded source bytes after `.nexus` save/reopen, 0/24 baseline status, absent source bind/offset records, and rigged DAE preflight rejection while unresolved. Avatar > Resolve Imported Skin now reports when the same detached candidate-record set appears on multiple unresolved meshes, while explicitly stating that repetition is not ownership evidence. Synthetic tests continue to cover explicit user approval, stale fingerprints, malformed weights, undo/redo and review-state persistence. These checks establish safe reporting and preservation; no original Ruth2 map ownership is proven.

## Creator-directed review and batch approval - 2026-12-19

The Avatar review UI now lists each unresolved mesh/candidate-map pair, current review status, and evidence summary. A creator may select a single row or explicitly select several rows for one shared assignment. Detached preview computes proposed per-mesh deformation and reports affected pairs and displacement metrics without applying geometry, weights, or bindings. Multi-mesh preview is accepted only when the selected meshes use the same ordered map and complete bone mapping. A separate confirmation is required to apply; the batch validates all candidate fingerprints before changing any mesh and is committed as one undoable operation. Decision records carry `creator_confirmed_batch`, preserving the distinction from source evidence. Cancel leaves the scene unchanged; changed geometry, maps, skeleton, mapping, or scene generation invalidates approval. Any still-unresolved mesh remains blocked from rigged DAE export.

The actual Ruth2 fixture remains completely unresolved; the synthetic offscreen workflow fixture exercises explicit single/shared assignments, preview isolation, cancellation, approval, undo/redo, save/reopen, stale rejection and malformed requests. No synthetic map is claimed to be Ruth2's original mapping.

Focused tests: `test_ruth2_binding_diagnostics` **10 passed** and the new offscreen multi-mesh UI test **1 passed**. Full standalone suite: **427 passed, 0 failed, 0 skipped**. No real Ruth2 COLLADA export/parser check, interactive desktop review, or Viewer/grid test occurred.

## Evidence classification

| Evidence | Classification | What it establishes |
| --- | --- | --- |
| Direct Blender Armature modifier or armature-parent pointer | Strong structural, non-authoritative for map ownership | Which armature is associated with the mesh |
| Exact source group-name to skeleton-bone-name match | Structural correspondence | A proposed group-to-bone name map is syntactically plausible |
| Similar object/group names, map order, block order, shared vertex counts, or plausible pose | Weak or non-evidence | None can identify the original detached map owner |
| Per-mesh vertex-group-list head | Missing in this fixture | No source-authoritative mesh-to-map relationship can be recovered |

The importer found 18 detached group-list roots for 18 mesh objects. Their presence/count is structural only: the source has no field associating an individual detached root with a particular mesh. Thirteen different ordered name maps occur among those records, with some duplicate contents. Block order and group-name similarity are therefore not used to select an owner.

For a provisional diagnostic only, candidate map 1 for `Ruth2v4Body` contains 103 groups and all 103 names match the imported skeleton by exact case-insensitive name. Using that unapproved candidate, a copied rig with the mapped `L_LOWER_LEG` bone translated by 0.02 m moved 611 of 6,227 body vertices; maximum / mean / RMS displacement was 0.0200004 m / 0.00146983 m / 0.00512691 m. The live scene remained unbound and unchanged. This demonstrates that the candidate mapping can be evaluated by the skinning engine; it cannot identify whether this map originally belonged to Ruth2v4Body.

## Resolver behavior and limits

- Candidate IDs include the source Blender block-record address and a content hash, scoped to this embedded source file; duplicate map contents remain distinct records.
- A selected skeleton and map produce a structured diagnostic with weighted/uncovered vertices, unmatched names, malformed indices, nonfinite or nonpositive data, duplicate raw records, palette size, evidence class, contradictions, and a preview/approval eligibility flag.
- The preview is labeled provisional. A nontrivial deformation is diagnostic evidence only and is not proof of source authorship.
- Approval is a user decision, saved with the evidence snapshot and exact reviewed fingerprint. It does not replace the unresolved source records or alter their raw weights. Preview-time changes to geometry, raw weights/maps, skeleton, or mapping invalidate approval.
- Rejection is recorded. “Return to Unresolved” removes an approved operational bind, restores the bind geometry, and keeps the imported records. All decisions use undo/redo and persist in `.nexus`.
- An unresolved Ruth2 mesh is rejected by rigged DAE export. This increment does not export an arbitrarily chosen Ruth2 candidate.

No independent creator-provided ownership manifest was present in this local fixture. A creator can explicitly approve a candidate for their own continued work, but that remains user-confirmed mapping, not proof of the original Ruth2 authorship. No viewer/grid, desktop visual, or real Ruth2 DAE export validation occurred.
