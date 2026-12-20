# Nexus Studio Avatar, Clothing and Animation Studio

This document tracks the Avatar Studio source work. Source implementation does not mean runtime verification or OpenSimulator compatibility certification. The existing Blender animation system, Nexus rigged/fitted COLLADA exporter and read-only rig preflight remain the underlying systems.

## Implemented in source

- A toggleable Avatar Studio module with a dependency on Modeling.
- A separate `Avatar Studio` workspace created by duplicating the current workspace, plus a dedicated Avatar sidebar panel.
- Explicit selection of the current avatar armature, including discovery from a selected mesh's Armature modifier.
- A structural skeleton summary (bone count, root count and `mPelvis` presence), clearly labeled as non-certifying.
- A local versioned skeleton library. It writes armature data only to a separate `.blend` package with a sidecar record for version, source/license note, profile label, rest-bone records and SHA-256 checksum. Import validates bounded package/metadata sizes, the checksum and bone records, then appends a separate armature without replacing the current rig. Users can select a preferred default and compare installed versions for added/removed bones, hierarchy, rest transform and deform-flag changes.
- A confirmed â€œCreate Avatarâ€ setup from the preferred local version. It creates a Recovery Manager checkpoint first, appends the skeleton armature without replacing existing objects and records skeleton ID, version and checksum on the project Scene. This creates an armature starting point only; it does not create a body mesh or certify platform compatibility.
- Exactly three project-persistent animation slots. Each has an editable name, Blender Action assignment, playback speed and loop setting. Slot data is stored on the current Scene and survives when the `.blend` is saved.
- Modal animation preview at the selected Action's frame range. It temporarily assigns the Action, mutes NLA tracks, advances the scene frame, and restores the previous Action, NLA mute states and frame when stopped or playback ends. Escape/right-click and a Stop control end preview.
- BVH import through Blender's bundled `import_anim.bvh` operator when available. It imports to a separate armature and reports that skeleton mapping must be reviewed.
- Existing rigged/fitted mesh COLLADA export and weight preflight are reused; no second serializer or skeleton convention was introduced.

| Feature | State |
|---|---|
| Avatar module and workspace entry | Implemented in source; verification deferred |
| Three project animation slots and preview/restore | Implemented in source; verification deferred |
| BVH import action | Implemented in source when the bundled importer is enabled; verification deferred |
| Structural skeleton summary and existing mesh preflight link | Implemented in source; not platform certification |
| Local skeleton packages, version comparison, checksum verification, preferred default and non-replacing append | Partially implemented in source; verification deferred |
| Confirmed new-avatar armature setup, recovery checkpoint and project skeleton assignment record | Implemented in source; verification deferred |
| Safe migration of existing project rigs | Not started |
| NAS/Asset Library/GitHub skeleton sources and version retrieval | Not started |
| Avatar body, face, clothing, hair and accessory modeling workflows | Not started |
| Rigging and weight editing tools | Not started; read-only exporter preflight is reused |
| Fitted-mesh authoring and deformation/clipping inspection | Not started |
| Alice avatar/rig/weight/animation operation support | Not started |
| OpenSimulator animation export | Blocked pending authoritative format and verified serializer |

## Partial and not implemented

- Slot assignments are project-local. Reusable user-preference defaults across new projects are not implemented; Actions must exist in the project before assignment.
- Asset Library animation selection and animation-file dependency tracking are outstanding.
- BVH import creates a separate armature. Automatic retargeting, bone mapping, project skeleton assignment/migration and OpenSim animation export are not implemented.
- The local skeleton library stores armature data only in versioned `.blend` packages under the user's config directory; confirmed setup creates an armature and project record, not a compatible avatar body. Existing rigs are not migrated. Installed profiles are labels, not compatibility certification. Version comparison reports structural differences only and does not retarget Actions or weights.
- Skeleton review is structural only. Presence of `mPelvis` and bone counts do not prove OpenSimulator compatibility.
- Dedicated workflows for body/face/clothing/hair modeling, armature creation, weight transfer/painting diagnostics, fitted mesh, animation authoring, three-mode body/clothing display, continuous deformation/clipping inspection and issue timelines are outstanding.
- Alice does not yet operate armatures, weights, Actions, or animation previews through its validated operation registry.
- Current panel organization is a first workspace entry point, not the full customizable multi-panel studio layout.

## Development sequence

1. Expand the armature-only new-avatar flow into body templates, required-avatar-object relationships and explicit platform profiles.
2. Add safe migration previews, weight/Action impact reporting and recovery checkpoints for changing an existing project's assigned skeleton.
3. Extend discovery to Asset Library, NAS and authorized GitHub sources, with license-aware retrieval and separately installed versions.
4. Add non-destructive rigging/weight diagnostics and transfer tools using Blender's native armature and vertex-group APIs; retain platform-specific limits from the current COLLADA preflight.
5. Add body/clothing/hair project relationships and dedicated modeling controls without duplicating Blender's native mesh, sculpt, UV and weight-paint tools.
6. Add pose/animation authoring and compatibility inspection. Do not claim OpenSim animation export without an authoritative format/serializer.
7. Add sampled deformation and clothing intersection diagnostics with a bounded frame range, measurable findings and manually reviewable visual findings.
8. Extend Alice only through typed, validated, checkpointed operations for armatures, weights and Actions. Do not allow generated code execution.
9. Complete UI, recovery, persistence, export and privacy review before the owner's deferred consolidated verification phase.

## Verification deferred

No Blender runtime, UI, animation playback, BVH import, rig export or OpenSim validation was run for this increment. When the existing testing hold ends, verify save/reopen persistence, Action reassignment, loop/speed behavior, cancellation/restore, NLA mute restoration, preview interruption, BVH importer availability and structural skeleton reporting in disposable projects. Viewer/grid checks require separate authorization and suitable licensed test assets.
