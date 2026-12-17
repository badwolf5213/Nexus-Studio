# Next steps — standalone product migration

The active work is on the separate `Nexus-Development` branch. Do not continue the historical Blender-runtime packaging sequence below as if it were the current product direction. The user's goal is an Aurora-owned application that installs and runs without Blender, follows 3ds Max workflows, saves `.nexus` projects, retains existing Aurora features, and supports one-to-four viewports. Live Mesh with Northern Lights Grid Viewer is also required.

1. Continue standalone modeling parity work: visually review interactive transform gizmos, implement multi-object pivot transforms, complete classic texture/map editing workflows, and profile high-poly editing. The UV Editor now previews an embedded diffuse image behind the UV layout, but does not change viewport shading. Named object/component selection sets, topology-safe restore, Invert Selection, connected-element/open-border selection, selected-vertex merge, open-boundary extrusion, edge subdivision with UV interpolation, concave polygon triangulation, a dockable UV editor with selected-face transforms/direct corner edits, seam-aware UV island selection and uniform-scale shelf packing with optional quarter-turn rotation, an 80-step losslessly compressed undo default, segmented all-edge bevel for supported closed convex meshes, shell/solidify, UV-mapped bridging for equal-sized boundary loops, and closed-manifold union/difference/intersection are implemented in source. The bevel uses a bounded quadratic profile approximation; selective bevel is implemented in source (see the 2026-12-17 milestone). Booleans use Manifold3D and retain the target material; mixed per-face materials are unsupported. UV packing uses island bounding boxes; arbitrary-angle rotation and advanced overlap optimization remain outstanding. Recent modeling controls still need graphical review; shell offset self-intersections and complex bridge twisting are not automatically detected.
2. The source viewport uses Aurora GLSL/OpenGL rather than QPainter for mesh rasterization. Four Qt views share GPU geometry; direct NumPy-assisted picking is about 11x faster than building a complete projected frame in one synthetic 50k run, but remains synchronous. A source change now reduces edge VBO storage from 56 to 24 bytes per line segment; the current local EdgeCompact package contains that renderer change but was not launched, and does not include later selection-set UI. Benchmark frame time and edit latency with representative architecture after the application changes are packaged and Nikki is ready to inspect them. Profile remaining geometry preparation and consider a scene/BVH or GPU picking path if clicks still stall.
3. Expand standalone import coverage after the existing `.blend`, DAE, glTF/GLB, OBJ, STL, and 3DS foundation. `zstandard==0.26.0` is pinned, included in the local build dependency check, and declared as a hidden import; a real repository Zstandard-compressed `.blend` hierarchy fixture now imports in source tests; bundled-runtime compressed `.blend` validation remains outstanding. Broad `.blend` compatibility, plus FBX, MAX, STEP/STP, and existing Aurora-specific import/export workflows remain. Maya ASCII has a bounded mesh-only source importer; real-file validation and richer scene data remain outstanding. OpenSim DAE source export now round-trips per-face assignments with distinct diffuse image sidecars; package-relative and contained Windows absolute texture paths are covered by tests. XSD validation confirms COLLADA 1.4.1 document structure, but the compiled Northern Lights Viewer and OpenSim upload path still require the user's authorized build/grid validation.
4. Inventory the existing Aurora feature set and migrate each feature onto Aurora-owned project, scene, asset, provider, recovery, and UI services without removing the current Blender-based reference implementation.
5. Review the local Northern Lights Grid Viewer Live Mesh sender/receiver contract and licensing, then implement an Aurora-owned sender/export path. Keep all live-region use separately authorized.
6. Do not declare a first standalone test build ready until the Qt application has passed interactive checks, `.nexus` save/reopen is safe for its supported project contents, and the initial Alice/import/build limitations are plainly surfaced. Do not run paid or unapproved build workflows.

The undated notes below and dated entries later in this file are historical progress context. `MODULE_STATUS.md` and the current prioritized list above are authoritative for present status.

Preflight source implementation and a workspace duplication control are now included. Verify runtime regression and actual GUI layout before expanding automatic fixes or generating a new release.

Milestones 1 and 2 runtime tests passed. Next: interactive workspace verification and true toolbar/profile design; add UV/material and component protection workflows; add AI scene editing only through validated operations with checkpoints. Native package reference review confirmed content-addressed compressed geometry blocks, actual LLSD encode/readback and object XML helpers; avoid importing private project assets into public fork. Obtain standalone authorized serializer source and verify it before generalized packaging.

Verify Nexus artwork rendering, branded installer, launcher isolation and installed smoke tests; continue functional master directive. Do not claim full rebrand until native engine tests pass.

Nexus: inspect diagnostic run 49436710088 and correct the actual failure; validate installed launcher, theme, separate configuration and BLEND compatibility, then verify GUI splash, title, taskbar and icon on compiled engine. Continue the existing master development directive, especially controlled AI scene edits, component protection and project memory.

Verify Alice direct scene operations in runtime tests and the packaged Windows preview, then expand batch operations, material/UV editing, local project memory and reference support.

Finish 1.0.3 CI and verify published installer, then user signs in to intended Business workspace, verifies plan inference, checks admin permissions and limits if denied, tests local history and sign-out. Expand scene edits and user-approved workflow memory only after acceptance.

GitHub App registration and live authorization require the account owner. Source supports exact-path retrieval and Git LFS object verification; complete progress/cancellation and review workflows before live authorization testing.

**Packaging and verification hold:** Do not build installers, portable releases, or the full application. Keep release workflows dormant. Runtime and regression verification are deferred until feature work is complete and Nikki authorizes the testing phase.

The dated progress entries below record historical development context. Use the prioritized current steps at the top of this file and `MODULE_STATUS.md` for current work. Do not infer test authorization from older entries.

## Development update · 2026-12-14

Verify the assembly review panel, undo and account switching on Windows. Exercise real Business authorization and inference with the intended workspace. Register the GitHub App before testing live private branches. Add revision comparisons and explicit branch switching, project memory transfer and mixed edit plans. Keep packaging on hold.

## Development update · 2026-12-15

Validate material assignment and UV projection in Blender UI, including edit-mode face selection, cancellation behavior and undo. Continue with reference images and component protection after runtime verification.

## Phase 2 update · 2026-12-15

Validate module preferences persistence, dependency behavior and panel visibility in Blender. Then implement Project Version and Recovery Manager with verified snapshots and retention that protects named milestones.


## Phase 2 expansion roadmap

1. Module Manager and shared services
2. Project Version and Recovery Manager
3. Integrated Asset Library
4. GitHub and Git LFS asset integration
5. Rain local AI providers
6. Texture Studio
7. LSL Script Studio
8. Architectural Building Tools
9. OAR and IAR Archive Manager
10. Performance Analyzer
11. 3ds Max Migration Assistant
12. Automatic Update Manager
13. Integrated regression and Windows builds
14. Future Avatar and Clothing Studio

The previous roadmap remains active. Packaging is held until Nikki explicitly authorizes it.

## Phase 2 update

Continue implementation before starting the consolidated test phase. Complete shared storage and recovery services, then implement local Asset Library indexing and review safe GitHub asset transfer requirements. After implementation is complete, run Blender runtime/UI tests for module toggles, snapshot integrity, timer behavior, retention and restore rollback.

## Expansion 03 progress

Continue Asset Library implementation with persistent user metadata, thumbnail generation, safe previews and GitHub asset retrieval with LFS pointer detection. Then proceed to Rain local AI providers, Texture Studio, LSL Script Studio and Architectural Building Tools. Keep all testing deferred until the feature additions are complete.

## Phase 2 implementation progress

Continue implementation with architectural building tools and performance analysis. Then add archive handling and migration/update workflows. Keep the consolidated test phase deferred until all roadmap features have been added.

## Expansion 10 progress

Continue with parametric architectural tools, safe archive inspection and interchange migration. Complete missing Asset Library and Texture Studio workflows before starting the consolidated test phase.

## Expansion 09 progress

Continue with architectural tools, migration assistant, Rain provider setup and remaining Asset Library/Texture Studio capabilities. After all roadmap implementation, run archive path traversal and expansion-limit regression tests.

## Phase 2 implementation progress

Continue Phase 2 implementation with Rain local provider configuration, GitHub/Git LFS asset retrieval, architectural assemblies, enhanced Texture Studio, migration and update manager. Resolve the supported OpenSim normal/specular material package path from authoritative viewer/grid specifications before claiming map round-trip functionality.

## Local provider progress

Implement GitHub asset retrieval with Git LFS pointer handling, then extend provider credentials/model discovery, texture editing and map export/import interoperability.

## GitHub asset progress

Implement Git LFS batch transfers with signed-action host validation and integrity verification. Add download progress/cancel and explicit asset selection in the repository browser. Continue with migration/update manager and remaining module depth.

## Migration progress

Continue Update Manager, deeper Asset Library/Texture Studio/architecture/recovery features, and secure Git LFS transfers. Preserve the test hold until implementation work is complete.

## Update Manager progress

Continue deeper recovery, asset library, texture, architecture, archive and Git LFS features. The development channel reports public `main` source only. Implement signed-update verification only when a trusted signing identity and signed release artifacts exist.

## Recovery component progress

Continue implementing project timeline comparisons, grouped component restoration and the remaining planned feature modules; do not begin testing until the feature additions are complete.

## Asset library progress

Continue Asset Library thumbnail/preview support and safe Git LFS transfers, then implement remaining texture and architecture features.

## Local provider credential progress

Continue recovery timeline/retention controls, Git LFS object transfer, visual library previews and enhanced texture/architecture workflows. Keep tests deferred until additions are complete.

## Git LFS progress

Add progress and cancellation for large repository transfers and review the asset browser integration. Continue module expansion, then run a unified test cycle only after feature work is complete.

## Architecture component progress

Continue asset thumbnails and safe preview, recovery timeline, texture editor and OpenSim-compatible material package export/import.

## Recovery comparison progress

Continue deeper snapshot comparisons and complete the outstanding feature modules before the deferred test phase.

## Project context transfer progress

Continue recovery review, updater verification, Asset Library previews, and remaining Texture Studio and architecture capabilities before consolidated testing.

## Classic materials package progress

Continue bump-to-normal conversion, per-face mapping data and OpenSim-compatible export/import verification without PBR. Proceed with remaining module features before beginning testing.

## Height map conversion progress

Continue texture preview and map workflow refinements, then complete remaining modules before the deferred test phase.

## Texture adjustment progress

Continue texture preview and architecture/recovery depth, plus remaining Avatar, script compiler, archive, and signed updater requirements before testing.

## Offset preview progress

Continue texture editing and material packaging, then implement outstanding architecture, script compiler, archive reconstruction, update integrity and avatar work before testing.

## Asset import safety progress

Continue visual library previews, safe import behavior and remaining module features before beginning testing.

## Asset thumbnail progress

Continue 3D asset previews, collections and repository transfer UI, plus remaining module features before testing.

## Recent asset view progress

Continue 3D model previews, dependency tracking and remaining roadmap modules before testing.

## Door and window progress

Continue architectural detailing and connected building assemblies, plus remaining module expansion before testing.

## Classic map UV progress

Review independent map transform behavior and continue remaining roadmap source work; defer runtime and viewer validation until the requested testing phase.

## Alice reference image progress

Continue visual comparison and modeling workflow support, then complete the remaining feature modules before beginning tests.

## Component protection progress

Continue group-level protection and source-of-truth workflows, then finish remaining modules before the deferred test phase.

## Architecture assembly progress

Continue architectural alignment/detail tools and remaining roadmap features before the deferred test phase.

## Collection protection progress

Continue protection scope refinements, module implementation and remaining planned features before the deferred test phase.

## Local connection check progress

Continue endpoint capabilities and remaining roadmap modules; do not start the deferred test cycle yet.

## GitHub Asset Library integration progress

Continue browse/download progress controls and complete remaining roadmap items before testing.
