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
