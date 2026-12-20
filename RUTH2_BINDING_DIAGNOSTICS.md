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

## Second Life skeleton report and four-file Ruth2 evidence - 2026-12-19

Avatar > Skeleton now offers a read-only comparison against the pinned Second Life Viewer `avatar_skeleton.xml` at revision `6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7`. The bundled derived catalog contains 133 bones (26 `base`, 107 `extended`) and 26 collision volumes. Classic comparison folds extended spine intermediates out of the 26-base-joint chain; Bento compares all 133 bones; Fitted Mesh uses the same skeleton reference and reports collision volumes in a separate section. It shows missing/extra names, parent differences, source rest-local transform differences where source matrices exist, and transform provenance. It does not persist the report because it is recomputed from the current skeleton. It never writes to rig data and does not infer bind, inverse-bind, joint offsets, weight ownership, or identity from partial names.

The four current Ruth2 files were inspected read-only; the hashes below identify exactly the bytes examined:

| File | SHA-256 | Actual evidence |
| --- | --- | --- |
| `Ruth2v4.dae` | `734d5885cc26e6a63c3943331302cf11e81c1f4b6ea4d43dd75268a2e94d3f99` | Independent `pycollada` parse: one geometry/controller, 10,708 position vertices, 21,306 triangles across 7 material primitives, 7 materials, 103-joint palette and 23,646 weight entries. Its palette has no duplicate names, and all 103 names occur in the partial fixture armature; the ordered list is also present as shared candidate maps 0 and 1. Its vertex positions match object `Ruth2v4` in `Ruth2v4Dev.blend` in the same index order after the coordinate conversion `(x,y,z) -> (y,-x,z)`, with max component error below `0.00001 m`. The partial-skeleton Blender fixture has no `Ruth2v4` object of this geometry, so this DAE does not identify any of its detached map owners. |
| `Ruth2v4Dev.blend` | `706b22e597a53b064e03ef02865471f4a271d603c268edb7474bef36532037a0` | Current static importer exposes 25 mesh objects, including `Ruth2v4` (10,708 vertices) and `Ruth2v4Body` (6,227 vertices), but imports no skeleton or weights. It has no armature in the data represented by that importer path. The `Ruth2v4.dae` geometry relation is supported by the ordered vertex-coordinate comparison above, not just the names. |
| `Ruth2v4Dev_PartialLindenSkeleton (1).blend` | `ea9c523da81753687c27e15000c77e27ec7f77ecaba7fded0b258a30eaddbdcb` | 18 meshes, a 128-bone armature, 66,406 raw indexed weight records and 18 detached candidate maps per mesh. All 18 remain unresolved; the shared candidate records still lack per-mesh owner pointers. It includes `Ruth2v4Body`, whose 6,227 ordered vertices match `Ruth2v4Body.dae` under the same coordinate conversion within `0.00001 m`. |
| `Ruth2v4Body.dae` | `4be763dc8886c444b2bdbba2560da6e95fb4b70fbb4a51fbd30f4a310ead2695` | Independent parse: one geometry/controller, 6,227 position vertices, 12,338 triangles across 5 material primitives, 5 materials, a 103-joint palette and 12,653 weight entries. The palette has no duplicate names, all 103 names occur in the partial fixture armature, and its ordered joint palette matches candidate maps 0 and 1 on the geometry-matched Blender body. The vertex weights differ on 775 of 6,227 vertices (maximum absolute per-joint weight difference `0.1815635235`), so the DAE does not prove that either detached map is the body's original map. |

Both DAE files parse without errors in independent `pycollada` 0.9.3. The prior import failure (“COLLADA scene contains no supported mesh instances”) was caused by their active visual-scene nodes using `<instance_controller>`, which points to a skin controller whose `<skin source>` then points to the library geometry. The importer now resolves that chain and imports each source geometry as editable static mesh data, including scene transforms, units/up-axis conversion, UV0, and per-face material assignments. The original DAE is embedded byte-for-byte and SHA-256-addressed; each imported object records the opaque controller ID/type, source geometry ID, skeleton-reference IDs, joint-name and weight-row counts, preserved/uninterpreted status, and source-attachment ID. Raw controller arrays remain available only in that original attachment. No skeleton, weights, bind matrices, or animation are interpreted or attached to the imported mesh. Rigged COLLADA preflight/export is blocked for these objects to prevent silent skin-data loss. The geometry converter's static re-export was independently inspected with pycollada on an isolated copy after intentionally removing the opaque-controller guard metadata; this checks geometry/UV/material conversion, not preservation of the original skin controller.

The four-file geometry and weight conclusions above are unchanged: the ordered vertices establish the DAE/Blender geometry relations described in the table, but neither DAE establishes detached map ownership. `Ruth2v4Body.dae` still differs from the geometry-matched body candidate on 775 of 6,227 weighted rows. All 18 partial-fixture Blender meshes remain unresolved. The DAE importer did not bind a mesh, select a weight map, or relax the rigged-export guard.

Focused controller-instance, real-file import, save/reopen, independent parse, existing Ruth2 ownership, and cancellation tests: **38 passed**. Full standalone suite: **439 passed, 0 failed, 0 skipped**. `compileall` and `git diff --check` passed. Independent parsing used pycollada 0.9.3; no desktop visual, Viewer, or grid validation occurred.

For the partial fixture, the pinned Viewer report gives Classic **26/26 names**, no missing names or parent differences, **76 extra non-collision joints**, and **3/26** local transform matches (23 differences). Bento and Fitted Mesh each give **102/133 names**, 31 missing joints, no extra non-collision joints, 2 parent differences, and 3 matching / 97 differing local transforms. The 26 collision-volume transforms are a separate **0/26** match; the narrower supported shape-effect baseline remains unapproved at **0/24**. All 128 imported rest matrices are present; source bind matrices, source inverse binds, explicit joint offsets, and Viewer-reference matrices are absent. This is a structural/rest comparison only, not viewer/grid acceptance. The report does not bind a mesh or modify source weights or embedded source bytes.

Focused compatibility, offscreen UI, fixture, and cross-file checks: **20 passed**. Full standalone suite: **434 passed, 0 failed, 0 skipped**. `compileall` and `git diff --check` passed. `pycollada` structural parsing is independent of Nexus; the four-file comparison does not constitute actual Viewer or grid validation. No interactive desktop review or in-world acceptance occurred.

## Controller-array import update - 2026-12-19

The COLLADA import state described in earlier text above has since advanced: both Ruth2 DAEs now parse their controller-owned joint names, inverse-bind matrices, weight values, and ordered per-vertex index pairs into `.nexus`. The unchanged source remains attached by hash. Each DAE contains 103 joints/matrices and 26 local JOINT root references covering the palette; both have identity bind-shape and instance/wrapper transforms in Z-up meters. This makes the DAE's direct controller-to-own-geometry relation available for explicit Avatar review. The imported DAE objects remain unbound until creator approval; import does not associate their weights with any Blender mesh or detached Blender candidate.

`Ruth2v4Body.dae` was explicitly approved in an isolated test scene, saved/reopened, exported, and read by independent `pycollada` 0.9.3. The output palette, inverse-bind matrices, and per-vertex joint/weight records matched the approved scene. This validates structural conversion only, not in-world deformation or Viewer acceptance. The separate Blender ownership finding remains unchanged: 18 meshes, 18 candidate maps shared per mesh, 324 possible associations, all unresolved; the body DAE weights still differ on 775/6,227 rows from the geometry-matched detached candidate.

Current validation supersedes the earlier static-only DAE import note: each DAE's arrays are parsed into a `.nexus` controller-owned record as well as retained in the unchanged hash-addressed source attachment. Test cases compare names, inverse-bind matrices, weight arrays, and ordered per-vertex index pairs with independent `pycollada` results, then verify the approved body DAE structure after export. Focused controller tests: **9 passed**; combined focused import and binding tests: **20 passed**; offscreen Avatar review regression: **1 passed**; full suite: **443 passed, 0 failed, 0 skipped**. `compileall` and `git diff --check` passed. There was no desktop visual, Viewer, OpenSim, or grid acceptance.

## Creator-approved DAE-to-Blender transfer evidence - 2026-12-20

The exact ordered geometry relationships support a creator-reviewed transfer from each DAE's own approved controller to the corresponding clean, unrigged mesh in `Ruth2v4Dev.blend`:

| DAE controller | Blender mesh | Ordered vertices | Blender polygon faces | Max component residual | Topology check |
| --- | --- | ---: | ---: | ---: | --- |
| `Ruth2v4.dae` | `Ruth2v4` | 10,708 | 10,726 | `5.0103e-6 m` | All DAE triangles map uniquely to the Blender polygon partition |
| `Ruth2v4Body.dae` | `Ruth2v4Body` | 6,227 | 6,182 | `5.0231e-6 m` | All DAE triangles map uniquely to the Blender polygon partition |

The measured proper rigid local transform is approximately `(x,y,z) -> (y,-x,z)`. The transfer validates the source controller's explicit own-geometry approval, palette names and complete controller bind context. It computes target mesh-to-skeleton conversion from that coordinate relationship. The action remains preview-only until creator approval, records `creator_approved_transfer`, is undoable, and persists in `.nexus`. It is deliberately unavailable for the partial-skeleton Body target because that Blender mesh still has unresolved imported maps.

For the partial Blender Body, a read-only source-weight comparison of the DAE against matching-name detached candidates 0 and 1 still finds **775/6,227** differing rows and max absolute joint-weight difference `0.1815635235`. This supports a data comparison only. It does not establish which map originally belonged to the Blender mesh. The other 16 possible maps and all 18 mesh/map association sets remain unresolved.

The normal OpenSim Custom export of the approved transferred Blender mesh independently parses with `pycollada==0.9.3`. Per-mesh palette pruning retains 97 weighted joints from the 103-joint source armature; all used joints and required ancestors remain represented. Weight error is <=`5e-8`, inverse-bind difference <=`2e-6`, geometry <=`2e-6`, UV <=`1e-6`, and material names/face assignments match. This is local parser/math validation only. No new cross-source transfer output has NLG acceptance.

## Controller deformation bind-pose validation - 2026-12-19

The controller review gained a non-approving **Preview Diagnostic Pose** action and a numeric neutral-bind gate. The selected source palette joint is temporarily rotated 15 degrees only if each imported joint global, source inverse bind, and bind-shape matrix cancel to identity within `1e-4`. Restore Preview or Undo cancels the temporary display. Controller arrays, unresolved state, source attachment and project history remain unchanged.

Both real DAEs fail the check: independent `pycollada` 0.9.3 node-hierarchy traversal calculates identical results for `Ruth2v4.dae` and `Ruth2v4Body.dae`: 103 joints checked, 0 within tolerance, max/mean/RMS residual **38.69779968 / 5.89880289 / 10.95567563**; worst is `R_LOWER_ARM`. Nexus and independent calculations agree within `1e-6`. No real deformation result is generated or claimed. The discrepancy's cause and a valid rest/bind reconciliation remain unresolved.

The synthetic two-joint DAE confirms identity, child translation, 90-degree child rotation and multiple-weight blending against manually calculated positions within `1e-8`. It also covers nonidentity inverse binds, mesh-to-skeleton axis conversion, cancellation, stale/malformed data, source immutability, `.nexus` save/reopen, explicit approval, rigged export, independent `pycollada` matrix/weight reading, and geometry reimport. The focused COLLADA controller and offscreen Motion UI regressions ran **45 passed, 0 failed, 0 skipped**; the full standalone suite ran **450 passed, 0 failed, 0 skipped**. No desktop visual, Viewer or grid acceptance occurred.

### Bind-space root-cause trace (2026-12-19)

Both DAE sources have 103 inverse-bind records; raw XML and `pycollada` agree within `9.1e-7` per component. Exact Name-array values resolve to matching node `id` and `sid`; the raw XML hierarchy, `pycollada`, and Nexus global joint transforms agree within `1e-7`. Both files state Z-up, meter scale 1, identity bind-shape, and identity controller-instance transforms. Their 26 controller skeleton references resolve to JOINT roots covering the palette. Transposing the source inverse-bind records does not make any joint pass. Raw `JM * IBM * BSM` residuals in each file are max/mean/RMS `38.6978 / 5.89880285 / 10.95567557`, with 0/103 within `1e-4`. `R_LOWER_ARM` has scene global translation `(0, -0.1, 0)` and source inverse-bind translation `(0.902143, 2.8257, -38.6978)`; the product's Z translation residual is `-38.6978`. The per-joint products are not one constant offset. Evidence therefore rules out a demonstrated Nexus matrix transpose, palette order, axis/unit conversion, bind-shape, controller placement, or single common root-transform bug. It does not establish why source inverse binds disagree with their own visual-scene joint transforms; exporter-specific bind semantics or missing source bind context remain possible but unproven. The preview guard remains intact. The UI diagnostic now reports those worst-joint inputs instead of only the scalar maximum. See the root-cause section in `TEST_RESULTS.md` for regression counts.

## COLLADA NLG-accepted source controller round trip (2026-12-20)

The earlier 0/103 comparison used the active visual-scene pose as if it were the bind pose. That conclusion is withdrawn: source inverse binds define their controller bind context and need not cancel the currently displayed visual-scene transforms. Nexus stores a separate per-binding controller bind context for the currently supported Ruth2 source subset without overwriting imported rest transforms or source matrices. The high active-scene residual is retained as diagnostic data.

For a creator-approved, unchanged controller from `Ruth2v4.dae` or `Ruth2v4Body.dae`, OpenSim Custom export writes the attached, SHA-256-verified source DAE byte-for-byte when geometry/controller fingerprints, approval, neutral preview state, and indexed weights still match. Both real round-trip tests pass save/reopen and independent `pycollada` parsing; source bytes and all controller/geometry structures are identical. This path does not merge or map DAE weights into either Blender source. The Blender weight ownership finding remains unresolved. Edited/newly-authored rig export continues through the ordinary exporter, covered by separate analytic tests. The original DAEs are user-confirmed NLG fixtures. Nikki later reported that both exact Nexus-produced edited-controller files, `Ruth2v4Body_Nexus_WeightEdit.dae` and `Ruth2v4_Nexus_WeightEdit.dae`, were uploaded and worked rigged in NLG. These reports cover those two outputs only; they do not establish universal Avastar compatibility, full Viewer parity, or fitted-clothing compatibility.

Validation: focused controller/offscreen UI suite **53 passed, 0 failed, 0 skipped**; full standalone suite **458 passed, 0 failed, 0 skipped**; `compileall` and final `git diff --check` passed. The four Ruth2 files were used read-only. No desktop or live-grid validation was performed.

## Edited real-controller export verification (2026-12-20)

The normal OpenSim Custom serializer was exercised on in-memory, explicitly approved copies of `Ruth2v4.dae` and `Ruth2v4Body.dae` after one deterministic `0.01` active weight-row edit each. The byte-preserving path was proven ineligible for these edits. Export retained all 103 source joint names in palette order and exact hierarchy parent relationships; raw XML skeleton references resolved. Source inverse-bind matrices matched within `1e-6`; `pycollada` weight-row comparison maximum error was `3.0143e-8` and `2.9969e-8`, with all unrelated rows exact. Geometry and UV errors were bounded by `2e-6` and `1e-6`, respectively; material names and per-material face counts matched exactly. Independent neutral bind residual was <=`1e-6`, and the 15-degree pelvis diagnostic deformation matched Nexus within `1e-5` at every vertex.

The edit survived `.nexus` save/reopen. Undo/redo and Restore Original changed the editable binding layer while the original controller arrays/source baseline remained unchanged. The 103-joint palette and controller-derived output hierarchy are used only when the source controller and approval are still current. Conflicting contexts or weights outside the reviewed source palette are rejected. This paragraph records structural and numerical output validation. Nikki subsequently reported user-level NLG acceptance of both named Nexus-generated edited-controller files; no general Viewer parity or fitted-clothing claim follows. Original byte-preserving DAE tests still pass separately. Ruth2 Blender map ownership remains unresolved, and `Ruth2v4Dev.blend` has no armature.

Focused tests: **54 passed, 0 failed, 0 skipped**. Full standalone tests: **459 passed, 0 failed, 0 skipped**. `compileall` and `git diff --check` passed; desktop UI and Viewer/grid acceptance were not performed.


## Failed NLG DAE-to-Blender transfer and correction (2026-12-20)

Nikki reports that `Test Output/Ruth2v4Body_CreatorApprovedTransfer/Ruth2v4Body_CreatorApprovedTransfer.dae` failed NLG acceptance: the upload preview showed a sharply distorted arm and the worn body had grossly elongated limb geometry. Its prior verification report now records this failure; the DAE and saved project are preserved unchanged.

Raw XML and independent `pycollada==0.9.3` comparisons establish the cause in the cross-source export path. The DAE-to-Blender correspondence is an approximately 90-degree local-axis rotation. The failed exporter wrote the Blender-local geometry without applying the recorded target-to-controller transform, while retaining source-controller inverse binds and weights. The failed geometry differs from the source DAE by up to `0.686895795 m` in direct coordinates. The export also failed to carry the stored controller bind-global context: it emitted 25 weighted palette joints, 25 joint nodes and 23 skeleton references, while the accepted output has the complete 103-name palette and 26 references. The 25 weighted names and their vertex indices were semantically consistent; palette pruning alone is not established as the cause. The related exporter branch omitted both source-frame geometry conversion and bind-context preservation.

An independent file-based LBS calculation with a 15-degree `L_LOWER_ARM` pose found accepted-versus-failed pose-displacement max difference `4.10281201 m`, mean Euclidean difference `0.199925 m`, RMS `0.820279 m`. This is mathematical comparison of file data, not a viewer test.

The OpenSim Custom exporter now validates the persisted source controller approval, source/controller/binding fingerprints, original DAE attachment hash, bind-shape, object transforms and recomputed ordered geometry correspondence. For this transfer kind it serializes geometry in the DAE controller frame and preserves the exact 103-name source palette plus the controller-derived hierarchy. Stale or unsupported transfer contexts fail closed.

A corrected candidate is saved separately at `Test Output/Ruth2v4Body_CreatorApprovedTransfer_Corrected/`. It was saved/reopened as `.nexus`, exported through the normal serializer, and independently parsed. Positions differ from source ordered geometry by <=`5.0068e-6 m`; inverse binds are exact and all 103 exported global bind transforms match saved controller context within `4.7511e-9` (test tolerance `1e-7`). The palette and 26 skeleton references match the accepted output. In the same 15-degree diagnostic calculation, accepted-versus-corrected pose-displacement max difference is `7.3385e-8 m`, mean `1.7253e-9 m`, RMS `7.6776e-9 m`; this small difference includes the accepted file's prior one-row weight edit, which the corrected candidate intentionally does not include. Weights match the transferred layer within `5e-8`; raw source-row normalization difference is <=`1.0133e-6` (tolerance `2e-6`). UV, materials and face assignments pass independent checks.

Nikki subsequently reported that this exact corrected Body transfer DAE uploaded to NLG and worked perfectly rigged. This is user-reported NLG acceptance of that exact file only, separate from parser/numerical evidence. Ruth2 Blender candidate-map ownership remains unresolved.

The correction is covered by the focused real-controller regression (2 passed) and the full standalone suite (462 passed, 0 failed, 0 skipped). Those regression and independent file-data checks are separate from Nikki's later user-reported NLG acceptance of the corrected Body file.

The full-avatar DAE at `Test Output/Ruth2_CreatorApprovedTransfer_FullAvatar/Ruth2_CreatorApprovedTransfer_FullAvatar.dae` has SHA-256 `3D78068041FCEE35544D90E9DFD58D61ED3D2EA804F25265F5120E31A536D7F0`. Correspondence: 10,708 ordered vertices, max residual `5.01025556e-6 m` (tolerance `1e-5 m`). Independent `pycollada==0.9.3` validation found 103 palette names in source order, all 103 palette joints and ancestors, 26 skeleton references, inverse-bind max error `9.06372e-7` (tolerance `2e-6`), geometry max error `4.99977e-6 m`, weight max error `3.01428e-8`, normalized rows, and matching UV/material face assignments. Nikki reports that this exact DAE uploaded to NLG and works rigged in-world; Nikki supplied a screenshot showing the avatar worn correctly. This is user-reported acceptance, distinct from the parser/numerical checks. Transfer used explicitly approved DAE controller weights on geometry-matched Blender geometry and does not establish original Blender map ownership. The matching Blender mesh has no armature or unresolved weight layer; no candidate Blender weights were substituted. This acceptance does not establish universal Avastar compatibility, fitted-clothing compatibility, or complete Viewer parity.
