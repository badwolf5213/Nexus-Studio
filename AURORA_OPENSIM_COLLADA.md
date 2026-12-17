# Native OpenSim COLLADA export

Built-in File > Export > OpenSim COLLADA (.dae), independent of Aurora AI, API keys and external add-ons.

## Modes
- Static: triangulated geometry, active UV map, per-corner normals, separate material groups (eight maximum), meters and Z-up.
- Rigged: undeformed base mesh, standard/Bento joint identifiers, one enabled linear vertex-group armature per file, rest-pose hierarchy, bind shape and inverse bind matrices, skin controller and normalized vertex weights.
- Fitted: same skin pipeline plus avatar collision-volume weights; requires at least one weighted collision bone per mesh.
- Rigged/fitted only: at most 110 weighted joints per mesh, max four influences per vertex. By default reject excess influences; optional explicit reduction keeps the four strongest and normalizes export weights without modifying the scene. All vertices must be weighted.
- Actual rest joint positions are written; the viewer determines whether to enable joint-position overrides. Preserve scene orientation by default, or choose a Y-forward to X-forward conversion if required.

The recognized names come from the Second Life viewer avatar_skeleton.xml (blob 6cfc0b0be284682bd42dc83bcee42acc60c74cf5); OpenSim viewers may differ. This is not an avatar skeleton creation/retargeting tool. Non-avatar weighted deform joints are rejected; non-bone vertex groups are ignored. All rigged objects must share a single armature and include mPelvis in the armature. Armature envelopes, modifier masks, dual-quaternion Preserve Volume, mirrored rigged mesh transforms, active shape-key values and unsupported modifier evaluation are rejected. Non-armature modifiers must be applied beforehand or explicitly excluded by disabling Apply Modifiers. No scene changes are applied.

## Limitations
No animation or morph-controller export, automatic LOD/physics generation, texture embedding or baking, material image references, mesh splitting, or viewer-specific vertex count enforcement. Textures are uploaded separately. Fitted/Bento/custom-joint output needs actual viewer and grid testing, including canonical rest pose/bone-axis conventions and viewer-specific joint restrictions.

## Acceptance tests
Run both tests in each built fork:
```
blender --background --factory-startup --python-exit-code 1 --python tests/python/aurora_opensim_export_test.py
blender --background --factory-startup --python-exit-code 1 --python tests/python/aurora_opensim_rig_test.py
```
Use the corresponding Bforartists executable for that fork. Validate DAE against COLLADA 1.4.1 XSD. Test static material mapping, dimensions, multiple objects, negative scale and non-meter units against Blender 4.5 exports. Upload a known-good standard avatar garment, Bento rig, fitted garment and custom joint-offset fixture in a disposable OpenSim test region; compare bind pose, skin weights, deformation, material faces, and joint overrides with a known-good legacy DAE. Test all LOD/physics variants separately. Do not merge or distribute until these checks pass.

Status: source prototype, not compiled, runtime-tested, schema-validated or verified in OpenSim.

## Standalone application path

The Blender-free standalone branch now provides a separate static DAE export action in File and Utilities. It writes COLLADA 1.4.1, meter units, Z-up, baked object transforms, polygon faces, active UVs and diffuse colors. Assigned diffuse images are written beside the DAE as content-addressed texture sidecars and referenced through COLLADA image/material bindings, so a compatible viewer can resolve them from the same directory. DAE import supports triangles, polylist, polygons, triangle fans and strips, and imports local diffuse material images when their references resolve inside the source DAE folder; remote and escaping paths are rejected. Imported image bytes enter the `.nexus` project asset store through the ordinary import result path. Real Copperwind static meshes up to 443.616 MiB have been imported in local source profiling, including a 4.35-million-vertex manor. To texture different faces independently, create or select a material, load its Diffuse Texture, select one or more polygons in Face mode, and choose **Assign to Selected Faces**. Repeat with other images/materials as needed; **Use Object Material on Faces** clears those overrides. Per-face classic material bindings are exported as separate COLLADA polygon groups; each material may reference its own diffuse image sidecar, and the importer restores per-face assignments and embedded project assets. The OpenGL viewport previews each assigned image using per-face active UVs; CPU fallback displays diffuse colors only. Texture preview limits images to 16 megapixels and its shared cache to 128 MiB. This implementation is source-tested but still needs visual desktop verification. Bump/normal/specular/alpha maps, rigs, animation, LODs and physics geometry are still omitted. The DAE and its AuroraTexture sidecar images must stay together for manual viewer upload. It is for manual upload through a compatible OpenSim viewer, not direct upload into a grid. Schema validation and upload against Aurora Viewer/OpenSim remain unperformed. OpenSimulator's upload path is viewer-mediated and depends on grid mesh-upload configuration; viewer LOD and physics settings affect upload and in-world behavior. See the [OpenSimulator mesh overview](https://opensimulator.dev/wiki/Mesh) and [mesh upload guide](https://opensimulator.dev/wiki/How_To_Upload_Mesh).

The standalone material controls can load a diffuse image into the project, assign it to the selected material, show whether the image is embedded, and clear the assignment. Images are content-addressed in the `.nexus` asset store; the DAE exporter writes the referenced source image beside the DAE. Individual files are limited to 256 MiB and 67 megapixels, with the project retaining its 512 MiB editable-asset limit. Bump, normal, specular and alpha assignments are not part of this viewer DAE texture path.

### Aurora Viewer DAE compatibility review

The local NLG Viewer source accepts DAE, glTF and GLB in its mesh upload workflow. For DAE, `crates/aurora-assets/src/import_mesh/collada.rs` parses COLLADA geometry into viewer mesh structures; the upload path then generates or accepts LOD and physics inputs, encodes the viewer mesh asset, requests upload permission and a fee quote, and posts that encoded asset. The original DAE is not uploaded unchanged. Its DAE parser accepts `triangles`, `polylist` and `polygons`, handles meter units/up axis, material bindings, UV set 0 and supported skinning, and rejects polygon holes and polygons over 4,096 corners.

Aurora's static exporter emits `polylist`, which is supported by that parser. It rejects an individual polygon above the viewer's 4,096-corner limit with an actionable error. This limit is per polygon; it is not a high-poly triangle cap. The inspected NLG parser does not impose a fixed aggregate DAE file-byte cap; its constraints arise from allocations, per-geometry model splitting, mesh-asset section bounds, and the viewer's generated-model allowance (768 by default). Source review establishes format-level compatibility only: the generated DAE has not yet been parsed by a compiled NLG Viewer or uploaded to an authorized OpenSim test grid. Export remains static geometry with one material per object; assigned diffuse images are included as external sidecars, but bump/normal/specular/alpha maps, rigging, LOD and physics export are not implemented in the standalone exporter.

Format roles are intentional: `.nexus` is the native project format; source formats such as `.blend`, `.ma`, `.max`, `.obj` and `.fbx` are import/migration formats as implemented; OBJ and DAE export are present in the standalone source, while FBX export remains required work; DAE is the format used for the OpenSim viewer-mediated mesh-upload workflow. Grid compatibility does not imply that every source format is also a grid-upload format.

## CI and XML names
The isolated smoke workflow loads the committed modules into portable upstream Blender, not a compiled fork. It checks generated DAE fixtures against the Khronos COLLADA 1.4.1 schema on Linux. Object/material names are converted to XML-safe names in export only; collisions among normalized object names are rejected. Source names remain unchanged.
