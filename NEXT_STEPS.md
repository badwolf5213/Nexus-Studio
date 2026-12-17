# Standalone product status and remaining implementation gaps

The active branch is `Nexus-Development`. Aurora Nexus is being migrated into an Aurora-owned application with a 3ds Max-inspired workflow, `.nexus` projects, one-to-four independent viewports, preserved Aurora features, and Northern Lights Grid Viewer Live Mesh support. The standalone app does not use Blender at runtime.

## Foundation slice completed in source

The standalone shell has shared everyday actions, recent projects, About/help/license access, versioned Preferences with safe-default migration, workspace reset and monitor-aware restoration, local rotating diagnostics, and automatic `.nexus` recovery with a restore path. Model imports parse in isolated worker scenes and commit as one undoable owner-thread transaction. OBJ/STL/DAE exports serialize immutable snapshots off-thread and stage complete outputs before publication. Focused offscreen regressions cover success, undo, project switching during import, asset-preserving recovery, retention limits, Preferences, logs, and export publication.

Import parsers and export serializers cannot be interrupted mid-file by the current implementations. Cancel keeps the interface responsive and discards staged output after the current read/write returns. The full suite is source/offscreen verification only; no packaged runtime or visual review was performed for this increment.

## Product requirements still incomplete

The standalone application is not feature-complete. Alice and its provider authentication are not connected to this shell. Rigging, animation, avatar/clothing workflows, advanced traditional texture authoring, remaining import/export formats and fidelity, production-scale interactive high-poly performance, and Live Mesh Viewer interoperability still require implementation or direct validation. Current detailed feature state is in `AURORA_STANDALONE_FOUNDATION.md`, `MODULE_STATUS.md`, and `KNOWN_ISSUES.md`.

The legacy application and its Blender runtime remain outside the standalone shell during migration. Packaging, native engine builds, and external/live-grid validation remain subject to the owner's separate authorization. No action workflow, build, package, installer, or release was started for the current foundation increment.
