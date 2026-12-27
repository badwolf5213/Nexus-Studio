# Nexus Studio roadmap

Dated 2026-12-23. This is a plan, not a record of finished work.

The standalone app has a solid core in modeling, UVs, import and export, and rigging. Much of the longer wish list exists only partly, in the older Blender-based build, and still has to be built in the standalone app.

This roadmap reflects the `Nexus-Development` branch at commit `d4bb8e8f`. The full test suite ran on Windows (Python 3.11) with no visible window: 616 tests, all passed. That does not show how the app looks or feels in use, or how anything behaves in-world. The newest test build is 0.1.60.

## What is built today

| Area | In the standalone app | Still missing |
| --- | --- | --- |
| Workspace | Scene Explorer, command tabs, assistant panel, one to four viewports, open-and-close sections, dark and light modes, preferences | Desktop visual review of recent work |
| Projects and recovery | `.nexus` files, undo and redo, automatic recovery, protected parts | Version timeline, named snapshots, comparisons |
| Modeling | Primitives, lines and curves, mesh editing, smoothing groups, booleans, bevel and other modifiers, 3D text, cloth drape, garment cloth fitting | More modifiers and spline tools; see `MODELING_BASICS.md` |
| UVs and materials | UV editor, projections, unwrap with seams, relax, stitch, island packing, AO maps, five classic map types | Baked highlights |
| Import | FBX, BLEND, DAE, glTF/GLB, OBJ, STL, 3DS, Maya ASCII, each with limits | MAX, Maya binary, USD |
| Export | FBX, DAE (static and rigged), OBJ, STL, BVH, `.anim` | `.anim` has not been tried in a viewer |
| Rigging and animation | Weight painting and transfer, ready-made Ruth2 v4 and Roth2 v2 weights by garment, rig profiles, keyframes | Avastar bind pose and joint offsets |
| Avatar and clothing | Shape sliders, reference avatar preview, fit diagnostics and previews with measurements | Trying it on real garments, morphs on your own meshes, posed-pose fitting |
| Live Mesh | Static meshes with diffuse textures to Aurora Viewer | Rigged meshes, other map types, broader Viewer testing |
| AI assistant (Nyx, formerly Alice) | OpenRouter with a choice of models, costs and a spending limit; ChatGPT sign-in ported | A live check of both sign-ins, scene actions through OpenRouter, Rain |

The older Blender-based build also has partial versions of the Asset Library, Recovery Manager, Texture Studio, LSL Script Studio, architecture tools, OAR/IAR handling, Performance Analyzer and updater (in `build_files/nexus_studio`). They are useful references, but no standalone versions of them were found apart from basic recovery.

## Phases

Phases run in order, and each one ends with a check you can do yourself. No dates are set.

### Phase 0: Confirm the foundation

- [x] Run the app on Windows and review the newest avatar preview
- [x] Start splitting `qt_app.py` into smaller files, testing after each step (five pieces moved out, about 11,900 lines left)
- [x] Bring README and status files up to date
- [x] Use a current test build on Windows and list what looks or feels wrong (0.1.76 on 2026-12-24: nothing found so far)
- [ ] Finish the 3D modeling work (see "3D modeling basics" below)

**Done when:** all the 3D modeling work is done, you have tried it on Windows, and all tests still pass. Only then does the version become 1.0.0.

### Phase 1: Finish the current avatar and clothing work

- [x] Richer Clothing Fit preview measurements and falloff
- [x] Ready-made Ruth2 v4 and Roth2 v2 weights, with a garment list
- [x] Cloth that hangs or fits snugly by garment type
- [ ] Try the ready-made weights and cloth fitting on real garments
- [ ] Skeleton remapping between rigs
- [ ] Faster mirrored weight painting on high-poly meshes

**Done when:** you can fit one of your own garments to a body, export it, and see it move correctly in-world.

### 3D modeling basics (current priority)

The tools a 3ds Max user expects, in five stages. The full checklist is in `MODELING_BASICS.md`.

- [x] Dragging parts of a mesh, Soft Selection, 3ds Max keys and mouse, view cube
- [x] 3ds Max style gizmos, a tool row above the views, Soft Selection gizmo
- [x] Drawing shapes in the view, resizing them later, segments, and copying by dragging
- [ ] The rest of stage 1, then stages 2 to 5

**Done when:** you can model a piece of furniture from start to finish using your 3ds Max habits.

### Phase 2: Protect and organize your work

- [ ] Project Version and Recovery Manager: named snapshots, milestones, restore, compare
- [ ] Integrated Asset Library: folders, search, tags, favorites, thumbnails

**Done when:** you can restore an older version of a build and drag a saved asset into a new one.

### Phase 3: Creator tools

- [ ] Modeling and UVs: selective bevel (seam-aware unwrap is done)
- [x] Architectural tools: walls, doors, windows, stairs, roofs, railings, collision shapes
- [ ] Texture Studio: layers, masks, recoloring, seamless repair, baked highlights and shadows, no PBR
- [ ] LSL Script Editor: highlighting, autocomplete, function reference

**Done when:** you can build, texture and script a simple house with a working door without leaving Nexus, apart from compiling in-world.

### Phase 4: AI assistant and local AI

- [ ] Plan the new AI: list what it must do, then research which models can do it
- [ ] Replace the ChatGPT integration with the chosen AI; the ChatGPT sign-in stays until the replacement works
- [ ] More approved assistant actions, with multi-step plans you can stop or undo
- [ ] Rain as an optional local provider, never required for building or testing
- [x] Separately billed API use only with your consent
- [x] Each user signs in with their own account and pays for their own use, with costs shown and a spending limit
- [ ] Turn a picture or an idea into a build, one visible step at a time
- [ ] Pause, redirect and resume a build
- [ ] Teaching mode: the assistant shows a step, or checks the user's own attempt

**Done when:** you give it a picture, watch it build, pause to change direction, and can undo the whole build.

### Phase 5: Virtual-world output and migration

- [x] LOD and physics models in export
- [ ] Performance Analyzer: triangles, textures, LOD, physics
- [ ] OAR and IAR import and export
- [ ] Live Mesh for rigged meshes and more map types
- [x] FBX, for 3ds Max migration
- [ ] MAX files
- [ ] Maya binary and USD later

**Done when:** one of your existing builds moves from 3ds Max through Nexus into your grid and looks right.

### Phase 6: Release

- [ ] Windows installer, only after features are finished
- [ ] Signed automatic updates, which need a signing key you control
- [ ] Quick-start guide and help pages

**Done when:** a clean Windows machine can install, update and roll back without losing projects.

## Waiting on outside information

These do not hold up the phases above. Each can start once the evidence arrives.

| Item | What unblocks it |
| --- | --- |
| Avastar bind pose and joint offsets | A file made in Avastar with known bind and offset settings |
| Ruth2 weight map ownership | Confirmation from the creator or another authoritative source |
| Mask-dependent avatar morphs | The Viewer bake inputs, with clear licensing |
| `.anim` playback | Upload a test file and report the result |
| Avatar preview accuracy | A side-by-side comparison with a running Viewer |

## Working rules

- Keep verified, working behavior as it is unless there is a clear reason to change it
- Commit every completed change; push only when asked
- No PBR, and no installers until features are finished
- Report exactly what was tested, and claim nothing in-world that was not tried in-world
- Leave the `lib/macos_arm64` submodule untouched

## Open decisions

- Whether the Asset Library and Recovery Manager should come before the rest of the avatar work
- Whether the older Blender-based features should be ported closely or redesigned
- Which leftover Blender source folders and test builds can be removed from the repository
- Whether OpenRouter replaces the ChatGPT sign-in for Nyx, or both stay















TODO

set up an issues on github (follow NLG viewer as template)

enable and set up a wiki

publish releases from Jenkins

create update system. update on load. update, close, restart

