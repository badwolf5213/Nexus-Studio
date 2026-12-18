# Standalone product status and remaining implementation gaps

The active branch is `Nexus-Development`. Aurora Nexus is being migrated into an Aurora-owned application with a 3ds Max-inspired workflow, `.nexus` projects, one-to-four independent viewports, preserved Aurora features, and Northern Lights Grid Viewer Live Mesh support. The standalone app does not use Blender at runtime.

## Foundation slice completed in source

The standalone shell has shared everyday actions, recent projects, About/help/license access, versioned Preferences with safe-default migration, workspace reset and monitor-aware restoration, local rotating diagnostics, and automatic `.nexus` recovery with a restore path. Model imports parse in isolated worker scenes and commit as one undoable owner-thread transaction. OBJ/STL/DAE exports serialize immutable snapshots off-thread and stage complete outputs before publication. Focused offscreen regressions cover success, undo, project switching during import, asset-preserving recovery, retention limits, Preferences, logs, and export publication.

OBJ, STL, and COLLADA import/export now accept cooperative cancellation tokens and progress callbacks in bounded record/geometry loops. The UI reports measured byte/record progress when available and indeterminate status during phases without a reliable total. Imports remain isolated until owner-thread merge; stale project results are discarded. Exports continue to use staged output and rollback publication, so cancellation does not publish incomplete sets. BLEND, Maya ASCII, glTF/GLB, and 3DS importers still do not support mid-file cancellation. Scene validation/modifier evaluation before export is also not interruptible. The complete suite is source/offscreen verification only; no packaged runtime or visual review was performed for this increment.

## Product requirements still incomplete

### Latest native rigging / animation increment (2026-12-18)

Added playback controls, up to three test-animation slots, keyframe inspection/editing, and transient animation preview on top of the native `.nexus` clip model. The `Aurora_Rig_03.blend` relationship data supports verified binding of 19 meshes and 208 bones; a synthetic two-key clip deforms a real weighted mesh and the rig/clip/source survive `.nexus` round-trip. The Ruth2 fixture does not currently bind: group roots are detached with differing index maps and some meshes lack armature modifiers. Its previous reported deformation was not supported and is withdrawn. Next, resolve this file using explicit per-mesh ownership data or a user-directed binding/map workflow; do not correlate chains by block order. See `TEST_RESULTS.md`.

Next highest-value rigging work: implement explicit per-mesh skeleton/group-map resolution for detached `.blend` group chains, preserve original weight tables through the resolution step, and test Ruth2 deformation rather than assuming its serialized block order is an ownership link. Then add motion export (BVH first) and extend rigged DAE preflight/export only when source bind/joint semantics and target limits can be represented. Continue interchange fidelity against the format matrix in `AURORA_STANDALONE_FOUNDATION.md`; `.max`, `.fbx`, `.mb`, STEP and USD readers remain unavailable. Preserve exact source data but label archived-only components honestly.

The classic map authoring slice and the initial standalone Alice provider boundary are implemented in source and covered by offscreen/fake-provider tests. See the foundation and test reports for exact capabilities. The application is not feature-complete.

The proven Blender-based ChatGPT workspace authorization remains protected; standalone interactive verification is pending. The standalone Motion tab now has playback UI and key editing tested offscreen. Actual Avastar/Bento behavior, Ruth2 binding, rigged DAE target behavior, animation export, high-poly deform performance, and visual acceptance remain incomplete. Continue with verified mesh-to-skeleton binding first. Current evidence is in `AURORA_STANDALONE_FOUNDATION.md` and `TEST_RESULTS.md`.

The legacy application and its Blender runtime remain outside the standalone shell during migration. Packaging, native engine builds, and external/live-grid validation remain subject to the owner's separate authorization. No action workflow, build, package, installer, or release was started for the current foundation increment.
