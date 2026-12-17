# Standalone product status and remaining implementation gaps

The active branch is `Nexus-Development`. Aurora Nexus is being migrated into an Aurora-owned application with a 3ds Max-inspired workflow, `.nexus` projects, one-to-four independent viewports, preserved Aurora features, and Northern Lights Grid Viewer Live Mesh support. The standalone app does not use Blender at runtime.

## Foundation slice completed in source

The standalone shell has shared everyday actions, recent projects, About/help/license access, versioned Preferences with safe-default migration, workspace reset and monitor-aware restoration, local rotating diagnostics, and automatic `.nexus` recovery with a restore path. Model imports parse in isolated worker scenes and commit as one undoable owner-thread transaction. OBJ/STL/DAE exports serialize immutable snapshots off-thread and stage complete outputs before publication. Focused offscreen regressions cover success, undo, project switching during import, asset-preserving recovery, retention limits, Preferences, logs, and export publication.

OBJ, STL, and COLLADA import/export now accept cooperative cancellation tokens and progress callbacks in bounded record/geometry loops. The UI reports measured byte/record progress when available and indeterminate status during phases without a reliable total. Imports remain isolated until owner-thread merge; stale project results are discarded. Exports continue to use staged output and rollback publication, so cancellation does not publish incomplete sets. BLEND, Maya ASCII, glTF/GLB, and 3DS importers still do not support mid-file cancellation. Scene validation/modifier evaluation before export is also not interruptible. The complete suite is source/offscreen verification only; no packaged runtime or visual review was performed for this increment.

## Product requirements still incomplete

The classic map authoring slice and the initial standalone Alice provider boundary are implemented in source and covered by offscreen/fake-provider tests. See the foundation and test reports for exact capabilities. The application is not feature-complete.

The proven Blender-based ChatGPT workspace authorization has been ported to the standalone provider boundary; standalone interactive verification is pending. Keep this preferred sign-in path and never fall back to separately billed API usage. Manual API remains an optional, separately consented provider. Next independent creative priority: standalone rigging and animation, beginning with an Aurora-owned skeleton/skin data model and a small undoable pose/weight workflow. Then continue avatar/clothing, broader interchange fidelity, high-poly qualification, and Live Mesh Viewer interoperability. Current evidence and limitations are in `AURORA_STANDALONE_FOUNDATION.md`, `MODULE_STATUS.md`, `KNOWN_ISSUES.md`, and `TEST_RESULTS.md`.

The legacy application and its Blender runtime remain outside the standalone shell during migration. Packaging, native engine builds, and external/live-grid validation remain subject to the owner's separate authorization. No action workflow, build, package, installer, or release was started for the current foundation increment.
