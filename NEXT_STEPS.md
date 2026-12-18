# Standalone product status and remaining implementation gaps

The active branch is `Nexus-Development`. Aurora Nexus is being migrated into an Aurora-owned application with a 3ds Max-inspired workflow, `.nexus` projects, one-to-four independent viewports, preserved Aurora features, and Northern Lights Grid Viewer Live Mesh support. The standalone app does not use Blender at runtime.

## Foundation slice completed in source

The standalone shell has shared everyday actions, recent projects, About/help/license access, versioned Preferences with safe-default migration, workspace reset and monitor-aware restoration, local rotating diagnostics, and automatic `.nexus` recovery with a restore path. Model imports parse in isolated worker scenes and commit as one undoable owner-thread transaction. OBJ/STL/DAE exports serialize immutable snapshots off-thread and stage complete outputs before publication. Focused offscreen regressions cover success, undo, project switching during import, asset-preserving recovery, retention limits, Preferences, logs, and export publication.

OBJ, STL, and COLLADA import/export now accept cooperative cancellation tokens and progress callbacks in bounded record/geometry loops. The UI reports measured byte/record progress when available and indeterminate status during phases without a reliable total. Imports remain isolated until owner-thread merge; stale project results are discarded. Exports continue to use staged output and rollback publication, so cancellation does not publish incomplete sets. BLEND, Maya ASCII, glTF/GLB, and 3DS importers still do not support mid-file cancellation. Scene validation/modifier evaluation before export is also not interruptible. The complete suite is source/offscreen verification only; no packaged runtime or visual review was performed for this increment.

## Product requirements still incomplete

### Latest native rigging / animation increment (2026-12-18)

Added playback controls, up to three test-animation slots, keyframe inspection/editing, and transient animation preview on top of the native `.nexus` clip model. The `Aurora_Rig_03.blend` relationship data supports verified binding of 19 meshes and 208 bones; a synthetic two-key clip deforms a real weighted mesh and the rig/clip/source survive `.nexus` round-trip. Ruth2's detached maps are now preserved and exposed through an explicit per-mesh review/binding workflow; no source pointer identifies the original map association, so automatic correctness remains unverified. See `TEST_RESULTS.md`.

The explicit per-mesh skeleton/group-map resolution workflow is implemented; retain the requirement for creator or authoritative source confirmation before describing any Ruth2 candidate as the original mapping. Profile-aware Bento/Fitted DAE source output and a selected-clip Second Life `.anim` writer are implemented, but external parser/viewer/grid validation remains outstanding. Next rigging work: compare real source bind/joint semantics and add BVH export. Continue interchange fidelity against the format matrix in `AURORA_STANDALONE_FOUNDATION.md`; `.max`, `.fbx`, `.mb`, STEP and USD readers remain unavailable. Preserve exact source data but label archived-only components honestly.

The classic map authoring slice and the initial standalone Alice provider boundary are implemented in source and covered by offscreen/fake-provider tests. See the foundation and test reports for exact capabilities. The application is not feature-complete.

The proven Blender-based ChatGPT workspace authorization remains protected; standalone interactive verification is pending. The standalone Motion tab has playback UI, key editing, and `.anim` file generation tested offscreen. Actual Avastar/Bento behavior, source-confirmed Ruth2 map associations, rigged DAE target behavior, `.anim` viewer acceptance, BVH export, high-poly deform performance, and visual acceptance remain incomplete. Obtain authoritative map ownership data before claiming Ruth2 binding correctness. Current evidence is in `AURORA_STANDALONE_FOUNDATION.md` and `TEST_RESULTS.md`.

The legacy application and its Blender runtime remain outside the standalone shell during migration. Packaging, native engine builds, and external/live-grid validation remain subject to the owner's separate authorization. No action workflow, build, package, installer, or release was started for the current foundation increment.
# Current rigging backlog (2026-12-18)

Independent parser-backed tests now cover synthetic rigged DAE output for Classic, Bento, Fitted, and OpenSim profiles, including a controlled deformation calculation. The following remain the active priorities: (1) safely design explicit, export-only four-influence reduction with measured deformation deltas and approval; (2) obtain/reference an independent `.anim` decoder and implement interoperable BVH export with documented axis semantics; (3) model Avastar bind/rest/joint-offset distinctions from real authoritative fixtures; (4) complete a viewer-authorized DAE/animation acceptance pass. Do not label the synthetic parser tests as Avastar or in-world qualification.

The latest source increment adds profile-aware Classic/Bento/Fitted/OpenSim DAE preflight/export and per-mesh joint palettes. It preserves supported rest/inverse-bind matrices and enforces the 110 weighted-joint and four-influence target limits without dropping data. Focused tests are included; there has been no independent parser, Avastar, viewer, grid, or visual GUI verification. Do not represent this as completed in-world compatibility.

1. **Verify bind and joint semantics on real sources.** Supplied inverse-bind/rest matrices now flow to rigged DAE, but Avastar joint offsets and distinct bind/rest pose behavior need numerical comparison against the user's real files and an independent implementation. Ruth2 per-mesh group ownership still requires authoritative or creator-confirmed resolution.
2. **Validate and extend animation interchange.** A bounded Second Life `.anim` writer exists for one selected clip, with source-level format decoding only. Add independent parser/viewer comparison and BVH export; preserve unsupported scale, constraints, and batch-export limits as explicit warnings.
3. **Validate Bento and fitted DAE externally.** Parse generated files with an independent COLLADA implementation; compare per-mesh joint palettes, matrices, and deformation, then use a viewer/grid acceptance test only with authorization. Test multiple meshes sharing one skeleton and fitted collision-volume behavior.
4. **Real acceptance.** Run desktop Avatar UI review and an authorized target viewer/grid DAE deformation check. Offscreen tests do not establish visual or in-world behavior.

Continue afterward with FBX, MAX, Maya Binary, STEP and USD backends, plus the known Blender feature-fidelity gaps. Keep original source attachments as recovery only, not as functional support claims.
