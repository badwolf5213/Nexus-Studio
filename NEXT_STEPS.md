# Standalone product status and remaining implementation gaps

The active branch is `Nexus-Development`. Aurora Nexus is being migrated into an Aurora-owned application with a 3ds Max-inspired workflow, `.nexus` projects, one-to-four independent viewports, preserved Aurora features, and Northern Lights Grid Viewer Live Mesh support. The standalone app does not use Blender at runtime.

## Foundation slice completed in source

The standalone shell has shared everyday actions, recent projects, About/help/license access, versioned Preferences with safe-default migration, workspace reset and monitor-aware restoration, local rotating diagnostics, and automatic `.nexus` recovery with a restore path. Model imports parse in isolated worker scenes and commit as one undoable owner-thread transaction. OBJ/STL/DAE exports serialize immutable snapshots off-thread and stage complete outputs before publication. Focused offscreen regressions cover success, undo, project switching during import, asset-preserving recovery, retention limits, Preferences, logs, and export publication.

OBJ, STL, and COLLADA import/export now accept cooperative cancellation tokens and progress callbacks in bounded record/geometry loops. The UI reports measured byte/record progress when available and indeterminate status during phases without a reliable total. Imports remain isolated until owner-thread merge; stale project results are discarded. Exports continue to use staged output and rollback publication, so cancellation does not publish incomplete sets. BLEND, Maya ASCII, glTF/GLB, and 3DS importers still do not support mid-file cancellation. Scene validation/modifier evaluation before export is also not interruptible. The complete suite is source/offscreen verification only; no packaged runtime or visual review was performed for this increment.

## Product requirements still incomplete

### Latest native rigging / animation increment (2026-12-18)

Added playback controls, up to three test-animation slots, keyframe inspection/editing, and transient animation preview on top of the native `.nexus` clip model. The `Aurora_Rig_03.blend` relationship data supports verified binding of 19 meshes and 208 bones; a synthetic two-key clip deforms a real weighted mesh and the rig/clip/source survive `.nexus` round-trip. Ruth2's detached maps are now preserved and exposed through an explicit per-mesh review/binding workflow; no source pointer identifies the original map association, so automatic correctness remains unverified. See `TEST_RESULTS.md`.

The explicit per-mesh skeleton/group-map resolution workflow is now implemented; retain the requirement for creator or authoritative source confirmation before describing any Ruth2 candidate as the original mapping. The next rigging slice is extending native bind/joint semantics from authoritative Avastar/Bento reference data, followed by BVH export and classic DAE round-trip coverage. Continue interchange fidelity against the format matrix in `AURORA_STANDALONE_FOUNDATION.md`; `.max`, `.fbx`, `.mb`, STEP and USD readers remain unavailable. Preserve exact source data but label archived-only components honestly.

The classic map authoring slice and the initial standalone Alice provider boundary are implemented in source and covered by offscreen/fake-provider tests. See the foundation and test reports for exact capabilities. The application is not feature-complete.

The proven Blender-based ChatGPT workspace authorization remains protected; standalone interactive verification is pending. The standalone Motion tab now has playback UI and key editing tested offscreen. Actual Avastar/Bento behavior, source-confirmed Ruth2 map associations, rigged DAE target behavior, animation export, high-poly deform performance, and visual acceptance remain incomplete. Obtain authoritative map ownership data and extend the verified bind semantics before claiming avatar compatibility. Current evidence is in `AURORA_STANDALONE_FOUNDATION.md` and `TEST_RESULTS.md`.

The legacy application and its Blender runtime remain outside the standalone shell during migration. Packaging, native engine builds, and external/live-grid validation remain subject to the owner's separate authorization. No action workflow, build, package, installer, or release was started for the current foundation increment.
# Current rigging backlog (2026-12-18)

1. **Qualify imported avatar binding against source ground truth.** Ruth2's mesh-to-armature parent pointers are present, but the per-mesh vertex-group roots are absent and detached maps differ. The new Avatar > Resolve Imported Skin workflow preserves weights, allows map/bone review and preview, and commits an undoable binding. Obtain authoritative Ruth2/Avastar mapping metadata or creator-approved mapping for every mesh before calling its bind correct.
2. **Represent and export complete bind semantics.** The current rig model derives inverse binds from rest transforms and does not encode Avastar custom joint offsets/bind-pose metadata. Extend the model and serialization only with verified semantics; expand DAE export for Bento/fitted/custom rigs after independently validated target conventions exist.
3. **Animation interchange.** Native clip playback and edit are present. BVH export/reimport comparison and any OpenSim `.anim` pathway are not implemented.
4. **Real acceptance.** Run a real graphical source-app review and target viewer/grid DAE deformation check only when authorized. Offscreen results are not visual or in-world verification.

Continue afterward with FBX, MAX, Maya Binary, STEP and USD backends, plus the known Blender feature-fidelity gaps. Keep original source attachments as recovery only, not as functional support claims.
