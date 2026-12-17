# Alice Live Creation Engine Roadmap

## Standalone migration status - 2026-12-17

`aurora_standalone/alice_service.py` defines the provider boundary, redacted status/errors, cancellation-token handling, and an allowlisted proposed-operation path. The panel dispatches through that service in a worker and discards canceled or stale-scene results. Approved proposals go through the operation engine as one undoable batch. Current scene-operation allowlist: create box/plane/sphere/cylinder, move/rotate/scale object, and set material color. The standalone package now ports the proven legacy ChatGPT browser/PKCE workspace sign-in, account profiles, plan permission checks, DPAPI-protected token storage, refresh, and sign-out in `chatgpt_auth.py`; the Blender implementation remains unchanged. The standalone panel exposes ChatGPT account settings and never falls back to API billing. Offline tests use fake callback/token/identity services; no real credentials or network requests were used. Standalone Windows runtime verification is still pending. Manual API-key access is separate and not connected; if added, it must be optional and require explicit consent for each separately billed request.

The rest of this roadmap describes the legacy Blender-hosted Alice implementation and its limits. It must not be treated as standalone capability or migrated by importing Blender modules.

This document expands the Alice section of the Aurora Nexus roadmap. Source state is reconciled with `space_aurora_ai.py` and `aurora_alice_actions.py`. **Implemented in source** does not mean runtime verified. The testing, build, and release holds remain active.

## Current source state

| Capability | State | Current scope and limits |
|---|---|---|
| Provider request transport | Implemented in source | ChatGPT and explicitly selected manual API requests run outside Blender's UI thread. ChatGPT text deltas are queued back to the main-thread panel. Local provider requests also run in the worker but currently return one complete response. |
| Operating modes | Partially implemented | Advisor answers without scene actions; Review presents a validated action; Live Creator auto-applies one eligible action after a recovery copy; Autonomous currently creates one assembly of up to 32 independent parts. |
| Native operation validation | Partially implemented | Strict JSON schema and parameter limits; exact selected mesh targets; linked/animated/parented/protected targets are rejected. No generated Python, shell, filesystem or network commands are executed by the modeling registry. |
| Current native actions | Partially implemented | Create boxes/cylinders; create assemblies containing boxes/cylinders/spheres; resize, move and rotate selected meshes; add bevel, solidify and subdivision modifiers; create and assign a new classic diffuse-color material to a selected mesh. Texture maps, face-selective materials and existing-material reuse are not yet in Alice's registry. Arbitrary topology editing, boolean actions, curves, UVs, lights, rigs and animation are also outstanding. |
| Progressive assembly creation | Implemented in source | Autonomous assemblies create one part per main-thread timer tick. Pause/resume and stop are available. Stop or a detected scene/context change rolls back unmodified Alice-created parts, preserves user-modified generated parts and unrelated edits, and retains the pre-task recovery copy. |
| Scene-change detection | Partially implemented | Captures scene object identities, transforms, data identities, topology counts, material names, collection memberships and modifiers. Same-count vertex or UV edits are not fingerprinted yet. |
| Recovery | Implemented in source for current actions | Recovery copy precedes each auto-applied native action or progressive assembly. Assembly failure/cancellation rolls back generated parts. Component-level restore and operation history remain separate roadmap work. |
| Reference images | Partially implemented | Local project catalog stores image paths, front/rear/side/top/perspective labels, optional known dimensions, notes and a Source of Truth flag. One cataloged or manually selected PNG/JPEG/WebP may be explicitly attached per request (up to 5 MiB), sent only to the selected provider. Image files remain external; moving them can break the reference. The Source of Truth flag is metadata and does not yet enforce scene protection. No viewport capture, simultaneous multi-image analysis, clipboard, drag/drop or Asset Library selection. |
| Visual awareness | Not implemented | Alice does not capture or inspect the viewport, compare model screenshots to references, or automatically refine from visual analysis. |
| Project awareness | Partially implemented | Opt-in local notes, standards, decisions and project/provider-scoped chat history; explicit JSON context import/export. Cataloged reference metadata is project-local, but its files are external and current context export/import does not package reference images. Protected materials/textures, approved component enforcement, and construction-stage state are not persistent project records. |

## Remaining implementation sequence

1. Expand the validated operation registry to native mesh-component edits, transforms/pivots/alignment, booleans, curves, material/map assignment, UV edits and supported lights/rigs. Keep operations typed, bounded, permission-checked and reversible.
2. Replace single-action responses with validated multi-step plans containing dependencies, stable object IDs, checkpoint boundaries, per-step results and failure recovery. Keep all `bpy` access on Blender's main thread.
3. Add task history and controls for undoing a requested task, restoring a checkpoint, accepting/rejecting a component and protecting objects/assemblies. Extend protection to materials, textures, transforms and UV data.
4. Add persistent multi-reference management, view assignment, Source of Truth flags, dimensions and annotations; provide local file, Asset Library and clipboard entry points with explicit provider consent.
5. Add approved viewport capture and geometric inspection, then provider-selected visual comparison. Keep captures on-device unless the user has explicitly selected a vision-capable provider and opted in.
6. Build review/refinement passes with configurable limits, measured geometry checks and conservative correction rules. Do not treat every intersection or open boundary as an error.
7. Expand Autonomous Project mode from bounded assemblies to resumable construction stages and project-aware material/detail workflows. Never label incomplete stages as completed.

## Verification deferred

After feature implementation is complete and Nikki authorizes testing: verify provider/UI responsiveness, streaming, cancellation, mode permissions, validation rejection, snapshot recovery, pause/resume, viewport progress, user-edit conflict detection, protection enforcement and provider image routing in Blender. Then test representative builds in disposable project copies. Live account entitlement and OpenSim viewer/grid validation require separate authorization. Do not run these checks, build the application, or package releases during the current hold.
