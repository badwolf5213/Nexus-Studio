# Known issues

## Current issues (2026-12-23)

- Test build 0.1.58 can crash when a visibility checkbox in the Scene Explorer is clicked. Fixed in 0.1.59.
- Test build 0.1.58 is slow to respond with detailed models, and right-drag view rotation can flicker. Improved in 0.1.59.
- `Ruth2v4Dev.blend` contains no skeleton, so it imports as separate unrigged meshes.
- The Windows laptop's screen went white while the first 2026-12-22 test build was open. The cause is not proven. Keep that build closed; later diagnostic builds skip the graphics card.
- Fit Garment to Body: up to 20,000 points, neutral pose only, no fabric-to-fabric collision, and only the built-in Ruth2 and Roth2 bodies.
- Ready-made weights and garment fitting have not been tried on real clothing, in a Viewer or in-world.
- Light mode has not been reviewed in the running app. The title bar and splash screen do not change with it.
- A live sign-in to ChatGPT or OpenRouter and a message to Nyx have not been checked in the standalone app.

Entries below are dated history. They describe the app as it was then, including the assistant under its earlier name, Alice.

## UV editor interaction limits - 2026-12-17

- UV selection/gizmo behavior is source-implemented and offscreen-tested, not yet visually reviewed in the packaged application. UV transforms operate on selected polygon corners around the selection bounds center; this is not full 3ds Max Unwrap UVW parity. Automatic seam-aware unwrap and per-island custom pivots remain unavailable.
- The Move gizmo supports free, U and V motion. Rotate and uniform Scale use the selected UV bounds center. Direct corner editing remains available in Select mode.
- Material-based face selection applies to the active object; object selection searches the whole scene.

## Clothing bind/fit limitations (2026-12-18)

Unrigged garment binding supports parent-composed invertible affine transforms, including nonuniform and mirrored scale, through an additive bind matrix. Singular/nonfinite transforms reject. Synthetic transform/deformation tests pass, but no authentic clothing asset or viewer/grid result is available. Clearance detects BVH-pruned triangle crossings and coplanar contacts and has a display-only overlay. Body parity requires topology/orientation checks and a bounded BVH self-intersection pass; above 250,000 triangles or 5,000,000 candidate pairs qualification is incomplete, and unsigned diagnostics remain available. Geometry fitting supports detached selected-region surface-offset, adjacency-smoothing, and qualified outside-only clearance previews. It rejects committed fitting on shaped/posed bound rigs and rejects automatic direction on inside or unqualified geometry. Preview corrections are approved through one undoable operation; there is no automatic inside-point correction or measured before/after clearance preview report. Shape batches sample discrete neutral/current/imported JSON/Linden XML shape values against selected clips, bounded to 512 combinations; surface morphs and between-frame motion are not evaluated. Proposed transferred weights can be shown as heat colors, and proposed deformation as a detached wireframe. Visible-surface preparation and ray batches above 20,000 triangles use cancelable workers, with exact-geometry cache reuse and stale scene/viewport rejection. The 250,000-triangle/500,000-vertex limits remain; a 95,922-triangle synthetic grid and one 12,338-triangle real mesh were measured, but no high-poly real avatar or interactive latency target was validated. Wireframe remains unavailable. No authentic garment or viewer result establishes Second Life/OpenSim garment fit. See `TEST_RESULTS.md` for evidence and remaining limits.

## Skin-weight tools: current scope (2026-12-18)

Native painting and transfer are implemented in source and covered by offscreen tests. Visible-surface filtering uses camera rays and prepares current deformed mesh visibility in a cancelable worker. Exact evaluated world-geometry/topology matches can reuse a single BVH cache entry bounded to a 96 MiB estimated Python object graph; stale scene, operation, or viewport-camera results are discarded. Limits remain 250,000 triangles and 500,000 vertices because only a 12,338-triangle mesh has been measured. Per-ray brush responsiveness and realistic high-poly clothing remain unqualified. Wireframe is rejected because hidden edges are drawn, with a UI explanation. Mirroring and copy/paste are implemented, while invalid-weight viewport highlighting is absent. Transfer still requires the exact same confirmed skeleton ID, and the UI offers nearest surface/nearest vertex only. Exact-topology service use requires an explicit map but has no UI control. Proposed weights can be heat-mapped; proposed deformed target geometry is drawn as a detached wireframe. No authentic clothing fixture, high-poly performance campaign, desktop visual acceptance, or viewer/grid fit validation has been performed. Ruth2's separate ambiguous candidates remain unresolved and cannot use these tools.

## Avatar shape preview scope (updated 2026-12-19)

The pinned shape evaluator covers 42 direct bone/collision-volume parameter records and supported piecewise drivers. Collision-volume deltas remain inactive unless the supported 24-volume hierarchy and local transforms match the pinned Viewer catalog, or the creator explicitly approves the baseline. Approval is fingerprinted, undoable, persisted in .nexus, and invalidated by edits to those collision transforms. The Viewer reference is kept separate from imported rest, bind, inverse-bind and explicit joint-offset data. Nexus_Rig_03 matches 0/24, so its collision-only values are preserved but unevaluated absent creator approval. Direct non-collision skeletal effects remain usable. The reference preview provides seven verified LOD 0 meshes and five explicitly mapped face sets at each LOD 1-3. Single-mesh raw preview remains the default; temporary assembly supports six weighted LOD 0 meshes plus left/right unweighted eye instances at pinned neutral joint transforms, or five weighted mesh types at one selected LOD. Eye LOD 1-3 remains unavailable. Eye instances are raw-only, and eye parameter IDs are mapped separately by exact pinned mesh type. Other morph and driver targets resolve by exact mesh payload and valid pinned range. Weighted neutral skinning is opt-in. Imported meshes receive no surface morphs. Pinned weighted Viewer drawing uses skeleton joint-world matrices and the global modelview; the temporary preview uses avatar-local positions and its own camera. Seven mask-dependent morphs remain excluded because exact pinned wearable textures and active-layer composite inputs are unavailable. No running Viewer output, broad Viewer parity, grid acceptance, or imported-mesh correspondence is claimed. Physics morphs, seam remapping, broader appearance/material effects, Avastar bind conversion, custom joint-position export, OpenSim-specific comparison, and unresolved Ruth2 map ownership remain unavailable. See TEST_RESULTS.md and the pinned per-mesh reference catalog for exact evidence.

## Animation export and rig compatibility - current source status (2026-12-18)

The Motion panel exports selected clips to bounded BVH at a selected sample rate and to Second Life `.anim`. Tests independently parse BVH using `pybvh` and `.anim` using the viewer-derived Firestorm parser carried in test references. This is primarily format-parser validation. Nikki reports NLG playback for two exact canonical Viewer BVHs listed in `TEST_RESULTS.md`; `.anim` has no runtime acceptance and no authentic fixture is available. SL-style BVH follows the viewer loader's extra reference/terminal frame timing convention and inch-based coordinates, but target playback is unverified. The real Nexus_Rig_03 source Action has one key per curve, so the real-rig animation test uses synthetic motion on the actual weighted imported rig. BVH target-axis, bone-roll, and viewer acceptance remain unproven; BVH cannot represent loops/eases, constraints, scales, or per-joint priorities. `.anim` accepts only supported joint rotations plus `mPelvis` translation and rejects unsupported channels; the 250,000-byte limit is enforced.

The rig data model separately preserves imported rest transforms, source-authored bind transforms, standard-reference transforms, inverse binds, and explicit joint-position offsets with provenance. The importer currently reads Blender armature rest matrices but does not extract Avastar's bind-pose/joint-offset semantics. Inspecting Nexus_Rig_03 and Ruth2 did not find separate Avastar bind/offset records in the armature/bone fields currently interpreted; Ruth2 contains an OpenSim skeleton descriptor. The existing exporter therefore retains its source-preserving behavior and does no bind-pose optimization. A genuine Avastar custom-bind fixture and authoritative comparison are needed before a custom bind/joint-offset export mode can be enabled. Fitted collision-volume weights alone do not prove slider behavior. Ruth2's detached weight-map ownership remains ambiguous and requires authoritative metadata or explicit creator selection. No desktop visual review or broad live viewer/grid qualification was performed; exact NLG-accepted files are listed in `TEST_RESULTS.md`.

## Rigged DAE profile export limits - current source status (2026-12-18)

The exporter now supports selected Classic, Bento, Fitted Mesh, and OpenSim custom profiles with per-mesh palettes capped at 110 actual weighted joints and four influences per vertex. It preserves provided bind/rest matrices and rejects over-limit weights/joints without changing source data. Fitted preflight reports per-mesh weighted collision-volume names, coverage of the supported viewer-derived collision effects, active effect joints absent/unweighted on the mesh, and preserved active shape values/drivers that are not evaluated. Collision-volume bones are optional per mesh; the guide does not require every collision bone. The official viewer-derived preview covers only a subset, and surface morphs/appearance behavior remain unsupported. Independent `pycollada` parsing now includes real Nexus_Rig_03 `Ruth2v4Body` output with 20 weighted collision joints, but no actual Avastar result, Second Life/OpenSim viewer, or grid has checked the result. OpenSim custom profile does not guarantee that a particular grid accepts custom names or joint data.

## Second Life `.anim` export limits - current source status (2026-12-18)

The Motion panel can write the selected clip as a separate little-endian Second Life `.anim` file for supported Bento/Classic bone rotations and `mPelvis` position. It rejects unsupported channels, unsupported bone names, clips without actual movement, oversized sampled output, and files beyond the published 250,000-byte limit. Independent parsing now uses the viewer-derived Firestorm `anim_tool.py` test reference; viewer playback and in-world acceptance are still unverified. It does not support multiple clips per operation, scale channels, animation constraints, or other bone translations. Avatar/Clothing workflows must not be represented as fully qualified.

## Ruth2 group-map identity remains user-resolved (2026-12-18)

The local Ruth2 partial-Linden fixture has 18 meshes and a 128-bone skeleton. Twelve meshes have an Armature modifier reference and six have a direct armature-parent reference. The per-mesh vertex-group-list heads are absent; 18 detached map records (13 unique ordered contents) cannot be associated with individual meshes from this source. The importer preserves raw ordered influence records and map/block identifiers. Avatar > Resolve Imported Skin reports evidence, exact name matches, conflicts and integrity checks; it supports provisional candidate deformation, explicit user approval/rejection, undo, and return to unresolved. No name match, block order, count, or plausible deformation is used to claim original map ownership. A user's approval is retained as user-confirmed, not source-authoritative. Stale previews are rejected. Rigged DAE export still rejects unresolved meshes. See `RUTH2_BINDING_DIAGNOSTICS.md` for the source inventory. Other Avastar bind/joint-offset semantics and in-world qualification remain incomplete.

## Rigged Blender import ownership and animation/export limits - updated current details above (2026-12-18)

- `Nexus_Rig_03.blend` is now resolved using explicit Armature modifier object pointers and equivalent detached group-index chains; 19 meshes bind to the 208-bone armature. Its 896 imported Action curves each contain one key, so this is pose data, not motion.
- The supplied Ruth2 `.blend` has 18 mesh objects and a 128-bone armature. Twelve meshes have an Armature modifier and six use a direct armature-parent link; all source mesh-to-skeleton links are known. Per-mesh group-map pointers are absent, and detached candidate chains differ. Import preserves source identifiers, raw indexed weights, and candidate maps while leaving meshes unbound. Avatar > Resolve Imported Skin exposes evidence and integrity diagnostics, provisional preview, explicit user decision, undo/redo, and return-to-unresolved. No block-order, bone-count, or deformation guess is treated as ownership. DAE export refuses unresolved skin.
- Rigging supports up to 256 influences internally. Target DAE export rejects vertices above four influences and per-mesh palettes above 110; it does not apply reductions. Bento/fitted profile output and `.anim`/BVH export are source-implemented and independently parsed. User-reported target acceptance is limited to the exact Ruth2 DAE and canonical BVH artifacts recorded in `TEST_RESULTS.md`; no `.anim` acceptance is claimed. Full Avastar joint-offset and viewer shape morph/driver semantics are not represented; the direct transform subset is documented in the latest shape-preview issue above.
- Motion playback/keyframe UI is covered offscreen only; no graphical desktop acceptance was performed. See `TEST_RESULTS.md`.

## Standalone Universal Import is intentionally incomplete (2026-12-18)

The current importer converts supported file data into Nexus's smaller native scene model; it does not recreate all Blender data or guarantee full fidelity from any DCC. For currently dispatched formats, the exact original file is retained as an opaque, integrity-checked `.nexus` source attachment and can be exported from File > Export Preserved Original Source. Archived data is not yet editable in Nexus. Source-file reads are bounded at 512 MiB and are not interruptible mid-read; original plus extracted media must fit the remaining 512 MiB in-memory asset budget, otherwise the import is rejected before the live scene changes. Blender support is limited to the explicitly documented mesh, rigging, material, and legacy bone Action subsets; constraints, shape keys, evaluated modifiers, full collections/workspace state, camera/light objects and complex shader graphs remain unrepresented. The supplied Ruth2 file's direct packed diffuse images are embedded, but one missing external eyelashes image is reported and skipped. OBJ authored normals/smoothing, 3DS smoothing/transparency/non-diffuse maps, Maya skinning/hierarchy, and STL materials/UVs remain unrepresented. `.max`, `.mb`, `.step/.stp` and USD are not dispatched. Review the per-format matrix before relying on an import.

## Standalone avatar rigging qualification - historical, updated above (2026-12-17)

- Source now writes structurally validated rigged COLLADA for the classic 26-joint Second Life/OpenSim profile and has a preflight for normalized weights, supported joint hierarchy, and bound mesh consistency. No rigged DAE has been uploaded to a grid or validated in a viewer, so successful in-world deformation is not yet established.
- At the historical increment described here, no weight-paint color display existed; the current selected-bone heat display and native editor are documented above. Automatic weights remain nearest-segment starting weights, not Avastar-equivalent heat/volume-based weights, and require inspection. Full fitted-mesh behavior, Avastar bind-pose conversion, and all Avatar/Clothing Studio workflows remain incomplete.
- One skeleton can drive multiple meshes. Editing bound mesh topology or vertex coordinates is rejected; unbind first. The preflight validates export structure, not garment fit or quality of deformation.

## Display toolbar, texture preview and Live Mesh runtime limits - 2026-12-17

- CPU diffuse preview is software-rendered, limited to UV-mapped faces, 16-megapixel images and 50,000 triangles per frame. OpenGL remains the intended high-poly renderer. Bump, normal, specular and alpha shading are not implemented.
- Freshly created geometry has no UV map by design. Create/select a UV map and assign a diffuse image before the texture can appear on the model.
- Local Live Mesh source tests use a protocol receiver. Nikki later confirmed that a static 7,514-triangle text object from Nexus appeared through Northern Lights Grid Viewer in-world. Texture fidelity, rigged mesh transfer, high-poly behavior, and broader Viewer compatibility remain unqualified; Nexus does not upload directly to a grid.

## Standalone UV and Live Mesh target boundaries - 2026-12-17

- Freshly created objects intentionally have no UV channel. Users must create a map from the UV tab's Planar, Box, Cylindrical or Spherical projection dropdown before UV-dependent texturing/export workflows. Seam-aware automatic unwrap is not yet implemented; some projections overlap faces or cross the 0–1 tile.
- Live Mesh's current Viewer bridge is authenticated and bound to localhost. Nexus stores a user-facing grid/session label and port, but cannot change the Viewer login or select a grid through this protocol; choose the target grid in Northern Lights Grid Viewer first. Nexus still performs local preview transfer only, never direct region upload.

## Standalone viewport selection and UV limitations - 2026-12-17

- Component marquee selection, default UV generation for built-in mesh/line/cloth primitives and generated 3D text, and Alice's default tabbed dock layout are implemented in source and covered by offscreen tests. Seam-aware automatic unwrap is still not implemented. Some primitive UVs (notably box faces) overlap by design and need editing or a future unwrap workflow for unique texture regions.
- OpenGL fallback now exposes the initialization/rendering error on hover and in diagnostics. The screenshot's exact failure was not reproduced; source hidden-window checks initialized OpenGL on this machine, but packaged-GUI verification on Nikki's graphics setup is still required.

## Standalone application foundation - current limits (2026-12-17)

- Alice's standalone ChatGPT workspace flow is ported in source from the proven Blender implementation, which Nikki confirmed completed workspace authorization and plan inference. The standalone UI exposes sign-in/account/workspace controls and stores its own session with Windows DPAPI; no live standalone sign-in or inference has been run. Current ChatGPT replies are complete text responses from a single prompt: streaming UI, conversation history/context and ChatGPT-generated scene-operation proposals are not yet connected. Provider request cancellation is cooperative at the service boundary but cannot interrupt the current blocking HTTP stream mid-read. Manual API and local providers are not connected; API remains optional and must never be selected without Nikki's explicit choice and per-request billing consent.
- All five classic map roles (diffuse, bump, normal, specular, alpha) can now be assigned/replaced/removed in the standalone material panel and are embedded by `.nexus`; replacement/removal is undoable. UV Editor raw-image inspection is available for all roles. The renderer still shades diffuse only on GPU and material color only on CPU: bump relief, tangent-space normals, specular lighting, and alpha-map compositing are not implemented. OBJ/MTL imports and exports all five roles; standalone COLLADA import/export carries diffuse only. The map controls and asset round-trip passed offscreen tests, but visual GUI and OpenSim/Northern Lights Viewer behavior are unverified.
- Automatic recovery, Preferences, local rotating diagnostics, and staged background model I/O are implemented and covered by offscreen tests. Recovery keeps the most recent configured number of verified snapshots, with a hard 2 GiB aggregate cap. OBJ/STL/DAE import and export now check cancellation at bounded parse/geometry/write intervals and report progress where measurable. BLEND/MA/glTF/GLB/3DS imports remain noninterruptible mid-file, and export scene validation/modifier evaluation remain noninterruptible. Import results are committed only if the same project and operation engine remain active; they are one undoable scene operation.
- Multi-file output publication uses staging and rollback for normal filesystem errors. A process or machine crash during a multi-file DAE sidecar commit cannot provide filesystem-wide atomicity; a stale `.nexus-export-backup-*` folder may require manual recovery if rollback itself cannot restore a prior file. The application reports that folder path on rollback failure.
- Preferences currently cover default units, recent-project count, and automatic-recovery settings; they do not yet provide a portable settings export/import or OS-credential management UI. Credentials for future standalone provider integrations must continue to use the OS vault and must not be placed in QSettings exports.
- Source and offscreen tests do not establish the responsiveness of full-resolution multi-million-polygon imports/exports on user hardware, the appearance of the packaged GUI, or Viewer/grid interoperability. No build or visual GUI check was performed for the current foundation increment.

## Standalone text and units — current limits (2026-12-16)

- Font-based 3D text and meter/centimeter/inch input are source-implemented and passed focused offscreen validation. Text is stored as mesh geometry: font and wording edits require recreation, and the chosen local font is not packed into `.nexus`. Only the selected font's ordinary outline contours have been exercised; broader font/ligature/degenerate-outline coverage is pending.
- Scene coordinates remain meters. New `.nexus` files save the display-unit choice; older files without this optional field open in meters and update the local preference when opened.
- The standalone GPU viewport's assigned diffuse-image rendering and Live Mesh per-face diffuse image payloads are implemented in source. Nikki confirmed one static text object previewed through the Viewer in-world, but texture appearance and broad interoperability remain unverified. The CPU fallback previews diffuse images only on UV-mapped faces and is capped at 50,000 triangles per frame. All five classic map roles are authorable and persist in `.nexus`, and UV raw-image inspection works, but non-diffuse shading is not implemented. Alice has a standalone provider boundary; Motion has only the limited translation rigging foundation described above, with animation still incomplete.
- These focused checks do not complete interactive GUI acceptance. A fresh one-folder development executable is ready for owner review, but it is not an Alpha/release package; Alice and other legacy modules remain outside the standalone shell. See `NEXUS_STANDALONE_FOUNDATION.md` and `NEXT_STEPS.md`.

## Standalone mesh modeling limits — current (2026-12-16)

- Bevel and Chamfer support 1–16 segments with a rounded profile, on any set of edges between two polygons, also on open meshes. A width that makes the edges of one polygon cross is refused; parts of the mesh that run into each other elsewhere are not detected. Edges shared by three or more polygons and inconsistent polygon winding are refused; keep the operation undoable and test complex source meshes on a copy.
- Booleans require already-valid closed oriented manifold inputs. They do not weld or repair open/non-manifold meshes, return triangle geometry, and preserve only the target's object-level material; per-face assignments and mixed target/cutter material transfer are not carried into the boolean result. The OpenGL viewport now samples per-face diffuse images using active UVs, with a 16-megapixel image cap and 128 MiB cache; this needs visual desktop verification. The CPU fallback supports bounded diffuse image preview; it does not shade other classic map roles.
- The latest 173-test source suite passes in the isolated Python 3.11/PySide6 environment. Offscreen Qt coverage now exercises transform gizmo preview, operation commits, and undo. Gizmo transforms apply to selected objects at their individual origins; shared group-pivot rotation and scaling are not implemented. The current test executable has not been launched for visual review.
- Undo snapshots are now losslessly compressed but still serialize the complete scene on every edit. High-poly per-operation latency and practical 80-step memory use need measurements on representative user scenes; the small local benchmark is not sufficient to qualify them.

## Native Windows build infrastructure — current findings (2026-12-15)

- The manual workflow was not dispatched. VSCodium's installed GitHub Actions workflow language support reports no editor Problems; no server-side validation or execution is claimed.
- The exact `lib/windows_x64` pin remains `877c39f494ea17402a1d9ce8cc078bddb754cc74`. Local `git lfs fsck` reports objects absent from this clone's cache; that does not establish that the official server lacks those objects. Earlier requests to the official server returned HTTP 502. The workflow retries the upstream and official staging endpoints and fails closed if any selected object is unavailable or has the wrong hash.
- Release-only filtering removes 556 debug/symbol objects from download (about 4.76 GiB); all selected Release payloads (about 2.21 GiB) are integrity checked. CMake is configured with only the Release configuration. The excluded Debug configurations are not covered by this native validation workflow.
- The dependency transfer floor is computed from the pinned LFS pointer inventory and includes the object cache, hydrated working files and one in-flight transfer. After integrity verification the isolated cache is removed. The exact peak for CMake intermediates plus installed runtime is unknown until compilation; source changes cannot establish it.
- Runner inventory showed no self-hosted runners configured. The private-repository `windows-2022` standard runner has 2 vCPU and 8 GiB RAM; the workflow uses a single compile job. Standard runner minutes are drawn from private-account included usage and can incur charges after allowance, so remaining allowance is not confirmed here.
- GitHub specifies 14 GB SSD for a standard private Windows runner. The current Windows Server 2022 image notes a D: ReFS volume but does not document its size/free capacity; older 150 GB figures are historical only. The workflow measures actual workspace/temp roots at run time and counts shared-volume usage once. It conditionally deletes only the documented Android SDK when it shares a build volume.
- The previous hard-coded 14 GiB RAM and 18/25 GiB disk guards were incorrect and have been removed. Do not describe the full native build as proven feasible until a permitted compile establishes peak RAM, disk and elapsed time.

## Native interface verification blockers

- The new `SPACE_NEXUS` implementation is source-only until a native engine build succeeds. The existing upstream-runtime preview cannot load its C++ editor type.
- The host does not have `cl`, CMake, Ninja or Visual Studio's `vswhere`; the required Visual Studio C++ toolchain is not installed.
- `lib/windows_x64` is pinned to `877c39f494ea17402a1d9ce8cc078bddb754cc74`, but local `git lfs fsck` reports missing LFS objects. Do not build against this incomplete dependency tree.
- The native editor uses Blender's multiline textbox for Alice composition; Enter/Shift+Enter and automatic transcript scrolling still need runtime verification.
- Scene Explorer and Alice boundary collapse/reopen is implemented in source; it has not been exercised in a native GUI and Blender's minimum editor dimensions may retain a narrow strip.
- Explicit View3D routing is implemented for Blender modeling namespaces and selected Nexus scene-dependent `wm.*` operations. Remaining built-in/custom operators require coverage in the native runtime; file-browser/modal paths must be visually checked.
- **Alpha 1.0.8 source status:** Alice session conversations remain in memory until application exit; saved project-memory context remains opt-in. The native editor source uses Blender's multiline text box, but Enter/Shift+Enter, scrolling and stream redraw need runtime verification. The old precompiled-runtime preview retains the single-line fallback.
- **Modeling UI limit:** source now registers a native Nexus command editor with horizontal tabs, a separate Alice editor area, Outliner Scene Explorer and four physical View3D areas. This C++ editor is absent from the precompiled preview. The old preview fallback still uses a View3D UI region and vertical `Command` category strip; it is not the reconstructed interface. Native build and visual verification are deferred; see `NEXUS_MODELING_INTERFACE.md`.
- **Branding integration:** native C++ source now names the Info Log and File View for Nexus Studio. The launcher source applies the Nexus icon to top-level engine windows and corrects inherited window titles when launched. Existing Alpha executables do not contain these source updates until the launcher is rebuilt; no such package was generated.
- **Alpha 1.0.8 verification:** second-pass Python syntax, source assertions, in-memory bundler-anchor check and whitespace check passed. No runtime/GUI validation was performed and no 1.0.8 package was created. Nikki must visually inspect the startup layout and launcher branding in the authorized preview.
- The five platform-library submodules use Blender's official `projects.blender.org/blender/lib-<platform>.git` remotes and parent-tree commit pins. GitHub Desktop is currently finishing a recursive update; the Windows x64 LFS checkout was incomplete when inspected. Do not launch another checkout concurrently. Verify every populated tree after Desktop completes.
- Windows tools: CMake 3.31.7, .NET SDK 10.0.405 and Inno Setup 7.1.1 are installed per-user. Visual Studio Build Tools 2022 17.14.47, its required C++ components/MSBuild and Windows SDK 10.0.26100 still need administrator installation; the session policy rejected the authorized elevation. Inno Setup 7 commercial use requires a commercial license; no purchase is authorized or recorded.
- Windows isolation: Windows 11 Home on a Ryzen 7 260 / 16 GB RAM laptop with RTX 5050 4 GB and about 468 GB free at inspection. No existing Hyper-V VM, Sandbox, VMware/VirtualBox VM or WSL GUI distro was found. `HypervisorPresent=True` alone does not establish a usable VM. Do not change BIOS or Windows virtualization features. A separate local test install remains unapproved.
- Importers: `.max`, `.3ds` and narrowed Maya ASCII `.ma` sources are bundled, but runtime coverage is unverified. The `.ma` package deliberately omits Maya bridge/MEL, `.mb` and export code, and restricts texture reads to files beneath the selected scene folder. STEP remains blocked because the reviewed source checkout lacks the advertised Cascadio wheel artifacts; the alternative OCP wheel's redistribution/licensing status is unresolved.
- Updater: no production signing identity or package transport exists. Keep installation disabled. App handoff, download/resume, health confirmation and post-launch rollback remain unimplemented.
- Studio profiles control native sidebar visibility and native quad mode, not custom native editor layouts or keyboard maps.
- Border selects open boundary edges rather than providing a persistent Max border-selection mode. Element expands selected mesh islands rather than adding a new click-selection mode.
- Modifier equivalents are not identical to Max; settings and destructive operations use native Blender Properties.
- Tube dimensions and UVs tested by planned runtime suite; no in-world verification yet.
- Native exporter lacks full texture, LOD/physics packaging and round-trip verification.
- Alice provider calls now run in a background worker; ChatGPT deltas reach the UI through a main-thread timer. Local/manual API providers currently return one complete response. Provider streaming and UI behavior remain unverified.
- No native package generation or Rain access implemented. Actual serializer/helper interface must be reviewed first.

- Avatar Studio previews Blender Actions only on a selected project armature. Slot defaults do not carry across projects; Asset Library animation references, automatic retargeting, full fitted-mesh workflows, OpenSim animation export and clothing deformation/clipping inspection remain unimplemented. Native same-skeleton skin-weight painting and controlled transfer are now source-implemented; see the current weight-tool section above for limits. A local armature-only skeleton library supports versions, bounded package/metadata sizes, SHA-256 checking, preferred default, append and structural comparison. Confirmed new-avatar setup makes a Recovery checkpoint and records the selected skeleton ID/version/checksum, but creates no body mesh and does not migrate existing rigs or certify compatibility. BVH import creates a separate armature. Playback/import/library behavior is unverified.

- Preflight examines source geometry and flags unverified evaluated modifiers, LOD, physics and visual quality. Open boundaries and coincident vertices are warnings, not automatic corrections. Report is a snapshot; reinspect after edits. No destructive fixes.

- Nexus preview executable is a branded launcher for modified upstream engine, not a compiled replacement engine. Native title/resource edits are not compiled yet. Original engine taskbar icon, upstream internal branding, startup interactivity, project memory and full theme verification pending.

- First Nexus launcher-specific configuration/theme/BLEND compatibility test failed with no captured Python error; diagnostic capture added for subsequent run. Installer publication is blocked until this test and install/uninstall tests pass.

Alice supports Advisor, Review, Live Creator and a bounded Autonomous assembly mode. Current direct editing is limited to typed actions (primitives/assemblies, selected-mesh dimensions/transforms/modifiers and new classic diffuse-color material assignment); general topology editing and multi-step dependent plans are outstanding. Material assignment creates a new material and replaces every face's active assignment; existing material reuse and per-face selection are not supported. Autonomous assembly advances one part per main-thread timer and can pause or roll back unmodified generated parts; changed Alice-created objects are preserved when a conflict or stop is detected. Scene conflict checks do not yet hash same-count vertex/UV edits. The local project reference catalog stores external file paths and metadata; only one image can be attached per request, the Source of Truth flag does not yet protect scene components, and there is no viewport capture or simultaneous multi-reference comparison. Moving an image can break its catalog entry. Recovery copies consume local disk; no automatic deletion.

1.0.2: credential entry is an installer-launched original-user dialog (not a password command-line option); silent installs skip it. Manual GUI setup and live account/API authentication still need verification. Vault entry persists across uninstall unless explicitly removed. An existing environment key remains a fallback; remove it separately if no longer wanted.

1.0.3 preview: Windows only OAuth protected storage; account-specific Business eligibility unknown until user-authorized successful request. ChatGPT account history/projects/memory unavailable. Local project history opt-in, unencrypted JSON; saved path identity, no automatic migration. Sign-in status may require reconnect after provider revocation. Native scene operation scope unchanged. No automatic fallback to separately billed API.

GitHub App registration requires account-owner UI; no bundled client ID. Workspace access is read-only. Authorized file and Git LFS downloads are implemented with a 100 MiB cap and checksum validation, but progress/cancellation and live authorization are not verified. Remote revoke remains in GitHub settings.

## Development update · 2026-12-14

Assemblies create independent axis-aligned solids. No join, overlap, gap or aesthetic checks. Generated primitive UVs need material review. Provider output limits may truncate larger proposals. Manual API key changes start a separate history. Legacy shared-key records remain on disk, excluded from automatic loading.

## Development update · 2026-12-15

Material workflow currently creates one Principled material at a time and sets viewport color plus base color, metallic and roughness. It does not generate image textures or normal maps. Smart UV Project replaces UV coordinates on selected faces; retain a saved project copy when preserving authored UV layouts matters. Interactive Blender validation is pending.

## Phase 2 update · 2026-12-15

Module Manager governs visibility of Studio/Alice/GitHub and roadmap panels. Existing Python modules and registered operators remain loaded because Blender's built-in UI classes are registered at startup. It is not a general plugin discovery system. Declared prerequisites are enforced when toggling modules, and the UI reports unavailable prerequisites. An unreadable settings file falls back to displayed defaults, but writes are refused so that file is preserved. Broader service/dependency diagnostics and lazy loading are not implemented.

## Phase 2 update

Recovery snapshots are full compressed .blend copies and may consume substantial disk space. Retention currently applies only to timed automatic snapshots. Manual versions are retained until deleted. Restore opens the whole project, not individual components. Snapshots are stored in local user configuration and are not encrypted or copied to NAS.

## Expansion 03 progress

Asset Library importer operators depend on Blender version and installed format support. Metadata is cached locally and not encrypted. Hashing is limited to files up to 128 MiB, so duplicate detection excludes larger files. Indexed scripts and archives are never executed or extracted. Image thumbnails are generated in the running session; persistent thumbnail caching and 3D model previews are not implemented.

## Phase 2 implementation progress

LSL diagnostics are lexical hints and do not compile LSL/OSSL or certify grid compatibility. Starter templates cover only basic owner-message, touch and timer examples. The brace formatter creates a separate copy, but supports only basic braces, quotes and `//` comments. Multiple open text datablocks and `.txt` notecards use Blender's native text editor; formatting and selection behavior remain unverified. Texture Studio's classic maps now have separate Blender UV transform nodes, but their viewer appearance and package interoperability remain unverified. It does not implement image layers, painting, recoloring or automatic texture-map estimation.

## Expansion 10 progress

Performance Analyzer currently counts source mesh data and uses polygon fan triangulation as a triangle estimate. It does not include evaluated modifiers, GPU compression, render batches, LOD, physics or simulator load. Duplicate image detection compares normalized path strings, not image content.

## Expansion 09 progress

Archive support only inspects and extracts TAR-form OAR/IAR files. It does not reconstruct region objects, preserve permissions, resolve assets or deploy to a simulator. Extraction uses 20 GiB and 500,000 entry limits.

## Phase 2 implementation progress

Architecture tool currently generates single wall segments with rectangular openings and a Solidify modifier. Map assignment configures Blender nodes only. The existing COLLADA exporter does not yet bundle viewer-specific normal and specular material data for in-world use. No PBR workflow is included.

## Local provider progress

Local provider supports synchronous OpenAI-compatible chat-completion requests, optional Windows Credential Manager tokens, model discovery and explicit connection checks. Streaming and general capability/vision detection remain unimplemented. Rain has not been contacted or modified.

## GitHub asset progress

GitHub downloads require a registered GitHub App and authorized installation. Transfers are capped at 100 MiB. Git LFS batch retrieval validates the HTTPS action host, pointer size and SHA-256; the implementation still needs live repository/platform verification. Executable files are blocked by extension, not content scanning.

## Migration progress

Migration uses format importers available in the running Blender build. Native .max files are unsupported. Imported unit scale/material/hierarchy fidelity is not automatically assessed. Failed imports remove newly created objects, but may leave non-object datablocks allocated.

## Update Manager progress

Release discovery relies on repository tag naming and labels stable/beta channels using GitHub prerelease metadata. The development channel reports the latest public `main` commit and cannot compare the running build's source revision. Package installation, signatures, rollback and preference migration are not implemented; checks use synchronous network requests.

## Recovery component progress

Component restore appends an object and Blender-resolved datablock dependencies. It does not restore parent hierarchies, constraints, collection structure, animations or related object sets. The appended recovered object must be reviewed before use.

## Asset library progress

Asset annotations are local path keyed metadata. Moving or renaming a file disconnects its saved tags and approval state until manually reapplied.

## Local provider credential progress

Endpoint token storage uses Windows Credential Manager and is unavailable on other platforms. Model discovery currently expects OpenAI-compatible {data:[{id}]} responses. The UI can save token/model config and optionally query model IDs.

## Git LFS progress

Git LFS object downloads are capped at 100 MiB and depend on installed GitHub App permissions. The asset download path uses in-memory transfer and needs Windows/live repository verification.

## Architecture component progress

Architecture generators create editable blockout components. Roofs, stairs and railings do not include detailed trim, joinery or navigation checks; inspect generated placement before production use.

## Recovery comparison progress

Snapshot comparison checks object names only and cannot detect changed geometry, transforms, materials, modifiers or texture content.

## Project context transfer progress

Context import replaces notes, standards and decisions for the selected current project/provider scope. Export excludes conversation history, credentials and reference assets.

## Classic materials package progress

Classic package uses object/material names to match imported materials. It packages an existing DAE rather than exporting geometry itself. Viewer-specific normal/specular face assignments must be applied in a compatible viewer after texture upload. Height/bump maps are included for Blender but the classic viewer map slot expects tangent normal data. No PBR workflow is used.

## Height map conversion progress

Height-to-normal uses wrapped central differences and a 4 MP limit. Converted map appearance requires preview and strength tuning. The viewer workflow still requires uploading and assigning the normal map in-world.

## Texture adjustment progress

Texture adjustment operates on tagged diffuse maps in Blender shader nodes and is visible in compatible Blender rendering. It does not modify image pixels or guarantee the same appearance in OpenSim after map upload.

## Offset preview progress

Offset preview creates a new full-size image copy and is limited to 4 megapixels to constrain memory. It visualizes edge seams but does not repair them.

## Asset import safety progress

Asset Library .blend import appends or links one selected object. It does not merge the source collection hierarchy or open the source as a project.

## Asset thumbnail progress

Image preview icons are generated by Blender on demand and cached in the running session. Network image access may fail while a mount is unavailable. No model preview rendering yet.

## Recent asset view progress

Recently used reflects successful local import operations in the current profile. It is not synchronized between computers or repositories.

## Door and window progress

Door swing is controlled by rotating the hinge Empty around its local Z axis. Door/window components are geometric blockouts without finish materials or collision/navigation validation.

## Classic map UV progress

Independent per-map offsets, repeats and rotations are now present in source. Blender runtime behavior and OpenSim viewer transfer remain unverified.

## Alice reference image progress

Image support depends on the selected model and endpoint accepting image input. It supports one local PNG/JPEG/WebP file up to 5 MiB. No image is automatically selected, and a selected image is sent to the provider with the request.

## Component protection progress

Protection flags are per-object and are not inherited by child objects, linked collections or shared mesh users. Alice validation remains conservative but does not yet implement whole-component dependency protection.

## Architecture assembly progress

Grouping moves selected objects from their current collections into one new collection. Linked/read-only object restrictions and nested assembly merge behavior are not specially handled.

## Collection protection progress

Collection scope flags all objects in collections containing the selected objects, including nested collection contents traversed from those collection members. Review collection membership before applying.

## Local connection check progress

Local endpoint test sends a brief request only when the user checks the test option. Compatibility depends on OpenAI-style chat completion support.

## GitHub Asset Library integration progress

GitHub-fetched assets are marked Draft and stored in the local cache. Refreshing the index scans the cache root as well as configured roots.

## Current release-preparation issues · 2026-12-15

- Historical status (superseded 2026-12-15): Universal Import lacked MAX, Maya ASCII and STEP. Current source bundles MAX, 3DS and narrowed Maya ASCII importers. Runtime and fixture verification remains deferred; STEP is still blocked on a suitable redistributable dependency. OBJ now round-trips MTL diffuse colors/opacity, per-face assignments, and diffuse/bump/normal/specular/alpha texture references through content-addressed sidecars, with focused source and worker tests. General viewer shading of non-diffuse maps and compatibility across external OBJ/MTL readers still need validation.
- Standalone `.blend` import now retains supported UV layers, material names/colors/per-face assignments, one armature with matched groups and up to four influences, and supported image maps directly connected to recognized classic shader inputs. Packed images and safe relative external images are embedded in the `.nexus` asset result. It still does not evaluate modifiers or reconstruct curves, shape keys, actions, constraints, cameras/lights, linked libraries, collection/workspace state, arbitrary shader graphs, image color-space/mapping settings, or many other Blender datablocks. `zstandard==0.26.0` is pinned and declared for bundled builds; compressed conversion in a bundled runtime remains unverified. Blender 5 versioned headers and very old pre-2.5 big-endian files remain unsupported. This is partial interchange, not “everything Blender does.”
- The first Blender-free PySide6 shell now launches and has a limited local visual smoke check for startup, command tabs/docks, primitive creation/rendering, font selection and live 3D text mesh creation, Single/Quad and active-view framing. It is not a test build. CPU viewport performance, navigation, two-/three-view interaction, project save/reopen, importer UI and broader modeling are not verified. Embedded assets are preserved in source for editable projects up to a 512 MiB combined working set, but this project round-trip has not yet been validated; larger projects are read-only until streaming preservation is available. Standalone ChatGPT workspace authentication is now ported in source but needs runtime verification; animation/rigging, texture display and several required import/export formats remain incomplete. See `NEXUS_STANDALONE_FOUNDATION.md`.
- The Blender-free dispatcher routes `.blend`, `.dae`, `.fbx`, `.gltf`, `.glb`, `.ma`, `.obj`, `.stl`, and `.3ds`. The COLLADA reader imported a real 443.616 MiB static Copperwind manor (134 objects, 4,353,726 vertices, 1,451,242 faces) in 67.32 seconds; its exported 269.6 MiB DAE re-imported with the same object and mesh counts. CPU viewport-buffer preparation took 16.60 seconds. DAE imports supported diffuse material/image data and static geometry. A newer bounded path also parses skin-controller arrays and offers explicit Avatar review when the controller's source geometry, JOINT hierarchy and supported bind-space conditions are established; imported controllers remain unbound until creator approval, while ambiguous controller data remains preserved and export-blocked. Animation, cameras/lights, and full scene hierarchy are still not imported. Independent `pycollada` structural checks do not establish Viewer deformation; compiled Viewer parsing/OpenSim upload validation remain pending. Dense viewport preparation remains synchronous CPU work. The standalone glTF importer now reads supported material factors, base-color/normal image assets and UV sets, but not extensions, sparse accessors, metallic/roughness, alpha modes, skinning, animation, or full hierarchy. Maya ASCII and 3DS import supported mesh/material/map subsets and report their omitted data; see the current fidelity matrix. Standalone `.max` and `.step/.stp` readers remain unimplemented.
- Import operations use Blender-native parsers and are not sandboxed. Recovery snapshots and failed-import cleanup reduce risk but do not prove parser isolation. Batch work has progress between files but no cancellation.
- The independent updater is source-only and not compiled or wired into an installer. No production signing public key or signed release package exists, so production package installation is deliberately disabled. Download progress/pause/resume exists in source for named update ZIP assets. Startup health rollback, app handoff, update history/preferences and end-to-end verification remain incomplete.
- Host discovery found no Visual Studio/MSBuild, .NET SDK, Inno Setup compiler, Blender binary, Windows Sandbox/VM/WSL GUI environment. `dotnet` is present but reports no installed SDK. The native build and isolated interactive verification remain blocked on tools/environment.
- The attached directive allows a dedicated local install with synthetic data only with Nikki's explicit approval if stronger isolation is unavailable. A stronger isolated Windows GUI environment has not been established.
# Avatar / Avastar compatibility - historical implementation status (2026-12-17)

- Historical status superseded by the rig binding correction above: `.blend` import stores up to 256 influences internally but binds only where modifier ownership and group-index mapping are verified. Ruth2 is currently unbound; prior claims that its weights resolved were incorrect. This does not implement Avastar's full behavior or guarantee every Avastar file layout.
- Import also retains supported UV layers, material names/base diffuse colors, and per-face material slots (verified against a repository fixture and the supplied rig file). It does not resolve the Ruth2 file's external image references or translate arbitrary Blender/Avastar node graphs. A `.blend` imports the subset Nexus's scene model can represent; it does not yet transfer every Blender feature or datablock.
- Animation/actions, constraints, shape keys, material/texture setup, non-armature evaluated modifiers, full Blender scene/workspace state, and custom/Bento rigged DAE export remain unsupported. Current rigged DAE export remains restricted to the canonical classic 26-joint profile; no in-world deformation validation was performed.
- Some Avastar `.blend` files contain ambiguous/malformed vertex-group associations. Ambiguous ownership keeps affected geometry unbound with a warning; malformed weights still fail import rather than being guessed. COLLADA export enforces its own four-influence limit. Visual GUI review was not performed in this source-only increment.

## Native rigging / animation and `.blend` Action coverage - 2026-12-18

- The standalone scene supports native animation clips with bounded bone translation/Euler/quaternion curves, key interpolation, selected-bone pose keying, and undoable frame evaluation. This does not provide playback/timeline editing, animation layers, NLA blending, constraints, drivers, or animation export.
- `.blend` imports currently translate legacy Action F-curves only for pose-bone location and rotation paths that match the imported skeleton. Other channels and newer Action layouts are warned about and remain only in the preserved source. `Nexus_Rig_03.blend` has only a single key per imported curve, so it does not demonstrate moving animation.
- In that repository fixture all 19 mesh objects had stored weights but ambiguous vertex-group ownership. They import as explicitly unbound static geometry; Nexus does not claim the weights are editable. Ruth2's supplied file does resolve: 18 meshes and 38,057 weight rows across 128 bones.
- Inverse-bind matrices are derived from imported rest matrices; a separately authored source bind pose and Avastar-specific joint offsets are not yet independently represented. Shape keys, fitted mesh/Bento export, and rigged DAE animation remain unsupported. No viewer or grid deformation check was run.
- FBX import leaves out cameras, lights, morph targets, vertex colors, lines, picture tiling and the animation of objects and of bone sizes. It says so when a file has them. FBX files older than version 7.0 are refused.
- MAX, Maya Binary, STEP and USD are still unavailable in the standalone dispatcher. This increment does not close the universal-import fidelity roadmap.
## Independent rigged COLLADA coverage - current boundary (2026-12-18)

`pycollada` independently parses synthetic Nexus rigged exports for the four target profiles and verifies geometry, palette/weight arrays, material/UV references, matrices, shared skeletons, and a test-side two-joint deformation comparison. The real Nexus_Rig_03 export with reviewed export-only weight reduction is also independently parsed. Animation exports now use `pybvh` and Firestorm's viewer-derived parser in test references. These checks do not validate Avastar joint offsets or Fitted Mesh slider behavior. User-reported NLG acceptance applies only to the exact Ruth2 DAE and canonical BVH artifacts listed in `TEST_RESULTS.md`. Ruth2 remains unresolved until its original group-map ownership is authoritatively identified or explicitly chosen by the creator.
## Rigged DAE export of real imported avatars - 2026-12-18

`Nexus_Rig_03.blend` now exports as `sl_fitted` after explicit approval of an export-only four-influence reduction. The preview reports displacement against three synthetic joint-bend probes; this is not an imported animation, Avastar bind-pose equivalence check, or viewer/grid acceptance. The fixture's inverse-bind matrices are derived from imported rest transforms; its Avastar-specific source joint offsets/distinct bind pose are not represented. `.anim` and BVH are independently parser-tested. Nikki reports NLG playback for two exact canonical BVH files; `.anim` playback remains unverified and no authentic `.anim` fixture is available. Ruth2 still needs an explicitly reviewed map before rigged export.

## COLLADA controller deformation limits - 2026-12-19

Imported DAE controllers can be previewed only if their source inverse binds cancel the imported JOINT hierarchy at rest within `1e-4`. Both current Ruth2 DAE controllers fail this check on 103/103 joints (max/mean/RMS matrix-component residual `38.6978 / 5.89880285 / 10.95567557`). Raw XML inverse-bind data agrees with `pycollada` within `9.1e-7`; raw XML, `pycollada`, and Nexus joint globals agree within `1e-7`. Exact ID/SID palette resolution, Z-up/meter units, identity bind-shape, identity controller transform, and root references were checked; an inverse-bind transpose still fails all joints. The products vary by joint, ruling out one shared root offset. The known failure is a mismatch between source inverse binds and the DAE's own visual-scene joint transforms; why the file contains that mismatch remains unestablished. A temporary diagnostic pose is available only for compatible controllers and does not approve or alter them. Keep both real previews blocked until source bind context or documented exporter semantics establish a valid conversion. Existing explicit approval and export guards remain separate from this preview gate.

## Creator-authored COLLADA bind overrides (2026-12-19)

A creator can provide separate per-joint inverse-bind matrices for an unresolved COLLADA controller whose source bind check fails. Avatar review shows the source mismatch details and override count, initializes the editor from the source value for inspection, and requires an explicit matrix entry, detached preview, and confirmation before binding. Reset clears only the draft. Undo/redo covers setting and approving; fingerprints reject changed controller, attachment, mesh, or skeleton context. Approved matrices are stored on that mesh binding and used by export without replacing controller source arrays or bone transforms. Export remains blocked until all source-failing joints have explicit overrides and the complete effective neutral-bind check passes. No automatic correction or root offset is attempted.

Analytic tests cover source immutability, edited-joint evaluation, cancellation, stale context, undo/redo, persistence, export gating, and independent `pycollada` output. Both Ruth2 DAEs retain the established 0/103 source-bind result, 0 override count, unresolved binding, and export block. No real correction or Viewer behavior is claimed.

## Creator bind transform editor follow-up

The explicit COLLADA override editor now supports lossless rigid TRS entry (controller space, Z-up meters, intrinsic XYZ Euler degrees) while preserving exact matrix entry for scale, shear, reflections, gimbal lock, and out-of-range data. Source matrices are read-only and displayed separately. A creator can reset one joint to its source matrix or clear the draft. The unit/decomposition tests are analytic; both Ruth2 files remain uncorrected and blocked at 0/103. Keep Viewer compatibility and real authoring-context recovery open.
