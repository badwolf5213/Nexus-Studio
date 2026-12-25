# Test results

## Swift Loop, Loop Tools, Turn, Split and Create (2026-12-25)

- Full `tests/standalone` suite on Windows 11, Python 3.11.9, no visible window: **1,498 run, 1,498 passed, 0 failed, 0 skipped**. 26 tests are new, in `test_loops.py`. One test that lists the buttons of each level was changed.
- Swift Loop was tried on every edge of a divided box, Turn and Split on random edges of solids. Models stayed whole, and every refusal left the model unchanged.
- Tested in a hidden window: the loop preview and click at the Vertex, Edge and Polygon levels, closing a gap with Create, Undo Point, Escape, and all the buttons.
- The previews and the Modify boxes were checked by eye in off-screen pictures, with Qt's software renderer. No graphics card was used.
- At the Edge level the Constraints button left the row above the views to make room for Swift Loop. It is still in the Modify tab and the right-click menu, and comes back while a constraint is on.
- Different from 3ds Max: Turn works on edges you can see, one step per click. Create uses points at open borders and does not add new points in empty space. Swift Loop has no extra keys.
- Nothing here was tried in the running app or beside 3ds Max.

## Lights and Paint Light (2026-12-25)

- Full `tests/standalone` suite on Windows 11, Python 3.11.9, no visible window: **1,472 run, 1,472 passed, 0 failed, 0 skipped**. 22 tests are new, in `test_lights.py`. Two tests that list the Display menu and the UV / Materials boxes were changed.
- Tested in a hidden window: placing lights, dragging Aim, Cone and Reach, one undo step per drag, the settings box, Paint Light, painting twice, and Take Off.
- The shader that lights the views ran in Qt's software renderer. At 100 spots for each kind of light it differed from the Python rule by at most 0.5 of 255. No graphics card was used.
- Painted light on an open floor is within 1 of 255 of the same rule. Shadows of a plate fall where they should for all three kinds.
- Checked by eye in off-screen pictures: a small room with two lights, before and after Paint Light, and the new boxes in the dark look.
- Painting four simple models at 1024 x 1024 took 3 to 5 seconds each.
- Different from 3ds Max: a click hangs the light above the spot, Spot and Direct always have an Aim square instead of separate Target and Free kinds, there is always some background light, and when no light is on the views keep their usual light.
- The views show no shadows, and use at most 8 lights at once. Paint Light uses all of them.
- Nothing here was tried in the running app, in a viewer or in-world, or beside 3ds Max.

## The command column in the 3ds Max style (2026-12-25)

- Full `tests/standalone` suite on Windows 11, Python 3.11.9, no visible window: **1,450 run, 1,450 passed, 0 failed, 0 skipped**. 9 tests are new, in `test_command_column.py`. Tests that looked for the old tab names and places were changed.
- Tested in a hidden window: Command, Nexus and Nyx at the bottom; the Modify boxes at every level; adding from the Modifier List; Keyboard Entry; Hide and Freeze; opening with a window layout saved before there was a Nexus tab.
- Every page except Avatar's lower boxes was checked by eye in off-screen pictures, dark, and Hierarchy also light.
- Different from 3ds Max: UV / Materials and Avatar have their own icons, and there are no Lights, Cameras or Helpers to create.
- Nothing here was tried in the running app or beside 3ds Max.

## The UV Editor in the 3ds Max style (2026-12-25)

- Full `tests/standalone` suite on Windows 11, Python 3.11.9, no visible window: **1,441 run, 1,441 passed, 0 failed, 0 skipped**. 17 tests are new, in `test_uv_edit.py`.
- Tested in a hidden window: selecting points, edges, polygons and whole pieces; the frame and the other tools with the mouse; one undo step per change.
- The window was checked by eye in off-screen pictures, wide and narrow, dark and light, and the Checker on a box.
- A model with 16,000 polygons: 0.24 s to open its map.
- Different from 3ds Max on purpose: a square of the Freeform frame resizes evenly, and stretches only while Ctrl is held; Freeform is the tool at the start.
- Nothing here was tried in the running app or beside 3ds Max.

## The UV / Materials tab in the 3ds Max style (2026-12-25)

- Full `tests/standalone` suite on Windows 11, Python 3.11.9, no visible window: **1,424 run, 1,424 passed, 0 failed, 0 skipped**. 21 tests are new, in `test_uvw_map.py`.
- Four boxes: Material, UVW Map, Unwrap UVW, Extras. UVW Map keeps an orange frame with the object; dragging it was tested in a hidden window (move, size, turn; Escape and one-step undo).
- The frame and the tab at 240 and 320 pixels wide were checked by eye in off-screen pictures.
- A ball with 16,000 polygons: 0.07 s per change of the frame, Face 0.8 s.
- Different from 3ds Max on purpose: Cap starts switched on, and Planar faces the thin side of a flat model or the selected polygons instead of always Z.
- Nothing here was tried in the running app or beside 3ds Max.

## Pictures on selected polygons (2026-12-25)

- Full `tests/standalone` suite on Windows 11, Python 3.11.9, no visible window: **1,403 run, 1,403 passed, 0 failed, 0 skipped**. 7 tests are new, in `test_uv_pictures.py`.
- Put Picture: two pictures on one box in a hidden window, one undo step each; the same picture is stored once; a broken file changes nothing.
- Fault: the Box projection mirrored pictures on the left, back and bottom. Now no side is mirrored. UV maps made before keep their old layout.
- Nothing here was tried in the running app.

## Unwrap methods (2026-12-25)

- Full `tests/standalone` suite on Windows 11, Python 3.11.9, no visible window: **1,396 run, 1,396 passed, 0 failed, 0 skipped**. 11 tests are new, in `test_uv_methods.py`.
- Nikki's own text ("Nexus Studio", 810 polygons): 154 pieces before, 21 now. No overlap. It uses 9% of the square instead of 38%, because the whole word stays on one line, so the letters are about half as sharp at the same picture size.
- A ball with 16,000 polygons: Flatten 3 s, Diamond 2 s, the others 10 to 13 s.
- What 3ds Max does with the top and bottom in Box No Top was not found. Nexus lays them out small.
- Nothing here was tried in the running app or beside 3ds Max.

## Text can be edited (2026-12-25)

- Full `tests/standalone` suite on Windows 11, Python 3.11.9, no visible window: **1,385 run, 1,385 passed, 0 failed, 0 skipped**. 11 tests are new, in `test_text_editing.py`.
- Fault: the side walls of 3D Text faced the opposite way from its front and back, so Shell and Bevel refused it, and its front was cut into triangles. Now it is closed, faces outward and has whole letter faces.
- 379 of the fonts installed on the laptop, text "Bag 8&Qx", 2 m high: Shell worked on 378 and Bevel on 360. The others are rough or decorative fonts, and 13 of them do not give a closed model. Five very rough fonts (Camouflage) were left out because they are slow (up to 32 s), and time ran out before the rest.
- Largest Bevel of "Nexus Studio" in Arial, 2 m high: 15 mm, before 0.6 mm.
- Nothing here was tried in the running app.

## Live Mesh finds both Viewers (2026-12-25)

- Full `tests/standalone` suite on Windows 11, Python 3.11.9, no visible window: **1,374 run, 1,374 passed, 0 failed, 0 skipped**. 7 tests are new, in `test_live_mesh_viewers.py`.
- Fault: 0.1.99 looked for the Viewer's key only in `Nexus/AuroraViewer`, a folder no Viewer uses, so Live Mesh could not connect.
- The source connected to a running Northern Lights Grid Viewer 0.6.16.57_dev on the laptop. No model was sent. Aurora Viewer itself was not tried; its folder comes from its source code.

## Preserve UVs, Loop and Ring for polygons, Target Weld for edges (2026-12-25)

- Full `tests/standalone` suite on Windows 11, Python 3.11.9, no visible window: **1,367 run, 1,367 passed, 0 failed, 0 skipped**. 18 tests are new, in `test_preserve_uvs.py`.
- Preserve UVs: pictures stay in place on flat models for random moves, also far past the neighbors, and on a turned and stretched box where every side has its own picture. Separate pieces stay separate. The preview while dragging equals the result. Undo brings everything back.
- Loop and Ring for polygons on a grid and around a box; they stop at polygons that do not have four corners.
- Target Weld for edges: by dragging and by clicking, in a hidden window; edges inside the surface and joins that would twist the model are refused without changes.
- Fixed: typing a turn or scale for selected points or edges in the Modify tab stopped with an error.

Nobody has tried this in the running app or on a graphics card, compared it with 3ds Max side by side, or looked at it in-world.

## Remove, Constraints, chamfer depth and Repeat Last (2026-12-25)

- Full `tests/standalone` suite on Windows 11, Python 3.11.9, no visible window: **1,349 run, 1,349 passed, 0 failed, 0 skipped**. 24 tests are new, in `test_poly_remove.py`, `test_constraints.py` and `test_chamfer_depth.py`.
- Remove: points and edges go and the surface stays closed; selections that would leave a hole or a surface touching itself are refused without changes.
- Constraints: parts slide along edges, on the surface or along the normal, and stop before they reach the next point.
- Chamfer depth: hollow, flat, round and sharp, with undo. Separate runs outside the suite checked three widths, four segment counts and depths from -100 % to 100 %: no inward-facing and no zero-size triangles.
- Fixed: corners where three or more chamfered edges meet had small dents with more than one segment. They are now rounded, which takes more triangles. One older test expected the old polygon count of such a box (50) and now expects 114.
- The buttons in the row above the views were checked by eye in a hidden window.

Nobody has tried this in the running app or on a graphics card, compared it with 3ds Max side by side, or looked at it in-world.

## FBX (2026-12-25)

- Full `tests/standalone` suite on Windows 11, Python 3.11.9, no visible window: **1,325 run, 1,325 passed, 0 failed, 0 skipped**. 25 tests are new, in `test_fbx.py`.
- Models, places, groups, links, smoothing groups, materials, pictures, weights and bone animation come back the same after export and import, with either up axis.
- Blender 4.2 and the Autodesk FBX Converter 2013.3 both read files made by Nexus: shapes, materials, pictures and an animated Ruth2 body within 0.000001 m. These checks ran outside the suite.
- Files made by Blender, and the same files saved again by the Autodesk converter as binary and as text, were read by Nexus within 0.0000014 m, animation included. Exception: with Blender's experimental "Apply Transform" option one skewed model lands elsewhere; Blender reads that file the same way.
- Three real avatar files were read: Ruth_Bones.fbx (17 models, 128 bones) and two Second Life skeletons that were stored in the wrong units. The Ruth2 body matches its DAE version within 0.000005 m.
- Damaged, cut-off and too old files are refused, cancelling leaves nothing behind, and pictures outside the folder of the file are not opened.
- In a hidden window: the menu entry, the button, the FBX Export window, export, import and undo.

Nobody has tried this in the running app, in 3ds Max, Maya or Unity, in a Viewer or in-world.

## Roofs (2026-12-25)

- Full `tests/standalone` suite on Windows 11, Python 3.11.9, no visible window: **1,300 run, 1,300 passed, 0 failed, 0 skipped**. 17 tests are new, in `test_roofs.py`.
- Ridges, hips and valleys: every slope is flat and together they cover the outline exactly once, for eight fixed and 60 random outlines. Separate runs outside the suite checked about 11,000 more (rooms with right angles, crooked and round ones) without a failure.
- Every roof is closed in all four kinds, turned each way, with and without overhang; known heights and volumes.
- Roofs on rooms follow height, thickness, undo, redo, copies and moved rooms, and stop following when they are edited.
- With the mouse in a hidden window: clicking a room, drawing a roof beside it, dragging the Slope and Overhang squares, and the settings in the Modify tab.
- Eight houses were checked by eye in pictures with exact depth, from two sides. The simple drawing used without a graphics card shows dark stripes on large slopes; those are not in the model.

Nobody has tried this in the running app or on a graphics card, or looked at a roof in-world.

## Stairs and railings (2026-12-25)

- Full `tests/standalone` suite on Windows 11, Python 3.11.9, no visible window: **1,283 run, 1,283 passed, 0 failed, 0 skipped**. 22 tests are new, in `test_stairs.py`.
- Stairs: every part is a closed surface in all four kinds, three styles, with and without side boards and railings, turned both ways, and in odd sizes. Even steps, known volumes, materials and the floor stay when the settings change.
- Railings: closed on open, closed, sloped and round lines with every filling; posts at ends and corners; upright on lines drawn in a side view.
- With the mouse in a hidden window: drawing every kind of stairs and a railing, dragging the orange squares, and the settings in the Modify tab.
- Fixed: ending a wall with Done, or by choosing another tool, left a plain line instead of a wall (since 0.1.94).
- Stairs, railings and the panels were checked by eye in pictures.

Nobody has tried this in the running app or on a graphics card, or walked up the stairs in-world.

## Walls, doors and windows (2026-12-25)

- Full `tests/standalone` suite on Windows 11, Python 3.11.9, no visible window: **1,261 run, 1,261 passed, 0 failed, 0 skipped**. 30 tests are new, in `test_walls.py`.
- Walls: closed surface and the right volume for rooms, straight, sharp-cornered and round walls, thickness to the left, center and right, and a material for each side.
- All nine kinds of doors and windows are closed in every combination of their switches, shut, partly open and open.
- Openings follow moving, resizing, copying, mirroring, arrays, undo and redo, and stay when a door is edited by hand.
- With the mouse in a hidden window: drawing a room, placing doors and windows from the side and from above, and dragging the Slide, Open, Height and Thickness squares.
- A room, all kinds of doors and windows, and the panels were checked by eye in pictures.

Nobody has tried this in the running app or on a graphics card, or walked through a doorway in-world.

## LOD models, physics shapes and land impact (2026-12-25)

- Full `tests/standalone` suite on Windows 11, Python 3.11.9, no visible window: **1,231 run, 1,231 passed, 0 failed, 0 skipped**. 17 tests are new, in `test_upload_models.py`.
- Simpler models: closed models stay closed, sizes and outlines stay, textures do not flip, materials do not vanish. Damaged models, loose pieces, and turned, stretched and mirrored objects.
- Physics shapes: Wrap, Box, Wrap Each Piece and Follow the Model. Land impact was compared with numbers worked out separately from the viewer formula.
- Files: same object names, materials and bones in every file, also for a rigged model. The LOD files were read back into Nexus.
- Real models: chair with 9,776 triangles in about 2 seconds, cafe table in under 1 second. The simpler Ruth2 body (12,338 triangles, 2 seconds), chair and table were checked by eye in pictures, and so was the panel.

Nobody has tried this in the running app or on a graphics card, uploaded the files with a Viewer, or compared the land impact in-world.

## Unwrap, seams and AO map (2026-12-24)

- Full `tests/standalone` suite on Windows 11, Python 3.11.9, no visible window: **1,214 run, 1,214 passed, 0 failed, 0 skipped**. 23 tests are new, in `test_uv_unwrap.py`.
- Unwrap: box, ball, cylinder, ring, odd and damaged models, an imported chair with 9,416 polygons, and the Ruth2 body with 21,306 polygons (3.3 seconds, no folded polygons).
- Seams through edits, undo, saving and Edit Poly levels. Relax and Stitch. Refused and canceled work changes nothing.
- AO map: open shapes stay white, corners get dark, and place, size and mirroring do not matter. Ruth2 took about 8 seconds at 1024 and 25 seconds at 2048. Pictures were checked by eye.
- One click on a ring without a UV map made the UV map and the AO map in about 10 seconds in a hidden window. The two boxes, the UV Editor and the pink seam lines were checked by eye in hidden pictures.
- Found and fixed: the math library could crash the program when two parts of Nexus did heavy math at the same time.

Nobody has tried this in the running app yet, on a graphics card, in a Viewer or in-world.

## Edit Poly (2026-12-24)

- Full `tests/standalone` suite on Windows 11, Python 3.11.9, no visible window: **1,191 run, 1,191 passed, 0 failed, 0 skipped**. 18 tests are new, in `test_edit_levels.py`.
- Edits follow when the size, line or modifiers below change: pulled out polygons keep their size, cuts stay on the surface, and edits turn along with the model. Two Edit Polys with a modifier between them.
- Names, switches, copies, order, removing, collapse, undo, saving and opening, a moved and turned pivot, copies of objects, face materials, refused changes and damaged data.
- Separate check with random modifiers and edits: 10,242 times another level was opened, and the finished model never changed.
- A model with 9,600 polygons and 1,600 of them pulled out opens its lowest level in about 1 second and changes size in 0.3 seconds on this laptop.
- Simulated clicks through the levels, the list buttons and the right-click menu. The panel was checked by eye in a hidden picture.

Nobody has tried this in the running app yet.

## FFD (2026-12-24)

- Full `tests/standalone` suite on Windows 11, Python 3.11.9, no visible window: **1,173 run, 1,173 passed, 0 failed, 0 skipped**. 12 tests are new, in `test_ffd.py`.
- All three sizes: a new cage changes nothing, and moving or doubling the whole cage moves or doubles the model exactly. Points outside the box, flat models, models made from lines, saving, undo, refused values and a pivot that moves, turns or changes size.
- Simulated clicks, Ctrl + clicks, dragging a point, an arrow and a selection box, Escape, Reset, the menus and the Modify tab.
- The cage, its points and the button row were checked by eye in a hidden picture, and Noise as well.

Nobody has tried this in the running app yet.

## Modifier list and Noise (2026-12-24)

- Full `tests/standalone` suite on Windows 11, Python 3.11.9, no visible window: **1,161 run, 1,161 passed, 0 failed, 0 skipped**. 14 tests are new, in `test_modifier_list.py` and `test_noise.py`.
- Collapse To and Collapse All on models and lines, undo, and refused changes. The model keeps exactly the same points.
- Simulated clicking through the list, check boxes, renaming, dragging, the right-click menu and the Up and Down buttons.
- Noise: smooth, repeatable, within its strength, closed models stay closed, and it follows a pivot that moves, turns or changes size. Simulated drags of its squares and its settings in the Modify tab.
- The list was checked by eye in a hidden picture.

Nobody has tried these in the running app yet.

## Cut and Paint (2026-12-24)

- Full `tests/standalone` suite on Windows 11, Python 3.11.9, no visible window: **1,147 run, 1,147 passed, 0 failed, 0 skipped**. 26 tests are new, in `test_cuts.py` and `test_painting.py`.
- Cut: over many polygons, through corners, with bends inside polygons, closed lines, a closed line inside one polygon, dented polygons, and damaged data. Materials, smoothing groups and UV maps keep their place.
- Cut: 120 random lines on turned and unevenly scaled boxes in Perspective. Every cut that was made left the box closed with the same volume.
- Paint: the form of one touch, smoothing, Put Back, a selection as limit, thin plates, and turned and mirrored objects.
- Simulated clicks, strokes, Undo Point, Escape, Backspace, Enter, right-click and the menus. The button row fits at every level.
- The cut line, the brush and the row were checked by eye in hidden pictures.

Nobody has tried these in the running app yet.

## Freeze and layers (2026-12-24)

- Full `tests/standalone` suite on Windows 11, Python 3.11.9, no visible window: **1,121 run, 1,121 passed, 0 failed, 0 skipped**. 16 tests are new, in `test_layers.py`.
- Freezing alone, through a layer, a parent and a group; refused changes; selecting, picking and dragging a box past frozen objects.
- New objects, copies, detached parts, groups and imports in the right layer; renaming, moving, deleting, undo, saving and opening, and damaged data.
- Simulated clicks on the Layers list, its buttons and check boxes, the Scene Explorer and the right-click menus.
- Gray drawing in the software view and in the data prepared for the graphics card. No real graphics card was used.
- Found and fixed: the message that explains why a frozen object cannot be selected was replaced at once by the normal status line.
- The Layers list was checked by eye in a hidden picture, at two widths.

Nobody has tried this in the running app yet.

## Reference pictures (2026-12-24)

- Full `tests/standalone` suite on Windows 11, Python 3.11.9, no visible window: **1,105 run, 1,105 passed, 0 failed, 0 skipped**. 24 tests are new, in `test_reference_pictures.py`.
- All six sides against the cameras, placing, saving and opening, undo, refused values, Lock, and an OBJ export that is the same with and without a picture.
- Reading PNG, JPG and BMP files, a photo larger than 2,048 pixels, a photo stored on its side, and broken files.
- Simulated dragging, sizing and turning in the flat views, Set Size, Exact Values, Delete, Escape and right-click.
- Pixel colors of the software-painted picture: not mirrored, turned, flipped, half strength, and in Perspective.
- The graphics-card drawing was checked with a stand-in only. No real graphics card was used.
- The views, the row and the panel were checked by eye in hidden pictures.

Nobody has tried this in the running app yet.

## Weld for lines (2026-12-24)

- Full `tests/standalone` suite on Windows 11, Python 3.11.9, no visible window: **1,081 run, 1,081 passed, 0 failed, 0 skipped**. 12 tests are new, in `test_line_welds.py`.
- Every pair of ends, lines in one and in several objects, chains of lines, curves that keep their form after Break and Weld, and undo.
- A star and a circle were trimmed, welded into one outline and extruded into a closed solid.
- Simulated dragging, two clicks, a click where ends touch, the Weld Touching button after Trim, Escape and right-click.
- The rings, a drag, the row and the panel were checked by eye in hidden pictures.

Nobody has tried this in the running app yet.

## Break, Trim and clearer check boxes (2026-12-24)

- Full `tests/standalone` suite on Windows 11, Python 3.11.9, no visible window: **1,069 run, 1,069 passed, 0 failed, 0 skipped**. 21 tests are new, in `test_line_cuts.py`.
- Break: open and closed lines, one or several cuts, curves that keep their form, one line of several in an object, and undo.
- Trim: ends, middles, closed lines, curves cut exactly on the other line, a line that crosses itself, turned, scaled and hidden lines, and 40 places around a star and an ellipse.
- Simulated clicks and drags, the red piece, the menus, right-click to stop, and a message when nothing crosses.
- Found and fixed: while adding a point to a straight line, the yellow dot was not exactly under the mouse. The point itself was placed correctly.
- Trim, the row, the menus and the check boxes were checked by eye in hidden pictures.

Nobody has tried these in the running app yet.

## Ellipse, Polygon, Star, Helix and Text lines, and Fillet (2026-12-24)

- Full `tests/standalone` suite on Windows 11, Python 3.11.9, no visible window: **1,048 run, 1,048 passed, 0 failed, 0 skipped**. 21 tests are new, in `test_line_shapes.py`.
- Form and size of every shape, rounded corners, a Helix that turns both ways and narrows, and saving. A Sweep along the Helix and extruded shapes and letters are closed; the hole of an O stays open.
- Fillet: exact arcs, sharp and tilted corners, several corners at once, a radius that is too large, open lines, and several lines in one object, with undo.
- Simulated drawing in five views, and dragging Fillet, the Radius box, the right-click menu, the panel settings, a missing font and Cancel.
- Found and fixed: a Helix with much Bias dipped slightly, and the row of buttons became too wide.
- The shapes, a spring, solid letters, a Fillet drag and the panels were checked by eye in hidden pictures.

Nobody has tried these in the running app yet.

## Tube, Pyramid, Prism, Wedge and Rounded Box (2026-12-24)

- Full `tests/standalone` suite on Windows 11, Python 3.11.9, no visible window: **1,027 run, 1,027 passed, 0 failed, 0 skipped**. 6 tests are new, in `test_shapes.py` and `test_shape_drawing.py`.
- Every new shape is closed, faces outward and has the exact size and the right volume, with few and with many segments. The rounded parts of the Rounded Box are exactly round.
- Simulated drawing in all seven views, the buttons with and without Draw in the view, and dragging the Inner radius, Ridge and Rounding squares, with undo.
- Found and fixed: squares of the Prism covered each other from above, and a label could hide the square of another size.
- The shapes with their squares and the Create tab were checked by eye in hidden pictures.

Nobody has tried these in the running app yet.

## Copying polygons, Exact Values and the right-click menus (2026-12-24)

- Full `tests/standalone` suite on Windows 11, Python 3.11.9, no visible window: **1,021 run, 1,021 passed, 0 failed, 0 skipped**. 16 tests are new, in `test_part_tools.py`.
- Copying: simulated Shift + drag and the Copy button, as a new object and as a loose piece, the preview, cancelling, undo, Soft Selection, and the refusal for models attached to a skeleton.
- Exact Values: every row against known places and sizes, one undo step for each number, centimeters, a turned object, Local and World axes, and the points of a line.
- Menus: the entries of every level, greyed-out entries, and that a right click keeps the selection.
- The menu, the panel, the copy window and the drag preview were checked by eye in hidden pictures.

Nobody has tried these in the running app yet.

## Array, Measure Distance and the splash screen (2026-12-24)

- Full `tests/standalone` suite on Windows 11, Python 3.11.9, no visible window: **1,005 run, 1,005 passed, 0 failed, 0 skipped**. 31 tests are new: `test_arrays.py`, `test_measuring.py`, and one for the splash screen.
- Array: known places and directions for rows, stairs, grids, full and part circles, straight, cornered, closed, sloped and upright lines, several objects, groups and links.
- Simulated clicks and drags of the handles, Cancel, Escape, undo, changing the kind, and Pick Center and Pick Line.
- Measure Distance: sticking to corners in three views, dragging ends, and that it leaves the scene unchanged.
- Rows, a grid, a circle, copies along a line, measurements and the splash screen were checked by eye in hidden pictures.

Nobody has tried these in the running app yet.

## Mirror and Symmetry (2026-12-24)

- Full `tests/standalone` suite on Windows 11, Python 3.11.9, no visible window: **974 run, 974 passed, 0 failed, 0 skipped**. 37 tests are new, in `test_symmetry.py`.
- Symmetry: 60 uneven balls cut at random places and angles all gave closed models. Also checked: known volumes, every axis, polygons that cross the mirror several times or have corners on it, textures, materials, smoothing, line models, pivot changes, saving and undo.
- Mirror: every axis choice for plain, turned, scaled and already flipped objects, copies, several objects, groups and links. An exported OBJ file keeps its outside outside, and data for the Viewer was built; no Viewer received it.
- Simulated clicks and drags in the front view, Cancel, Escape, undo and changes in the Modify tab. The result was checked by eye in hidden pictures.
- Found and fixed: an object with a scale below zero was drawn too dark, because it was lit from the inside.

Nobody has tried these in the running app yet.

## Bend, Twist, Taper and Stretch (2026-12-24)

- Full `tests/standalone` suite on Windows 11, Python 3.11.9, no visible window: **937 run, 937 passed, 0 failed, 0 skipped**. 25 tests are new, in `test_deforms.py`.
- Forms were compared with known sizes: the circle of a bend, the volume of a taper, the length and middle of a stretch, and the angle of a twist. X, Y and Z give the same form.
- The form stayed the same after moving or turning the pivot, saving and undo, and it follows changes to the line of an extruded model.
- Simulated drags of the squares in the front and perspective views, also for a model that points at the viewer, and changes in the Modify tab. The result was checked by eye in hidden pictures.
- Found and fixed: a model with polygons that are not flat could not be sent to the Viewer. The new data was built without errors; no Viewer received it.
- One drag step on a model of 11,250 polygons took about 3 milliseconds, and working out its form about 90.

Nobody has tried these in the running app yet.

## Loft for lines (2026-12-24)

- Full `tests/standalone` suite on Windows 11, Python 3.11.9, no visible window: **912 run, 912 passed, 0 failed, 0 skipped**. 18 tests are new, in `test_lofts.py`.
- Models between squares, rectangles, circles, open lines and shapes with holes had the right size. Shapes drawn in another order or direction did not twist the model.
- 150 random paths with one to five random shapes gave valid models. The ones on closed paths had no gaps.
- The model survived saving, undo, attaching, mirroring, and moving or turning the pivot.
- Simulated clicks on Loft, Add Shape, the Shape list and Remove Shape, drags of the Place, Size and Angle squares, and changes in the Modify tab. The result was checked by eye in hidden pictures.
- Rebuilding a model of 2,000 polygons with five shapes took about 50 milliseconds.
- When a shape is too wide for a bend, the model folds over itself there, and the Modify tab says so.

Nobody has tried Loft in the running app yet.

## Everyday polygon tools (2026-12-24)

- Full `tests/standalone` suite on Windows 11, Python 3.11.9, no visible window: **894 run, 894 passed, 0 failed, 0 skipped**. 17 tests are new, in `test_poly_tools.py`.
- Connect divided random edges on 60 boxes. Every model stayed closed with the same size, and texture layout, materials and smoothing stayed in place on a test grid.
- Collapse and Target Weld were tried up to 400 times on random boxes. Every result was closed, and every refusal left the model unchanged.
- Simulated clicks and drags for Connect, its Slide square, Segments and Pinch, Target Weld, and the Polygon Tools box. The result was checked by eye in hidden pictures.
- On a surface of 40,000 polygons each tool took less than a second.
- Corrected: Select Edge Loop selected the edges side by side, which is a ring. Loop now goes end to end, and Ring is its own button.
- One older test changed: it lists the buttons of each level, and Connect and Target Weld are new there.
- Not possible, with a message: changing the polygons of objects attached to a skeleton, and cloth.

Nikki used test build 0.1.76 on Windows on 2026-12-24 and found nothing wrong. Which tools were tried was not listed.

## Sweep for lines (2026-12-24)

- Full `tests/standalone` suite on Windows 11, Python 3.11.9, no visible window: **877 run, 877 passed, 0 failed, 0 skipped**. 15 tests are new, in `test_sweeps.py`.
- All ten ready-made sections became closed models of the right size along straight, bent and closed lines. Corners are cut off cleanly.
- Separately, 1,479 random paths through space all gave models without gaps.
- Picked shapes, also with holes, are copied at the size they have in the scene. The model survived saving, undo, attaching, and moving or turning the pivot.
- Simulated clicks on Sweep, Section and Pick Shape, drags of the Size and Angle squares, and changes in the Modify tab. The result was checked by eye in hidden pictures.
- When a section is too wide for a bend, the model folds over itself there, and the Modify tab says so.
- Known limit: with Banking off, a thin section can be pinched on a path that zigzags steeply through space (2 of the 1,479 random paths).
- Fixed along the way: scenes with more than 16 Extrude, Lathe or Sweep lines became slower with every edit.

Nobody has tried this in the running app yet.

## Holes and Lathe for lines (2026-12-24)

- Full `tests/standalone` suite on Windows 11, Python 3.11.9, no visible window: **862 run, 862 passed, 0 failed, 0 skipped**. 9 tests are new, in `test_line_models.py`.
- Holes: attached outlines became closed models of the exact size, also with several holes and with a solid piece inside a hole. Separately, 7,641 random outlines with holes all closed without gaps.
- Lathe: whole and partial turns became closed models, facing outward, whichever way the line was drawn. The size approaches that of a perfectly round model as segments are added.
- Both survived saving and moving or turning the pivot, and followed changes to the points.
- Simulated clicks on Attach and Lathe, drags of the Axis and Degrees squares, and changes in the Modify tab. The result was checked by eye in hidden pictures.
- When attached lines cross each other, the ends stay open, and the Modify tab says so.

Nobody has tried this in the running app yet.

## Extrude for lines (2026-12-24)

- Full `tests/standalone` suite on Windows 11, Python 3.11.9, no visible window: **853 run, 853 passed, 0 failed, 0 skipped**. 13 tests are new, in `test_line_models.py`.
- Closed lines became closed models of the exact size, facing outward, whichever way the line was drawn or pulled. Open lines became walls.
- The model followed changes to points, size and steps, and survived saving, copying, undo and moving or turning the pivot. DAE, OBJ and STL files and Live Mesh data were written from it.
- Simulated drags of the orange arrow in the Perspective, Top and Front views. The result was checked by eye in hidden pictures.
- When a line crosses itself, the ends stay open, and the Modify tab says so.
- Not possible in that version: holes, such as a window frame from two outlines.

Nobody has tried this in the running app yet.

## Lines and curves (2026-12-24)

- Full `tests/standalone` suite on Windows 11, Python 3.11.9, no visible window: **840 run, 840 passed, 0 failed, 0 skipped**. 18 tests are new, in `test_splines.py`.
- Simulated clicks and drags drew a Line, Rectangle, Circle and Arc in all four views. Points and handles were dragged, added, deleted, snapped, saved and undone.
- Adding a point does not change the form of a curve.
- One older test changed: the check that every starter shape has a surface leaves lines out.
- The lines, handles and buttons were checked by eye in hidden pictures.
- Lines always show on top of models, and cannot be exported.

Nobody has tried these tools in the running app yet.

## Extrude, Inset, Bevel and Chamfer by dragging (2026-12-23)

- Full `tests/standalone` suite on Windows 11, Python 3.11.9, no visible window: **818 run, 818 passed, 0 failed, 0 skipped**. 25 tests are new, in `test_drag_tools.py`.
- Simulated mouse drags on the orange handles, in all four views and on a tilted, mirrored object. The preview matched the drag, was the same as the result, and counted as one undo step. Escape put everything back.
- Beveling an edge used to leave a folded flap at both ends, so the square corner stayed in sight. That is fixed. Edges may now touch each other, and inward corners, flat neighbours and open meshes work.
- 1,050 random edge selections on seven shapes were beveled in a separate check. Every result was closed and had a sensible size.
- Four older tests changed, because they expected the flap or the old refusals.
- Not possible by dragging, with a message: objects attached to a skeleton, and cloth.
- The buttons and handles were checked by eye in hidden pictures, drawn as outlines without the 3D surfaces.

Nobody has tried these tools in the running app yet.

## Attach, Detach and groups (2026-12-23)

- Full `tests/standalone` suite on Windows 11, Python 3.11.9, no visible window: **793 run, 793 passed, 0 failed, 0 skipped**. 20 tests are new, in `test_joining_and_groups.py`.
- Attach keeps every object in its place, with its materials, UV maps and smoothing. Detach makes a new object, a copy, or a loose piece of the same object. Separate Pieces splits an object into its loose parts.
- Grouping, opening, closing and ungrouping never move an object. A closed group is moved, copied, deleted, hidden and given a material as one. Undo works.
- Not possible, with a message: joining or splitting objects attached to a skeleton, and cloth.
- OBJ and STL exports now also hold objects that are linked to another object, in their right place.
- The new boxes and the group brackets were checked by eye in hidden pictures.

Nobody has tried these tools in the running app yet.

## World, Local, View and Parent axes (2026-12-23)

- Full `tests/standalone` suite on Windows 11, Python 3.11.9, no visible window: **773 run, 773 passed, 0 failed, 0 skipped**. 10 tests are new, in `test_axes.py`.
- Simulated mouse drags turned every ring with all four settings, on normal and mirrored objects under a mirrored parent. The object always followed the pointer.
- Arrows, parts of a mesh, pivots and copies follow the chosen axes too. Move, Rotate and Scale each remember their own choice, also after a restart.
- Whole objects always scale along their own axes, because any other way would skew them. The list is locked then and says why.
- The top bar was checked by eye in a hidden picture.

Nobody has tried the Axes list in the running app yet.

## Pivot tools (2026-12-23)

- Full `tests/standalone` suite on Windows 11, Python 3.11.9, no visible window: **763 run, 763 passed, 0 failed, 0 skipped**. 16 tests are new, in `test_pivots.py`. Afterwards only the place of the "Pivot" label changed; the pivot, handle and appearance tests were run again.
- Simulated mouse drags moved and turned a pivot, snapped it to a corner of its own object, and turned an object around it. The object and everything linked to it stayed still, also with uneven and mirrored scale.
- Size and segments of a starter shape still work after its pivot moved. Undo and the saved project data keep the pivot.
- Not possible, with a message: objects attached to a skeleton, cloth, and objects with a Mirror modifier.
- Dragging a ring now turns a tilted object around the ring that was dragged. Before, the rotation numbers were simply added up, which could turn it another way. Copies made with a ring do the same.
- The Pivot box and the handles were checked by eye in hidden pictures.

Nobody has tried the pivot tools in the running app yet.

## Tool buttons moved out of the views (2026-12-23)

- Full `tests/standalone` suite on Windows 11, Python 3.11.9, no visible window: **747 run, 747 passed, 0 failed, 0 skipped**.
- Nikki opened 0.1.65 and did not want buttons inside the views. Copy, Size, Soft Selection, Smooth and the snap switches are now in one row above them. Tests press the real buttons and check that nothing is left in the bottom of a view.
- New shapes no longer take an automatic name left over from an earlier session: a box had been named Sphere_002.
- The new row and its two menus were checked by eye in hidden pictures.

Nobody has tried the new row in the running app yet.

## Snapping (2026-12-23)

- Full `tests/standalone` suite on Windows 11, Python 3.11.9, no visible window: **746 run, 746 passed, 0 failed, 0 skipped**. 19 tests are new, in `test_snapping.py`.
- Simulated mouse drags joined two boxes corner to corner, lined one up along a single arrow, moved single points, copied against the original, drew a shape from a corner and resized one level with a corner.
- Spots covered by a surface are skipped, except in Wireframe.
- With 43,200 polygons in sight, finding the spot under the pointer took about 22 ms.
- Hidden pictures of the marker and the Snap buttons were checked by eye, drawn as outlines without the 3D surfaces.
- Two older tests changed because the bar has one more button.

Nobody has tried snapping in the running app yet.

## Extrude, materials, linking and mirrored exports (2026-12-23)

- Full `tests/standalone` suite on Windows 11, Python 3.11.9, no visible window: **727 run, 727 passed, 0 failed, 0 skipped**. 13 tests are new, in `test_modeling_results.py`.
- Extrude moves the polygon out instead of leaving a copy inside. A flat shape with nothing behind it therefore stays open underneath, as in 3ds Max; before, the old polygon closed it.
- Bevel All Edges, the Bevel modifier and Boolean keep per-polygon materials. The cut surfaces of a Boolean take the cutter's material when it has one.
- Linking and unlinking leave the object in place. A link that would skew the object is refused with an explanation.
- OBJ and STL files of mirrored objects were read back and measured: the outside is outside.
- Three older checks changed because they expected the hidden polygon or the old Boolean material message.
- Not fixed: Bevel All Edges still refuses shapes where two polygons lie flat next to each other, such as a box after one extrude.

Nobody has tried these fixes in the running app yet.

## Smoothing groups (2026-12-23)

- Full `tests/standalone` suite on Windows 11, Python 3.11.9, no visible window: **714 run, 714 passed, 0 failed, 0 skipped**. 24 tests are new, in `test_smoothing.py`.
- DAE and OBJ files written and read back returned the same smoothing groups, with and without a UV map. glTF, Maya ASCII and 3DS were read from small files made by the tests.
- Read from real files: `Ruth2v4Dev_PartialLindenSkeleton (1).blend`, `Ruth2v4Body.dae`, the Mozy chair and table, and the 3D text. The results look plausible; they were not compared with Blender or 3ds Max.
- Four older tests changed: two expected the old "smoothing groups are not represented" warnings, and two replace polygons by hand and now replace the smoothing too.
- Hidden pictures of the shapes, the Smooth buttons, the Modify tab and the avatar were checked by eye, drawn with software graphics.
- Drawing the 18 Ruth2 parts after one moved point takes about 70 ms, against about 50 ms flat. In the hidden window a Soft Selection drag step took 0.27 to 0.35 s, against 0.22 to 0.30 s for 0.1.62 measured in the same session.

Nobody has tried the smoothing tools in the running app or uploaded a smoothed export to a grid yet.

## Drawing shapes, resizing them later, and copying by dragging (2026-12-23)

- Full `tests/standalone` suite on Windows 11, Python 3.11.9, no visible window: **690 run, 690 passed, 0 failed, 0 skipped**. 23 tests are new, in `test_shapes.py` and `test_shape_drawing.py`.
- Simulated mouse events drew all seven shapes in all seven view types.
- Hidden pictures of drawing a box, the Size handles, a copy drag and the Modify tab were checked by eye, drawn with software graphics.
- Shapes saved by older versions have no stored settings, so they cannot be resized this way.

Nobody has tried these tools in the running app yet.

## On-screen gizmos (2026-12-23)

- Full `tests/standalone` suite on Windows 11, Python 3.11.9, no visible window: **667 run, 667 passed, 0 failed, 0 skipped**. Ten tests are new, in `test_edit_gizmos.py`.
- The gizmo test in `test_foundation.py` now starts its Rotate drag beside the spot where two rings cross. At the crossing itself the ring facing the viewer wins.
- Hidden pictures of the Move, Rotate, Scale and Soft Selection gizmos were checked by eye, drawn with software graphics.
- On the 6,227-vertex Ruth2 body each Soft Selection drag step still takes 0.17 to 0.21 s. Finding the handle under the pointer takes 2 to 4 ms.

Nobody has tried these gizmos in the running app yet.

## Part dragging, Soft Selection, 3ds Max keys and view cube (2026-12-23)

- Full `tests/standalone` suite on Windows 11, Python 3.11.9, no visible window: **657 run, 657 passed, 0 failed, 0 skipped**.
- Soft Selection was tried hidden on the 6,227-vertex body in `Ruth2v4Dev_PartialLindenSkeleton (1).blend`: each drag step with drawing took 0.16 to 0.18 s with software graphics; letting go took 0.9 s and undo 1.1 s.
- The Left and Right views were mirrored. A new test checks that no view is.
- Five hidden click-through runs on the two Ruth2 `.blend` files did not crash.

In test build 0.1.60. Nobody has tried these tools in the running app yet.

## Scene Explorer crash, editing speed and view rotation controls (2026-12-23)

Build 0.1.58 crashed in `Qt6Widgets.dll` on Nikki's laptop after importing `Ruth2v4Dev.blend`. A hidden run of the same source and file crashed on the third click on a visibility checkbox: the Scene Explorer list was deleted and rebuilt while Qt was still handling the click. The list is now updated in place. The exact click made on the laptop was not recorded, so the match is based on the same file, module and error type.

Hidden timing on the same laptop, software graphics, before and after:

| Action | Before | After |
| --- | --- | --- |
| Click an object, 20,000-face sphere | 0.92 s | 0.11 s |
| Move an object, 20,000-face sphere | 1.05 s | 0.21 s |
| Edit step alone, 100,911-face avatar | 3.2 s | 0.4 s |
| Undo step alone, 100,911-face avatar | 5.0 s | under 0.5 s |
| Undo memory after three edits, avatar | 72 MB | 12 MB |
| Click an object, rigged avatar (18 meshes, 128 bones) | 5 to 6 s | 0.4 s |
| Move an object, rigged avatar | 7.5 s | 1.0 s |

The rigged rows use `Ruth2v4Dev_PartialLindenSkeleton (1).blend`. Their "before" was measured after the other changes in this section, so it shows only the imported-skin part. The imported-skin reports and bone table matched the previous code in all 21 comparisons on that file, including after a move and an undo. Hidden runs clicked through the list, checkboxes, view, tabs and modes on both avatar files without a crash.

- New and old drawing data were byte-for-byte equal, apart from edge order, for primitives, bent and concave polygons, modifiers, selections, textures, weights and fit colors.
- Full `tests/standalone` suite on Windows 11, Python 3.11.9, no visible window: **637 run, 637 passed, 0 failed, 0 skipped**.

These changes are in test build 0.1.59.14f5a728.

## Light mode, garment list, cloth fitting and transfer export (2026-12-23)

Validation ran on Windows 11 with Python 3.11.9 and no visible window. The full `tests/standalone` suite was split over 8 processes.

- **616 run, 616 passed, 0 failed, 0 skipped** at `d4bb8e8f`. The suite had 601 tests, all passing, before the garment work.
- Light mode: dark mode matched the earlier look pixel for pixel in off-screen pictures, apart from the new button, and still did after switching to light and back.
- Fit Garment to Body: all 8 garments were fitted to both built-in bodies using synthetic meshes. No garment points ended up inside the body, and at most 0.01% of the checked picture area showed skin through the fabric.
- Garments weighted with Controlled Weight Transfer (nearest surface or nearest vertex) now export as DAE. Exact DAE transfers keep all their earlier checks.

No real garment, Viewer upload, in-world check or review in the running Windows app was performed for this work.

## Clothing Fit preview measurements, falloff and colors (2026-12-22)

Offset, Smooth and Clearance previews now report movement in world metres, compare the current and proposed garment against the reference body, optionally blend into nearby vertices, and color the proposed wireframe by clearance. The comparison can be turned off for dense meshes; offset and smoothing previews still work without a usable body. A falloff radius of 0 is the default and keeps selection-only geometry. Clearance checks now allow a 1e-9 m rounding tolerance, so a vertex placed exactly at the requested clearance is no longer counted as below it.

Tests compare each proposed report with a fresh analysis after approval, and cover curve values, radius 0, split seams, separate pieces, stale bodies and body parents, unusable bodies, cancel and undo. Validation ran on Linux (CPython 3.13.18, `PySide6-Essentials==6.12.1`, offscreen Qt):

- `python -m pytest -q -n 4 tests/standalone` - **542 passed, 0 failed, 1 skipped**, after merging the worker split below. The UI tests now start all three previews from their buttons.
- Timing on synthetic spheres of 4,514 vertices each: Analyze took 7.4 s, a clearance preview of every vertex with comparison 15.2 s, and an offset preview of 200 vertices with comparison 7.3 s.

OpenGL drawing was not available in that environment. No Windows desktop review, Viewer check or in-world check was performed.

## First `qt_app.py` split: clothing fit workers (2026-12-22)

`_ClothingFitWorker`, `_GeometryFitWorker` and their signal classes moved unchanged from `qt_app.py` to `clothing_fit_workers.py`; `qt_app.py` imports the two workers. No behavior change is intended.

- Full `tests/standalone` suite on Linux, Python 3.13.18, PySide6 6.12.1, `QT_QPA_PLATFORM=offscreen`, with test classes (and individual tests from the slowest classes) run in separate processes: **526 run, 525 passed, 0 failed, 1 skipped** both before and after the move. The skip is `test_generated_3d_text_starts_without_uvs`, which needs Arial.
- The moved code was compared with the original and is identical. `compileall` and `git diff --check` passed.
- The offscreen UI tests start the clearance analysis and the surface-offset preview through the window. No UI test starts the smoothing or outside-clearance previews.
- No Windows desktop, packaged build, Viewer or in-world check was performed.

## Temporary assembled Viewer reference preview with LOD 0 eyes (2026-12-21)

Avatar Studio keeps the existing single-mesh raw reference preview as the default and has an optional temporary assembly mode. At LOD 0 it can show six hash-verified weighted references (head, hair, eyelashes, upper body, lower body, and skirt) plus separate left and right instances of the hash-verified, unweighted `avatar_eye.llm`. At LOD 1, 2, or 3 it shows only the five exact weighted face-only meshes (head, hair, upper body, lower body, and skirt); eyes and unavailable eyelashes are excluded at those LODs. Weighted mesh and left/right eye visibility controls are independent.

The two eye instances are attached using the pinned neutral skeleton path: the verified `avatar_eye.llm` header is identity, and the named Viewer mesh types attach to `mEyeLeft` and `mEyeRight`. The pinned skeleton transforms produce avatar-local eye-joint translations `(0.073, 0.036, 1.762)` and `(0.073, -0.036, 1.762)`. Exact eye payload IDs are `679`/`687` on the left and `680`/`688` on the right; if multiple generated IDs alias one eye payload, that side is left unchanged and reports the IDs as excluded. Manual values take precedence per side. Eye geometry remains raw-only; neutral skinning applies only to copied weighted-part positions. The preview renderer projects every part separately through one detached viewport camera, keeps independent face/index data, and bounds total geometry to 100,000 vertices and 10,000 faces. Preview parts never become scene objects, operations, recovery entries, saved assets, or export inputs. Close, Escape, project switching, and build/render errors clear temporary parts, camera copies, and cached frames. Opening/rendering does not change project data; existing source-parameter edits remain undoable project edits.

Focused tests verify supported counts and exact LOD sets, explicit LOD references, left/right transform values and placement, both side-specific eye morph ID pairs, ambiguous generated-target exclusion, manual precedence, LOD eye availability, visibility changes, opt-in weighted skinning, shared-camera projection, cancellation, project switching, build errors, and unchanged scene/save data. Validation used isolated `C:\src\.aurora-nexus-ui-test-env` (CPython 3.11.9, `PySide6-Essentials==6.12.1`, offscreen Qt):

- `$env:QT_QPA_PLATFORM='offscreen'; C:\src\.aurora-nexus-ui-test-env\Scripts\python.exe -m unittest tests.standalone.test_avatar_shape tests.standalone.test_viewer_morphs tests.standalone.test_viewer_skinning tests.standalone.test_avatar_shape_ui -q` - **60 passed, 0 failed, 0 skipped**.
- `git diff --check` - passed.

Asset evidence: the pinned Viewer LOD 0 `avatar_eye.llm` is 16,011 bytes, SHA-256 `58b30161e822a245bad3fd9089b231da150b073f041b79b3e9d079e8ccbe2618`; the bundled pinned skeleton is 43,221 bytes, SHA-256 `adf352f0f4a65f19cbfd4665fc71c0450bc0a23a489ac6eb52987e343f221e19`. In pinned Viewer source, `LLAvatarAppearance::loadSkeletonNode` parents each eye mesh part under its matching eye joint, `LLAvatarJointMesh::setMesh` copies the LLM header transform onto the mesh joint, `LLJoint::getWorldMatrix` returns its composed parent/local transform, and the unweighted `LLViewerJointMesh::drawShape` path multiplies by that world matrix. These source formulas and pinned data are the basis of the temporary placement; no Viewer executable output, visual Viewer comparison, grid acceptance, in-world acceptance, or Viewer parity is claimed.

Pinned source establishes the weighted draw path uses skeleton joint-world matrices multiplied by the global modelview and does not consume mesh-joint header transforms. The assembled preview therefore keeps the verified weighted meshes in avatar-local space and uses its own viewport camera. This is source-level interpretation only: no Viewer executable output, desktop Viewer visual comparison, grid acceptance, or in-world acceptance was performed. No Viewer parity is claimed.

## Neutral Viewer skinning across explicit weighted reference LODs (2026-12-21)

At pinned Viewer revision `6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7`, the opt-in neutral skin mode accepts six verified weighted LOD 0 bases and 15 available face-only LOD 1-3 selectors. The pinned `avatar_lad.xml` references and the hash-verified mesh catalog provide each LOD's exact base mesh. The face-only LOD file contributes only its own face set; its referenced LOD 0 mesh supplies the positions, scalar weights, joint names, and morph payload. This follows the pinned Viewer `indra/llappearance/llpolymesh.cpp` `setupLOD` path, which shares the referenced LOD 0 coordinate and weight arrays. The mapping comes from the pinned XML and Viewer source, not inferred correspondence. The preview also supports multiple uniquely selected targets on one mesh, each resolved by its exact pinned parameter ID, name, payload, and allowed weight range. Position and UV deltas are additive on copied arrays; softened normal deltas accumulate against copied base normals and touched normals are normalized after accumulation. Raw rendering remains the default and neutral skinning remains opt-in. Mask-dependent targets and distinct parameter IDs that alias the same morph payload name are rejected from simultaneous application.

| LOD | Selector and explicit weighted base | Faces | Base vertices / weights | Palette entries |
| ---: | --- | ---: | ---: | ---: |
| 1 | `avatar_head_1.llm` -> `avatar_head.llm` | 1,290 | 1,132 | 3 |
| 1 | `avatar_hair_1.llm` -> `avatar_hair.llm` | 816 | 627 | 3 |
| 1 | `avatar_lower_body_1.llm` -> `avatar_lower_body.llm` | 1,158 | 977 | 9 |
| 1 | `avatar_skirt_1.llm` -> `avatar_skirt.llm` | 294 | 182 | 9 |
| 1 | `avatar_upper_body_1.llm` -> `avatar_upper_body.llm` | 2,582 | 2,211 | 15 |
| 2 | `avatar_head_2.llm` -> `avatar_head.llm` | 590 | 1,132 | 3 |
| 2 | `avatar_hair_2.llm` -> `avatar_hair.llm` | 521 | 627 | 3 |
| 2 | `avatar_lower_body_2.llm` -> `avatar_lower_body.llm` | 662 | 977 | 9 |
| 2 | `avatar_skirt_2.llm` -> `avatar_skirt.llm` | 236 | 182 | 9 |
| 2 | `avatar_upper_body_2.llm` -> `avatar_upper_body.llm` | 1,476 | 2,211 | 15 |
| 3 | `avatar_head_3.llm` -> `avatar_head.llm` | 277 | 1,132 | 3 |
| 3 | `avatar_hair_3.llm` -> `avatar_hair.llm` | 285 | 627 | 3 |
| 3 | `avatar_lower_body_3.llm` -> `avatar_lower_body.llm` | 330 | 977 | 9 |
| 3 | `avatar_skirt_3.llm` -> `avatar_skirt.llm` | 176 | 182 | 9 |
| 3 | `avatar_upper_body_3.llm` -> `avatar_upper_body.llm` | 737 | 2,211 | 15 |

Palette construction follows Viewer `LLAvatarJointMesh::setupJoint`, `LLSkinJoint::setupSkinJoint`, `totalSkinOffset`, and `LLViewerJointMesh::uploadJointMatrices`, with `avatarSkinV.glsl` floor/next/fract scalar interpolation. It includes base-ancestor render entries and the identity `mRoot` sentinel where source hierarchy requires it; palette size remains within the 15-entry shader bound. The six base palettes resolve their full joint lists and every scalar weight: head/hair `mHead`, `mNeck` (weights 1-2); eyelashes `mHead` (1); upper body `mChest`, `mCollarLeft/Right`, `mElbowLeft/Right`, `mNeck`, `mPelvis`, `mShoulderLeft/Right`, `mTorso`, `mWristLeft/Right` (1-14); lower body `mAnkleLeft/Right`, `mHipLeft/Right`, `mKneeLeft/Right`, `mPelvis` (1-8); skirt `mHipLeft/Right`, `mKneeLeft/Right`, `mPelvis`, `mTorso` (1-8). Palette sizes are 3, 3, 2, 15, 9, and 9 respectively. The eye is unweighted and raw-only, but it now has exact LOD 0 left/right joint placement in temporary assembly. No eye or eyelashes LOD 1-3 target is available. LOD byte sizes and SHA-256 values are recorded in `nexus_studio/data/viewer/reference_mesh_catalog.json` and verified at load.

Raw preview remains the default. Skinning applies the existing source-formula palette only to copied referenced-base positions; the LOD contributes its own face list. Eye instances use source-backed neutral attachment transforms in LOD 0 assembly only. Imported-mesh skinning and changes to project, undo, recovery, or export data remain outside this feature. No Viewer runtime output was captured, so claims remain limited to source-formula checks.

Focused checks in `C:\src\.aurora-nexus-ui-test-env` (CPython 3.11.9, `PySide6-Essentials==6.12.1`):

- `& 'C:\src\.aurora-nexus-ui-test-env\Scripts\python.exe' -m unittest discover -s tests/standalone -p test_viewer_skinning.py -v` - **8 passed, 0 failed, 0 skipped**. Exercises all six base palettes and all 15 LOD selectors, explicit base mapping, copied output, and invalid data.
- `& 'C:\src\.aurora-nexus-ui-test-env\Scripts\python.exe' -m unittest discover -s tests/standalone -p test_viewer_morphs.py -v` - **18 passed, 0 failed, 0 skipped**.
- `& 'C:\src\.aurora-nexus-ui-test-env\Scripts\python.exe' -m unittest discover -s tests/standalone -p test_avatar_shape_ui.py -v` - **11 passed, 0 failed, 0 skipped**. Exercises independent target weights, removal, and preview cleanup, plus all 21 eligible selectors and raw/skin switching; project switching with skin enabled on `avatar_upper_body_3.llm`, cancellation, and unchanged scene/save data are also covered.
- `git diff --check` - passed.

## Multiple driver-source reference preview milestone (2026-12-21)

The temporary Avatar Studio reference preview now composes values from multiple selected shape-driver source parameters through the existing pinned evaluator. Source controls retain independent stored values, use pinned sex-specific ranges, and update the rig through the normal undoable shape operation. Preview output includes only exact, unique payloads for the selected mesh. Manual morph weights take precedence for matching IDs or payload names; other nonconflicting driver outputs remain active. If currently active sex-valid sources share an output, the evaluator removes that generated value and the preview reports the unsupported/ambiguous target IDs instead of blending them. The pinned production graph has no current shared output target; tests use synthetic direct and chained conflicts. Sex-disjoint sources do not conflict for the active sex.

The workflow keeps raw preview as the default, driver evaluation off by default, and neutral skinning opt-in. Users can change selected mesh/LOD, stored source parameter values, the direct morph and additional manual weights, and per-target weights while the detached preview is open. Reset closes the preview, clears additional manual preview weights, restores the selected direct morph control to its pinned default, and turns off temporary skin/driver modes. It preserves stored rig shape values. Scene interaction remains blocked while preview is open. Existing lifecycle coverage checks cancellation, switching projects, render/build errors, unchanged scene/save data, and Undo/Redo refresh; the added UI assertions check multiple retained source values, composed payloads, manual override, displayed unsupported target IDs, and reset state.

Placement was rechecked against pinned Viewer source at `6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7`. `LLViewerJointMesh::uploadJointMatrices` reads named skeleton joint world matrices and multiplies them by the global modelview for weighted meshes, so weighted mesh headers are not applied in that path. The unweighted draw branch multiplies by the mesh joint world matrix. Pinned `loadSkeletonNode` attaches `eyeBallLeftMesh` and `eyeBallRightMesh` to `mEyeLeft` and `mEyeRight`; the LOD 0 eye asset has an identity header transform. The new temporary LOD 0 assembly uses these exact neutral transforms. This source-path conclusion is not a runtime Viewer comparison.

Validation used isolated environment `C:\src\.aurora-nexus-ui-test-env` (CPython 3.11.9, `PySide6-Essentials==6.12.1`, `QT_QPA_PLATFORM=offscreen`):

- `$env:QT_QPA_PLATFORM='offscreen'; & 'C:\src\.aurora-nexus-ui-test-env\Scripts\python.exe' -m unittest tests.standalone.test_avatar_shape tests.standalone.test_viewer_morphs tests.standalone.test_viewer_skinning tests.standalone.test_avatar_shape_ui -q` - **56 passed, 0 failed, 0 skipped**.
- `$env:QT_QPA_PLATFORM='offscreen'; & 'C:\src\.aurora-nexus-ui-test-env\Scripts\python.exe' -m unittest discover -s tests/standalone -q` - **522 passed, 0 failed, 0 skipped** in 287.456 s. One test fell back from OpenGL initialization to the CPU renderer after its shader compile fixture failed; the suite completed successfully.
- `git diff --check` — passed.

No Viewer executable output, visual Viewer comparison, grid acceptance, or imported-mesh morph test was performed. Viewer parity is not claimed.

## Pinned shape drivers in the temporary reference morph preview (2026-12-21)

Avatar Studio now has an opt-in `Apply supported pinned shape drivers to reference preview` control, off by default. When enabled, it evaluates the selected rig's stored shape values and sex with the existing `evaluate_parameter_drivers` implementation and pinned graph. Imported Linden shape XML defaults are seeded only when that rig retains its original shape XML, matching the existing shape-preview/export behavior. Driver outputs are resolved through the exact selected mesh's pinned parameter catalog and payloads. Missing payloads, duplicate parameter IDs that alias one payload, out-of-range or nonfinite values, and targets absent on that mesh are omitted. Manual targets retain their weight and take precedence over generated targets with the same ID or payload. All accepted targets are composed together on copied reference arrays; raw morph preview stays the default and neutral skinning remains independently opt-in. Shape edits refresh an open reference preview; closing it clears its temporary geometry and viewports. Source-value edits use the existing undoable shape operation and can mark the project dirty; rendering the reference mesh itself does not add scene geometry or change exports.

The driver-source selector is rebuilt from sex-valid pinned graph paths that reach unique payloads on the selected mesh. Focused checks cover the female head source `1` / Brow Size `[-0.3, 2.0]`, female-only upper-body source `105` / Breast Size `[0, 1]`, and exclusion of `105` for male shape settings and of all sources for the unweighted eye reference mesh. Multiple stored sources (`1` and `31`) compose through the existing evaluator to Big_Brow and Arced_Eyebrows on the head. The pinned graph has no shared output targets. For graphs with multiple active sources feeding one target, the evaluator now excludes that target and reports it under `unsupported_targets`; conflicting inputs are not summed or chosen by order. Inputs gated to different sexes do not conflict for the current sex. The UI states that shared-target conflicts are excluded.

Focused coverage verifies a pinned direct driver (`1` -> `20001` / `Big_Brow`), female-only `Big_Chest` (`105` -> `626`), male exclusion, endpoint clamping through the existing evaluator, and a chained two-edge fixture passed through that same evaluator. The pinned catalog itself currently has no edge whose target is another driver's source, so the chain test checks evaluator support using explicit test edges and is not evidence of a chain in the pinned graph. Tests also cover mesh payload exclusion, alias exclusion, manual precedence, multi-target composition, UI cleanup, and unchanged scene/layout/dirty state. The UI test saves the project before opening the temporary preview and verifies preview activity does not alter in-memory project state; no Viewer runtime output is compared.

Exact focused command (isolated CPython 3.11.9 / `PySide6-Essentials==6.12.1`):

- `..\.aurora-nexus-ui-test-env\Scripts\python.exe -m unittest tests.standalone.test_avatar_shape tests.standalone.test_viewer_morphs tests.standalone.test_viewer_skinning tests.standalone.test_avatar_shape_ui -q` - **56 passed, 0 failed, 0 skipped**.
- `git diff --check` - passed.

The Qt lifecycle test switches between source parameters `1` and `31` and confirms both values remain stored and visible in the UI. With both enabled, Big_Brow and Arced_Eyebrows compose; a manual Big_Brow value suppresses only its matching driver output. The standard UI undo/redo actions restore the source values and refresh the temporary preview, and close clears the preview. A synthetic shared-output test verifies that targets with multiple active inputs are omitted and reported unsupported; sex-disjoint inputs do not conflict.

## Pinned Viewer header and model-view placement assessment (2026-12-21; corrected below)

The initial assessment here treated the weighted composition as unresolved. The later multiple-driver-source milestone section above revisits the same pinned code and supersedes that conclusion: `uploadJointMatrices` takes skeleton joint world matrices and multiplies them by the global modelview, and weighted `drawShape` invokes that palette path. The weighted branch does not use the mesh-joint world transform. Therefore the temporary weighted reference preview's avatar-local skinned positions and its own camera are the appropriate separate stages; adding stored LLM header position/rotation/scale to those weighted positions would add a transform the pinned weighted path does not apply. Header transforms continue to matter on the unweighted branch, which the single-mesh eye preview does not model because the eye instances attach under separate left/right eye joints.

No Viewer model-view matrix is copied into the project-independent preview. Raw preview remains the default. There is no Viewer runtime output or parity claim; the LOD 0 eye remains raw-only for skinning, and unavailable LOD 1-3 eye/eyelashes selectors remain excluded.

Pinned source revision: `6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7`. Relevant source hashes: `llpolymesh.cpp` `ebe99549e9c4207a806e55e2361aa54b3e2f6ce5ab0440d39269dee5313b12a8`; `llavatarjointmesh.cpp` `a7c41ad9a1a5aa5a21294e32dd702f350705d7127501f66450910cd94af0d561`; `llviewerjointmesh.cpp` `8efb8c4a673ef7ff2ed3f32bfcc9ccaf9c28bf744015156d8fb671c37404a2f1`; `lldrawpoolavatar.cpp` `e62752f16041881739b39b47010b8643338d750572ee7bcd59ba6f86ec9e544f`.

Focused isolated tests rerun: `test_viewer_morphs.py` verifies non-finite and truncated transform rejection; `test_viewer_skinning.py` checks all six weighted bases and all 15 LOD selectors keep raw positions equal to the morph-only base output before optional skinning; `test_avatar_shape_ui.py` covers all 21 selectors, cancellation, switching, cleanup, and unchanged project/save data. Exact commands and final counts are recorded in the neutral skinning section above.

## Pinned Viewer skeleton pivot reference (2026-12-21)

Added the exact `indra/newview/character/avatar_skeleton.xml` asset from
Second Life Viewer revision `6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7` at
`nexus_studio/data/viewer/avatar_skeleton.xml`. Its size is **43,221 bytes**
and SHA-256 is
`adf352f0f4a65f19cbfd4665fc71c0450bc0a23a489ac6eb52987e343f221e19`.
The existing skeleton reference catalog records the pinned source URL, LGPL
derived-reference attribution, asset path, size, and digest.

`viewer_skeleton_skin_reference()` reads the asset only after exact byte-size
and SHA-256 checks. Its bounded XML parser rejects oversized input, DTD/entity
declarations, malformed roots, missing or invalid fields, non-finite pivots,
duplicate/incomplete names, and any name, hierarchy, or support-class mismatch
against the existing attributed 133-joint catalog. It returns detached records
with joint name, parent, support class, and pivot. Pinned Viewer
`LLSkinJoint::setupSkinJoint` uses these skeleton pivots through
`totalSkinOffset` to derive joint and parent skin offsets. No skin weights or
mesh header transforms are applied by this change; the raw single-mesh preview
and project lifecycle are unchanged.

Focused checks in `C:\src\.aurora-nexus-ui-test-env` (CPython 3.11.9,
`PySide6-Essentials==6.12.1`):

- `& 'C:\src\.aurora-nexus-ui-test-env\Scripts\python.exe' -m unittest discover -s tests/standalone -p test_skeleton_compatibility.py -v` — **7 passed, 0 failed, 0 skipped**.
- `& 'C:\src\.aurora-nexus-ui-test-env\Scripts\python.exe' -m unittest discover -s tests/standalone -p test_bvh_export.py -v` — **10 passed, 0 failed, 0 skipped**.
- `& 'C:\src\.aurora-nexus-ui-test-env\Scripts\python.exe' -m unittest discover -s tests/standalone -p test_viewer_morphs.py -v` — **16 passed, 0 failed, 0 skipped**.
- `& 'C:\src\.aurora-nexus-ui-test-env\Scripts\python.exe' -m unittest discover -s tests/standalone -p test_avatar_shape_ui.py -v` — **9 passed, 0 failed, 0 skipped**.
- `git diff --check` — passed.

## Neutral-pose reference preview assessment (2026-12-21)

This earlier same-day assessment is superseded by the pinned pivot-reference
section above: the exact skeleton XML is now tracked and its joint pivots are
available through a verified parser. Transform and skin-weight application
remain unimplemented.

No source or preview behavior changed. Inspection at pinned Viewer revision
`6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7` confirmed:

- `llpolymesh.cpp` reads the header rotation-order byte and forces order zero
  before constructing the mesh-joint rotation.
- `llavatarjointmesh.cpp` assigns the mesh header transform, resolves the
  stored joint names, and has `LLSkinJoint::setupSkinJoint` derive the joint
  and parent skin offsets via `totalSkinOffset`.
- `llviewerjointmesh.cpp` builds the palette from the resolved skeleton world
  matrices and those skin offsets. `avatarSkinV.glsl` treats each vertex's
  scalar weight as a palette index with fractional interpolation; it is not
  a conventional set of blend weights.
- The pinned `avatar_skeleton.xml` is 43,221 bytes with SHA-256
  `adf352f0f4a65f19cbfd4665fc71c0450bc0a23a489ac6eb52987e343f221e19`.
  The tracked `viewer_skeleton_compatibility.json` records rest transforms but
  omits its bone `pivot` attributes. Those values are required to reproduce
  Viewer skin offsets. Header transform application also depends on the mesh
  joint hierarchy and palette/model-view composition; no neutral-pose output
  was produced or compared.

Therefore the existing single-mesh preview remains raw reference geometry
(plus the selected morph on copied arrays), not a neutral-skeleton-pose
preview. Header transforms and weights remain unapplied until attributed
pivot data is available in the tracked reference and the source-derived
matrix/palette equations have focused regression coverage. No multi-mesh
assembly or imported-mesh deformation was added. No Viewer output, parity,
or in-world acceptance is claimed.

Focused checks in `C:\src\.aurora-nexus-ui-test-env` (CPython 3.11.9,
`PySide6-Essentials==6.12.1`):

- `& 'C:\src\.aurora-nexus-ui-test-env\Scripts\python.exe' -m unittest discover -s tests/standalone -p test_viewer_morphs.py` — **16 passed, 0 failed, 0 skipped**.
- `& 'C:\src\.aurora-nexus-ui-test-env\Scripts\python.exe' -m unittest discover -s tests/standalone -p test_avatar_shape_ui.py` — **9 passed, 0 failed, 0 skipped**. Existing tests cover temporary preview cleanup and unchanged scene/save data; they do not assert neutral-pose skinning.
- `git diff --check` — passed.

## Nexus Studio product rename and artwork wiring (2026-12-20)

Current first-party product names and path identifiers use Nexus Studio,
including the standalone package, native UI modules, test files, theme preset,
branding folder, and editor source path. Aurora Systems remains the developer
name and `Aurora-Nexus` remains the repository identity. The standalone build
loads `Nexus_Emblem_Clean.png`, `Nexus_Banner.png`, and the exact
owner-provided `NS_Emblem_Clean.ico`. First launch copies missing settings and
regular user-data files from the former application namespace without
overwriting newer files or deleting the originals. Legacy `.nexus` project,
source-document, shape-preset, recovery, and custom COLLADA identifiers remain
readable. Native `.blend` editor data retains the prior serialized space type
and SDNA name while its source/API identity is Nexus.

The previously completed local branding build at
`%TEMP%\NexusStudio-LocalDev-BrandReview-20261220\NexusStudio\NexusStudio.exe`
launched with the visible title `Nexus Studio - Untitled`; its bundled ICO
SHA-256 matched the owner-provided source:
`9E259F059BD59E7A3B71A2D411FC88AABD47C9D0369573CDFD477B26BEB63E8B`. This
increment did not make another build. The artwork renderer still requires
`cairosvg`, which is absent in the available Python environment; the standalone
development build does not call that renderer. Splash appearance is not
claimed as visually verified in this increment.

The rename compatibility regression covers old `.nexus` manifest IDs,
preference migration with new-value precedence, and non-destructive file
migration. Focused rebrand tests: **3 passed, 0 failed, 0 skipped**. Full
standalone suite: **481 passed, 0 failed, 0 skipped**. Python `compileall`
and `git diff --check` passed. Native C++ compilation was not run in this
increment; `.blend` compatibility is preserved through the legacy serialized
space enum and SDNA struct name, with the renamed source type using an alias.

## Local Second Life `.anim` import and playback slice (2026-12-20)

Motion now imports supported version 1.0 Second Life `.anim` data onto the separately selected, unchanged 133-joint canonical Viewer animation skeleton (pinned Viewer revision `6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7`). Joint names resolve exactly against that target; the importer rejects generic/imported DAE rigs, edited canonical targets, unknown joints, malformed/truncated/trailing data, and IK constraint records that the native clip model cannot evaluate. Rotation keys and supported `mPelvis` positions become native curves; duration, priority, loop/ease fields, hand pose and per-joint priorities are preserved as metadata. The existing Motion playback controls evaluate the imported clip locally on the canonical skeleton. This does not retarget a DAE mesh controller or apply Viewer blending/easing/IK runtime behavior.

No standalone `.anim` fixture was present in the repository or `Test Files`/`Test Output`. Tests therefore encoded temporary clips with the existing exporter and checked them through the importer; the existing Viewer-derived decoder separately parses generated test bytes. This is synthetic format-path coverage, not a real user-authored `.anim` fixture. The dedicated round-trip regression checks seven supported joint tracks, pelvis translation, sample rate and preserved priority/loop/ease metadata. A production playback-path regression imports the real `Ruth2v4Body.dae` read-only, then calls the same `OperationEngine.begin_animation_preview` / `preview_animation_frame` methods used by Motion at frames 1, 7, 13, 19 and 25. Expected canonical walk poses update and return to neutral; the DAE's unresolved controller, mesh vertices, and imported-rig poses stay unchanged, and the canonical target has no bound meshes. Focused importer, exporter and offscreen Motion UI tests: **50 passed, 0 failed, 0 skipped**. Full standalone suite: **478 passed, 0 failed, 0 skipped**. The DAE part is real-fixture isolation evidence; the animation bytes remain Nexus-generated. `compileall` and `git diff --check` passed. No desktop visual review, Second Life Viewer runtime test, or NLG playback test was performed; no `.anim` runtime acceptance is claimed.

## COLLADA Ruth2 bind-space root-cause trace - 2026-12-19

The bind rejection is not explained by a matrix-array transpose or a Nexus-only parse difference. A separate raw-XML traversal of both files resolves every palette name to the exact JOINT `id` and `sid`, composes the active node hierarchy, and reads all inverse-bind arrays in declared order. `pycollada==0.9.3` exposes the same 103 inverse-bind matrices per file within `9.1e-7` maximum absolute component difference. Raw-XML, `pycollada`, and Nexus joint globals agree within `1e-7`. Both assets declare `Z_UP`, meter scale `1`, identity bind-shape matrices, and an identity controller instance transform. The 26 `<skeleton>` references resolve to visual-scene JOINT roots covering the palette.

For the documented COLLADA skin equation, the neutral product tested is `JM * IBM * BSM` in Nexus's column-vector form. The raw source and `pycollada` produce the same max/mean/RMS residuals in both files: **38.6978 / 5.89880285 / 10.95567557** across 103 joints; **0/103** are within `1e-4`. Trying the transposed inverse-bind arrays also leaves every joint outside tolerance. The largest error is `R_LOWER_ARM`: its scene global translation is `(0, -0.1, 0)`, source inverse-bind translation is `(0.902143, 2.8257, -38.6978)`, and the product has a `-38.6978` Z translation residual. The residual products vary per joint (maximum component deviation from their component-wise median: `36.88051`), so this is not explained by one shared omitted root transform.

Established cause of the guard: each DAE's source inverse-bind records do not cancel its own active visual-scene joint transforms under the COLLADA 1.4.1 equation. The origin of the discrepancy remains unknown: available evidence does not tell whether the source has inconsistent bind data, a bind pose not represented by the visual scene, or exporter-specific semantics. No conversion was inferred and no tolerance was relaxed. Diagnostic preview stays blocked. The standards reference defines inverse bind matrices as inverses of joint bind-space transforms and specifies the skinning equation: [Khronos COLLADA 1.4.1 specification](https://www.khronos.org/files/collada_spec_1_4.pdf).

Regression coverage now compares raw XML joint/matrix arrays with `pycollada`, resolves exact `id`/`sid` references, independently composes raw XML joint transforms and compares them to `pycollada` and Nexus, verifies units/bind-shape/controller transform, rejects transpose as a fix, and checks that UI errors name the worst joint's transform inputs. Focused controller plus offscreen UI tests: **46 passed, 0 failed, 0 skipped**. Full suite result after this trace is recorded below.

## Numerical COLLADA skin-deformation validation - 2026-12-19

The pose preview uses the Khronos COLLADA 1.4.1 skin equation `out = sum(JM * IBM * BSM * v * weight)` in this engine's column-vector convention (the specification documents the equivalent row-vector equation). The engine first maps mesh-local vertices into skeleton space, evaluates parent-composed joint transforms, applies inverse binds, blends influences, and converts back to mesh space. This preview is gated by exact controller palette mapping and a per-joint neutral-bind residual check: `joint_global * inverse_bind * bind_shape` must be identity within `1e-4`. It uses a copied skeleton and detached candidate binding; it does not approve, edit, or rewrite the source controller. The source and calculation reference is the [Khronos COLLADA 1.4 specification](https://www.khronos.org/files/collada_spec_1_4.pdf).

Avatar > Resolve Imported Skin now includes **Preview Diagnostic Pose**. It applies a temporary 15-degree local Z rotation to the selected palette joint only after controller provenance, geometry row count, source inverse binds, and neutral bind checks pass. **Restore Preview** cancels it; Undo also restores the temporary display without consuming a project undo record. The imported controller stays unresolved, and export remains approval-gated.

The synthetic two-joint controller has independently hand-calculated results (absolute tolerance `1e-8`): identity pose leaves all three vertices unchanged; a child 90-degree Z rotation gives `(1,1.5,0)`, `(1,3,0)`, `(0,1,0)` for a mixed-weight, child-weighted, and root-weighted vertex; a child translation `(0,0,2)` gives `(1,0,1.5)`, `(2,0,2)`, `(0,1,0)`. The fixture has a nonidentity child inverse bind. A separate axis-basis test verifies a skeleton-space translation converts back to the expected mesh-space direction. Preview repeat, cancellation, malformed bind rejection, and unchanged scene/controller state are covered. An explicit synthetic approval was saved/reopened, deformed again, exported, read by independent `pycollada==0.9.3`, and reimported. Palette, inverse-bind matrices, per-vertex weights, and geometry agreed within `1e-7` for this fixture.

Both real files are structurally imported and independently parsed, but their current visual-scene rest transforms do not cancel the DAE inverse binds. Independent `pycollada` node traversal and controller matrices report for each file: **0/103** joints within the `1e-4` tolerance; maximum/mean/RMS component residuals are **38.69779968 / 5.89880289 / 10.95567563**, with `R_LOWER_ARM` worst. Nexus and independent-parser residual metrics agree within `1e-6`. Diagnostic deformation is deliberately blocked for both real controllers pending authoritative bind-space/rest-pose evidence. This does not change their own controller-to-geometry association, user approval requirement, source attachments, or the separate unresolved Blender map ownership result.

Focused COLLADA controller and offscreen Motion UI regressions: **46 passed, 0 failed, 0 skipped**. After adding raw XML versus `pycollada` and hierarchy-convention checks, the full standalone suite ran **451 tests: 451 passed, 0 failed, 0 skipped**. `compileall` and `git diff --check` passed. The OpenGL shader test emitted its expected nonfatal CPU-renderer fallback. These are analytic and parser checks, not Viewer deformation parity, interactive desktop review, or in-world acceptance.

## Ruth2 COLLADA controller-instance import - 2026-12-19

The real DAEs use `<instance_controller>` which resolves through `<skin source>` to source geometry; their complete skin arrays are now parsed into a controller-owned `.nexus` record associated only with that DAE geometry's vertex order. Bounded validation checks local references, array/accessor counts and bounds, 4x4 matrices, row counts, tuple offsets, and every joint/weight index. The reader retains the source joint palette, inverse-bind matrices, bind-shape matrix, source weight-value array, and each per-vertex `[joint_index, weight_index]` pair. It also creates a separate unbound skeleton candidate only when all palette IDs resolve to JOINT nodes under the declared roots and the supported bind-space preconditions hold. No candidate is automatically approved.

`Ruth2v4.dae` imports 10,708 vertices, 21,306 faces, UVMap, and 7 face materials; its controller has 103 joint names, 103 inverse-bind matrices, 23,646 weight values/influence references, and 10,708 vertex rows. `Ruth2v4Body.dae` imports 6,227 vertices, 12,338 faces, UVMap, and 5 face materials; it has 103 joint names, 103 inverse-bind matrices, 12,653 weight values/influence references, and 6,227 vertex rows. Both provide 26 local JOINT root references that cover all 103 palette joints, identity bind-shape matrices, identity controller/skeleton-wrapper transforms, and Z-up meter units. These structural relationships make the DAE's own controller/geometry pairing available for explicit creator review. They do not connect either DAE's weights to a Blender object or detached Blender group map. `Ruth2v4Body.dae` still differs from its geometry-matched Blender candidate on **775 of 6,227** vertices.

The Avatar > Resolve Imported Skin review shows the direct controller-to-source-geometry evidence and exact palette mapping. Until the creator previews and explicitly approves it, both objects remain unbound and rigged export is blocked. Creator approval preserves raw controller arrays and is recorded separately as `user_approved_import`; the approved `Ruth2v4Body.dae` path was saved/reopened, then exported and parsed independently. The `pycollada==0.9.3` export check matched the approved joint palette, source inverse-bind matrices within `1e-6`, and every vertex's joint-name/weight records within `1e-6`. This verifies Nexus's approved conversion and structural round trip; it is not evidence of correct in-world deformation or Viewer compatibility. No DAE weights were assigned to any Blender fixture.

Additional focused tests cover malformed/truncated arrays, count mismatch, out-of-range indices, matrix transform component ordering, stale review fingerprints, source attachment/controller persistence, and unresolved export rejection. Focused `test_collada_ruth2_import`: **9 passed, 0 failed, 0 skipped**; focused import plus Ruth2 binding tests: **20 passed, 0 failed, 0 skipped**; offscreen Avatar review regression: **1 passed**. The full standalone suite ran **443 tests: 443 passed, 0 failed, 0 skipped**. `compileall` and `git diff --check` passed. Independent validation uses `pycollada`; no desktop visual, Viewer, OpenSim, or grid acceptance was performed.

## Pinned Viewer skeleton compatibility and four-file Ruth2 comparison - 2026-12-19

Added a read-only Avatar > Skeleton report using derived, attributed data from Second Life Viewer `avatar_skeleton.xml` revision `6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7`. It compares Classic's 26 base bones with collapsed extended-spine parents, all 133 Bento bones, and the same 133-bone reference for Fitted Mesh. Fitted collision volumes are a separate 26-entry comparison. Missing/extra names, parent differences, locally comparable source rest transforms, and unavailable/ambiguous transforms are distinct. Imported rest, bind, inverse-bind, explicit offset, Viewer reference, and creator approval data remain separate. The report is recomputed and read-only; it is not saved as project data.

The four local Ruth2 sources and exact SHA-256 hashes, plus their evidence and cross-file geometry/weight comparisons, are documented in `RUTH2_BINDING_DIAGNOSTICS.md`. In brief: `Ruth2v4.dae` geometry matches the ordered vertices in `Ruth2v4Dev.blend`; `Ruth2v4Body.dae` geometry matches the ordered `Ruth2v4Body` vertices in the partial-skeleton blend within `1e-5 m`. The body DAE's joint palette order matches two candidate group lists, but its weights differ on 775/6,227 vertices, with maximum absolute weight difference `0.1815635235`. This does not establish an original map owner. The full developer blend imports as static geometry without a skeleton or weights. All 18 meshes in the partial-skeleton fixture remain unresolved, its source weights and attachments are unchanged, and unresolved rigged export remains blocked.

Real report result for the 128-bone Ruth2 armature: Classic **26/26** names, 0 missing, 76 extra non-collision joints, 0 parent differences, and **3/26** local transform matches (23 differences); Bento **102/133** names, 31 missing, 0 extra non-collision joints, 2 parent differences, and 3 matching / 97 differing transforms; Fitted Mesh has the same general skeleton comparison. Full collision-volume comparison is **0/26**; the narrower supported shape baseline is still unapproved at **0/24**. The rig has 128/128 imported rest matrices but no source bind matrices, source inverse binds, explicit joint offsets, or Viewer-reference matrices.

Validation at the time of that earlier report: focused compatibility, offscreen UI, real Ruth2, and DAE cross-file tests **20 passed**; full standalone suite **434 passed**. The DAE import limitation identified there is addressed in the later “Ruth2 COLLADA controller-instance import” section above. No interactive desktop visual inspection, running Viewer test, or grid acceptance occurred; no mesh binding or export was attempted.

## Current real-world fixture and regression result - 2026-12-19

Use `Test Files/Ruth2v4Dev_PartialLindenSkeleton (1).blend` for real Blender-scene tests. It is 11,321,928 bytes (SHA-256 `ea9c523da81753687c27e15000c77e27ec7f77ecaba7fded0b258a30eaddbdcb`) and imports as 18 meshes, one 128-bone `OBLinden Skeleton`, 38,057 vertices, 40,668 faces, and 66,406 raw indexed influences. Twelve meshes point to the armature through modifiers and six through parent links. There are 18 detached group maps per mesh, but no per-mesh map-owner pointer; all 18 meshes therefore stay unbound and all 324 map associations stay unresolved. The importer preserves all candidate maps, indexed weights, rest transforms, and the source attachment. It reports an OpenSim Linden skeleton descriptor, no recognized authored bind/inverse-bind or explicit joint-offset records, and one missing external eyelash image. Collision baseline comparison is 0/24, so shape-driven collision-volume effects remain inactive. This fixture cannot validate skin deformation or successful rigged DAE export until a creator resolves map ownership.

Fixture-specific checks cover import and `.nexus` source preservation, unresolved binding/weight guards, collision-baseline rejection, and a synthetic animation clip exported from the real skeleton and independently read as BVH. The prior fixture-focused run had **79 passed, 0 failed, 0 skipped**, with **423 passed** in the prior full suite. For the current end-to-end increment, `test_avatar_shape` ran **14 passed, 0 failed, 0 skipped** and the full standalone suite ran **424 passed, 0 failed, 0 skipped**. No target Viewer/grid or interactive desktop validation was performed. Earlier fixture-specific measurements elsewhere in this historical log are not evidence for the current real-world asset.

## Ruth2 source ownership reinspection - 2026-12-19

Reimported `Test Files/Ruth2v4Dev_PartialLindenSkeleton (1).blend` and examined per-object source record IDs, armature linkage, every detached group-map candidate, bone-name correspondence, raw weight records, transform provenance and the OpenSim skeleton descriptor. All 18 unique mesh objects point to source armature record `blend-object:2545df99d08` (12 modifier links, 6 parent links). Each has 18 candidate group-map records, and all objects carry the same candidate-record set; the 18 records contain 13 distinct ordered maps. Every candidate group name matches a bone name, but the source lacks each mesh's per-object deform-group-list pointer. Therefore exact name correspondence cannot establish ownership and all 324 object/map pairings remain unresolved. The OpenSim Linden descriptor identifies skeleton family only; it does not bind detached maps to objects.

The real-fixture regression now verifies these facts, including the exact armature source record, candidate-set ambiguity, and the distinction between a plausible map and an authoritative owner. It confirms 66,406 indexed weight records are preserved; there are 0 recognized source bind matrices, 0 explicit joint offsets, and a **0/24** Viewer collision-baseline match. It saves/reopens the scene and embedded original source bytes, checks unresolved skin metadata remains unchanged, and verifies rigged COLLADA preflight rejects the unbound mesh. No candidate is approved. Avatar > Resolve Imported Skin now also says when the same detached record set repeats across unresolved meshes and warns that repetition is not ownership evidence. The test does not claim Ruth2 deformation or export compatibility. Existing synthetic binding-review tests cover approval/rejection, stale preview, malformed data, undo/redo and project persistence. Focused result: **8 passed, 0 failed, 0 skipped** in `test_ruth2_binding_diagnostics`; full standalone suite: **424 passed, 0 failed, 0 skipped**. `compileall` and `git diff --check` passed.

## Creator-directed multi-mesh map resolution - 2026-12-19

Avatar > Resolve Imported Skin now includes a review table for each unresolved mesh/map pair, with status and evidence that distinguishes the armature link from missing map ownership. A creator can select a single pair or explicitly select multiple rows. Multi-mesh preview is detached: it computes each proposed skinning result, reports the affected mesh/map pairs and vertex displacement at the current skeleton pose, and leaves scene geometry, bindings, and raw source maps unchanged. Shared assignment is limited to one candidate index with identical ordered group names and a complete explicit bone mapping. Approval requires a second confirmation dialog and is one atomic undoable operation; each mesh records a `creator_confirmed_batch` review decision separately from the preserved source map. Generation and per-mesh fingerprints reject stale previews; cancellation discards the detached results without changing the project. Rigged export continues to reject any mesh left unresolved.

Synthetic workflow regressions cover detached previews, single and shared multi-mesh approval, cancellation, malformed and stale requests, protection checks, atomicity, undo/redo, `.nexus` persistence, and preserved raw records. The real Ruth2 test continues to verify that all 18 meshes load unresolved with the 18 shared candidate records; it does not assign any candidate. Focused results: `test_ruth2_binding_diagnostics` **10 passed** and the offscreen multi-mesh UI test **1 passed**. Full standalone suite: **427 passed, 0 failed, 0 skipped**. `compileall` and `git diff --check` passed. No Ruth2 export, independent parse of a Ruth2 DAE, desktop visual review, or Viewer/grid acceptance occurred. Existing synthetic COLLADA interoperability tests ran in the full suite.

## End-to-end approved Fitted shape deformation - 2026-12-19

Tracing the existing path found no missing runtime step: `approve_viewer_collision_baseline` records the creator-approved baseline fingerprint; `effective_bone_effects` resolves supported direct and driven shape parameters; `deformed_vertices` applies baseline-relative local scale and parent-local position deltas, then skins vertices with the existing inverse-bind matrices and weights; `Scene.set_avatar_shape` recomputes from immutable bind vertices; the typed shape operation provides undo/redo. I kept this runtime path unchanged and added an integration regression over a synthetic parented skeleton based on all 24 pinned Viewer collision transforms. One Viewer transform is deliberately perturbed to require explicit approval. A vertex weighted 1.0 to `BELLY` is affected by Fat Torso (634); an independent matrix calculation from the pinned BELLY baseline and Viewer deltas verifies its resulting position. Body Fat (637) produces the same weighted geometry as the corresponding driven Fat Torso value. The test also covers `.nexus` save/reopen, reset/repeat, undo/redo, stale approval, and unchanged weights/bind data.

Reference behavior: pinned `avatar_skeleton.xml` supplies the volume's local transform; `avatar_lad.xml` supplies Fat Torso's volume scale/position values and driven parameter; `llpolyskeletaldistortion.cpp` adds weighted scale and position changes to current joint transforms; `llpolymorph.cpp` resolves volume morphs by exact collision-volume name. These are source-derived checks, not execution of the Viewer. The real Ruth2 replacement fixture remains a negative compatibility check (0/24 baseline, all weighted meshes unbound due missing map ownership); it cannot validate skin deformation. Surface morphs, other appearance effects, complete Viewer parity, Avastar custom-bind conversion, and actual Fitted Mesh/viewer/grid acceptance remain unsupported or unverified. No interactive desktop visual inspection was performed.

## Verified Viewer collision-volume baselines - 2026-12-19

- Added a versioned, attributed catalog of 24 collision-volume transforms used by the currently supported shape-effect subset. It is extracted from pinned Second Life Viewer revision `6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7` `avatar_skeleton.xml`; the other two collision volumes have no effect in Nexus's supported subset. Each catalog record retains exact name, parent, local position, Euler degrees, and scale. Viewer `llavatarappearance.cpp` parses these records into collision-volume joints with `mayaQ(..., XYZ)`; `xform.cpp` defines parent/world transform composition; `llpolyskeletaldistortion.cpp` adds weighted scale and position deltas to current values.
- Automatic baseline use requires all 24 exact collision names, expected parents, and local transforms within 1 mm position / 0.002 basis tolerance. No transform is inferred from a name or profile. For an ambiguous but creator-confirmed rig, Avatar > Shape exposes a review and explicit approval action. Approval stores the pinned reference and a SHA-256 fingerprint over the supported collision bones' names, parents, and rest matrices. A later change makes it stale and disables the baseline until reviewed again. The operation is undoable and persists through `.nexus`. Old projects without the optional field remain neutral/unapproved.
- With an active baseline, shape scale is the Viewer target/reference ratio `(reference_scale + delta) / reference_scale`, applied to the imported local rest basis; position delta remains additive in parent-local coordinates. Imported rest, source bind, inverse bind, standard-reference, explicit offset, geometry, and weights are not rewritten. Direct non-collision skeletal effects remain available without a collision baseline. Collision-only values and dependent outputs are reported as preserved but unevaluated until reference proof or explicit approval. Surface morphs, other appearance effects, and full Viewer parity remain unsupported.
- Synthetic checks cover exact-reference recognition for all 24 records, missing/mismatched hierarchy, creator approval and required confirmation, fingerprint invalidation, unit and non-unit rest bases, additive scale/position effects, driver boundaries, repeat/reset, undo/redo, `.nexus` persistence, legacy defaults, and unchanged bind/weight records. These use catalog-derived synthetic skeletons and are not running-Viewer comparisons.
- Real fixture: `Test Files/Ruth2v4Dev_PartialLindenSkeleton (1).blend` imports 18 meshes and a 128-bone armature. Its collision baseline comparison is **0/24**, with every supported collision transform differing from the pinned local reference; there is no valid automatic Viewer-reference relationship. All mesh-to-weight-map associations remain unresolved, so this fixture does not demonstrate weighted shape deformation. See the current fixture summary above for source evidence.
- The earlier full-suite report of **306 passed, 1 failed, 6 errors, 108 skipped** came from a Python environment missing the declared `manifold3d`, PySide6, and pycollada test dependencies. The project test environment at `C:\src\.nexus-studio-ui-test-env` has those dependencies. Its earlier baseline ran **421 tests: 419 passed, 0 failed, 2 skipped** when the Ruth2 fixture was absent; later fixture tests added coverage. For this increment, focused shape tests ran **14 passed, 0 failed, 0 skipped** and the full standalone suite ran **424 passed, 0 failed, 0 skipped** with the replacement Ruth2 fixture present. PySide6, pycollada and manifold3d-dependent checks ran. The OpenGL shader test logged a nonfatal CPU renderer fallback. `compileall` and `git diff --check` passed. The prior missing-dependency errors were environment limitations, not hidden skips.
- No interactive desktop visual review, running Viewer comparison, in-world upload, or grid acceptance was performed.

## Fitted Mesh collision-weight preflight - 2026-12-18

- Fitted DAE preflight now returns per-mesh coverage against the pinned Second Life viewer-derived rig/collision transform subset: supported collision-volume effect names, which are present in the skeleton, which have positive weights on this mesh, and which active effects are absent or unweighted. It lists active shape values preserved but not evaluated, unsupported driver targets, and explicitly reports that legacy surface morphs and full viewer shape parity are not evaluated. The Avatar preflight tooltip exposes these details.
- Collision-volume joints remain optional per garment, as stated by the Second Life Fitted Mesh guide. Preflight does not require every collision bone. Invalid bindings still fail validation; unknown weighted joint names still fail the selected target profile. No weights, hierarchy, shape values, or export data are modified by reporting.
- Authority checked: official Viewer `avatar_lad.xml`, `llpolymorph.cpp`, and `llpolymorph.h` at revision `6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7`; `volume_morph` entries identify named collision volumes with scale/position deltas, and Viewer code connects those exact names to collision-volume joints. Official Fitted Mesh documentation states that collision-bone skinning enables shape-slider fitting and users include only collision bones they intend to use. The Project Bento guide identifies controls relying on collision volumes and controls unsupported by that mechanism.
- Real `Test Files/Nexus_Rig_03.blend`: one 208-bone rig and 19 bound meshes; all 19 use positively weighted fitted collision-volume joints. `Ruth2v4Body` has 6,227 vertices, 20 weighted collision-volume joint names, and 21 of the 24 locally represented shape records with collision effects touch at least one positively weighted joint. The file has no active shape values at import. A prior fixture regression evaluates viewer-derived Fat Torso and Body Fat driver effects, confirms mesh deformation and unchanged weights, and now saves/reopens the real rig's shape state and exact weights. Thirteen of its 19 meshes pass current SL Fitted structural preflight without weight conversion; six fail the four-influence check. No universal conclusion is drawn from those counts.
- A new real-body test exports `Ruth2v4Body` without conversion and parses it with independent `pycollada`; all 20 positively weighted collision joints remain in the controller palette, with vertex/controller counts intact and original in-memory weights unchanged. This is structural/parser evidence, not viewer or grid acceptance. The test confirms the unresolved source bind-metadata guard remains active in its existing regression.
- Focused Fitted preflight, shape, and independent COLLADA tests: **19 passed, 0 failed, 0 skipped**; the added offscreen preflight-tooltip regression also passed independently. Full standalone suite: **418 run, 416 passed, 0 failed, 2 skipped**; both skips require the unavailable Ruth2 source fixture. Offscreen UI tests ran in the suite. `compileall` and `git diff --check` passed. No interactive desktop GUI, viewer, or grid acceptance was performed.
- Limitation: collision-bone weights and the native subset do not prove actual Second Life/OpenSim slider deformation. Surface morphs, unhandled appearance effects, full viewer shape parity, Avastar bind conversion, and viewer/grid acceptance remain unsupported or unverified. Do not call the exporter Fitted Mesh compatible based only on DAE structure.

## Evidence-based Avastar source bind/rest metadata - 2026-12-18

- The Blender bone custom-property reader now recognizes documented `rest_mat` and `bind_mat` IDProperty arrays (16 finite float/double values), preserves their flattened source values separately on each native bone, and records malformed/duplicate supported properties as unsupported/ambiguous. `.nexus` save/reopen retains these optional fields; older projects remain readable. The Avatar transform report distinguishes detected, raw-preserved, meaning-recognized, and unsupported records. These are Blender COLLADA matrix-property names that may occur in Avastar workflows; the importer does not certify the creating add-on.
- These properties are metadata only: `rest_mat` and `bind_mat` are documented as original rest-pose and bind-pose matrices. Nexus does not currently convert their Blender/source basis into operational Nexus transforms or use them for deformation. Rigged DAE preflight/export fails with a clear reason when those records are present, preserving any existing destination. Custom joint offsets are not inferred from rest matrices. Existing generic DAE behavior remains unchanged for rigs without these source records.
- Evidence: the Blender COLLADA documentation defines `rest_mat`/`bind_mat` as original matrices; Avastar's v3.0 bind-pose guide says its bind pose is the difference from the standard SL rig, while edited joint positions are a separate concept. References: [Blender COLLADA manual](https://docs.blender.org/manual/en/3.3/files/import_export/collada.html), [Avastar Bind Pose workflow](https://deliveries.avalab.org/docs/avastar/300/avastar-workflows/bind-pose/), [Avastar Joint Positions](https://deliveries.avalab.org/docs/avastar/300/knowledge/joint-positions/). The Avastar documentation path is version 3.0; the Blender manual is version 3.3. No source revision was copied into Nexus.
- Real fixture inspected: `Test Files/Nexus_Rig_03.blend`, one armature with 208 bones; none of those bones has a custom-property group, so no `rest_mat` or `bind_mat` values were present. The imported source rest matrices remain present; source bind matrices and explicit joint offsets remain absent/unknown. The Ruth2 fixture was unavailable in this checkout's `Test Files` and was not newly inspected in this pass.
- Synthetic parser/model tests cover valid float and double arrays, malformed lengths, absence, persistence, import undo/redo, and old-project defaults. Independent `pycollada` tests continue to parse the generic no-metadata export path; a new regression confirms unresolved source bind/rest metadata blocks DAE export and preserves an existing destination. This does not test an Avastar conversion or viewer output.
- Focused skeleton import, independent COLLADA, and real-rig weight-reduction tests: **20 passed, 0 failed, 0 skipped**. Full standalone suite: **412 run, 410 passed, 0 failed, 2 skipped**; both skips require the unavailable Ruth2 fixture. `compileall` and `git diff --check` passed. Offscreen UI tests ran in the full suite; no interactive desktop, viewer, or grid check was performed.
- Remaining blocker: no supplied fixture contains the documented source matrices, and no authoritative paired source/output asset establishes their basis, per-mesh relation, or safe DAE conversion. Authentic Avastar fixture data with `rest_mat`, `bind_mat`, edited joint positions and matching mesh-bind evidence is needed before activation or conversion can be implemented safely.

## Responsive occlusion-aware paint strokes - 2026-12-18

- Visible-surface strokes keep immediate per-ray evaluation through 20,000 triangles. Above that threshold, an ordered brush path is checked against the already prepared geometry snapshot/BVH on the worker thread. Preview weights remain detached until a batch's pointer revision, scene generation, operation generation, object binding, viewport state, and viewport size are still current. New cursor positions cancel an obsolete ray batch and coalesce to the latest endpoint; the worker recomputes the ordered interpolated path from the last accepted sample. Release waits for the latest batch before committing one undoable operation. Escape, undo/redo, scene refresh, viewport changes, and worker errors discard the detached stroke without partial scene edits.
- A batch is bounded to 1,000,000 brush candidates. Exceeding it cancels the full stroke with an error; there is no through-mesh fallback. The existing 250,000-triangle/500,000-vertex mesh caps and 96 MiB one-entry exact-geometry BVH cache are unchanged. Small meshes retain immediate sampling; meshes above 20,000 triangles use asynchronous samples. Wireframe remains unavailable.
- Real fixture: `Test Files/Nexus_Rig_03.blend`, `Ruth2v4Body`, 6,227 vertices / 12,338 triangulated triangles. Checking one ray per vertex took **1.481 s untraced** (0.238 ms/ray); with `tracemalloc` active the same pass took **32.670 s**, with **0.241 MiB peak incremental Python allocation**. Prepared BVH estimated retained graph: **4,363,016 bytes**. These timings are an offline per-vertex visibility benchmark, not an interactive GUI measurement.
- Synthetic fixture: 220×220 planar grid, 48,400 vertices / 95,922 triangles. All vertex rays took **0.602 s untraced** (0.0124 ms/ray). With `tracemalloc`, BVH construction peaked at **84.924 MiB incremental Python allocation** and the ray pass peaked at **0.634 MiB incremental allocation**; retained BVH estimate **36,196,008 bytes**. Input geometry was allocated before tracing, and traced allocation is not process RSS or native-memory accounting. This controlled mesh is not a high-poly guarantee. Python 3.11.9, Windows 10 build 26300.
- Focused weight-paint and offscreen Avatar UI tests: **55 passed, 0 failed, 0 skipped**. Full standalone suite: **410 run, 408 passed, 0 failed, 2 skipped**; both skips require the unavailable Ruth2 fixture. Tests cover ordered latest-pointer coalescing, stale viewport/result discard, cancellation, worker error rollback, release, undo/redo, and existing paint operations. `compileall` and `git diff --check` passed. No desktop visual acceptance, independent parser validation, or viewer/grid testing was performed; no authentic clothing fixture was available.
- Remaining limits: per-ray queries on meshes above 20,000 triangles run off the UI thread, but wait for the worker's current ordered batch before showing newer detached preview changes. The candidate budget can cancel unusually dense/long strokes. The 20,000-triangle sync threshold is a conservative routing threshold, not a measured responsiveness boundary; no user-input latency target or high-poly real mesh was validated. Wireframe is still unavailable.

## Responsive visible-surface weight painting - 2026-12-18

- Visible-surface strokes now prepare a detached mesh/binding snapshot, evaluate current skin deformation, build/reuse the triangle BVH, and project candidate vertices in a single cancelable worker. The UI displays phase/progress and cancellation; queued pointer samples are replayed only after preparation succeeds. Cancel, worker error, scene/operation generation changes, active viewport camera changes, and resize discard the prepared stroke without changing weights. Existing brush modes, mirrors, locks, and one-operation undo semantics remain on the existing stroke path.
- A one-entry cache reuses acceleration only when evaluated world-space points and face topology match exactly. The measured retained Python object estimate must fit within 96 MiB; otherwise the tree is used for that stroke but not retained. The protective limits remain 250,000 triangles and 500,000 vertices. Wireframe remains unavailable because hidden mesh edges are drawn there, so filled-surface occlusion would not match its displayed visibility; the UI explains this and never falls back to through-mesh painting.
- On `Test Files/Nexus_Rig_03.blend`, largest mesh `Ruth2v4Body` (6,227 vertices, 6,182 faces, 12,338 triangulated faces): worker-equivalent snapshot copying took **0.077 s**; current-pose/world transform plus first BVH preparation took **2.585 s total**, with **13.075 MiB peak traced Python allocation**. The tree/cache estimate was **4.161 MiB**. An exact cached lookup took **0.0025 s**. Python 3.11.9, Windows 10 build 26300; these are single local measurements on this named low/mid-sized mesh, not high-poly guarantees. No authentic clothing fixture was available.
- Focused weight-paint and offscreen Avatar UI suite: **50 passed, 0 failed, 0 skipped**. It covers worker completion, cancellation without edits, stale scene/camera discard, exact cache reuse/invalidation and memory cap, progress/cancellation during BVH construction, protective triangle limit, finite-ray visibility, explicit cancellation before a stroke, and existing weight/edit/undo behavior. The full applicable standalone suite ran **405 tests: 403 passed, 0 failed, 2 skipped**; both skips require the unavailable Ruth2 fixture. No desktop visual, independent renderer, or viewer/grid acceptance was performed.
- Remaining limits: the 250,000-triangle ceiling is retained because no authorized high-poly mesh was available to qualify memory and responsiveness at the boundary. Wireframe cannot use the same visible-surface definition. Snapshot collection references are copied in cancelable worker chunks; transform matrix resolution and initial reference capture remain owner-thread operations. Per-ray queries run synchronously during brush samples and have not been profiled on high-poly meshes.

## Clothing Fit completion increment - 2026-12-18

- Implemented detached selected-region surface-offset and adjacency-smoothing previews, plus outside-only clearance adjustment when the reference body passes solid qualification. The preview uses world-space face normals and inverse object transforms, supports nonuniform/mirrored invertible garment transforms, and rejects ambiguous normals, inside vertices, unqualified bodies, and shaped/posed bound rigs. Applying approved positions is one protected undoable operation and updates the binding rest vertices alongside geometry.
- Shape batches now sample checked neutral/current or imported Nexus JSON/Linden shape XML configurations across checked animation clips and discrete frames. The worker uses detached scene copies, reports progress/cancellation, identifies the worst discrete sample, and caps the total at 512 combinations. Transfer previews now retain actual proposed deformed vertices and the viewport offers a detached wireframe mode, separate from the proposed-weight heat map.
- Focused tests: **34 passed, 0 failed, 0 skipped** across Clothing Fit and offscreen animation/Avatar UI tests. Full isolated standalone suite after the final skeleton-compatibility guard: **398 run, 396 passed, 0 failed, 2 skipped**; both skips require the unavailable Ruth2 source fixture. `compileall` and `git diff --check` passed.
- Local fixture timing used Python 3.11.9 on Windows 10 build 26300 and `Test Files/Nexus_Rig_03.blend` (largest imported object `Ruth2v4Body`: 6,227 vertices, 6,182 faces / 12,338 triangulated triangles). An all-vertex surface-offset preview took **4.674 s** with `tracemalloc` enabled and reported **17.25 MiB peak traced Python allocation**. Body qualification took **6.365 s**, returned unsuitable because of 122 open boundary edges, and tested 12,338 triangles / 120,394 candidate pairs. This fixture is not a garment or a high-poly qualification; traced allocations and timings are one local sample, not production-performance evidence. The actual GUI preview now runs through a cancelable progress worker. Occlusion painting itself remains synchronous and unoptimized.
- Limits: no preview-time before/after clearance/intersection comparison, displacement falloff, or automatic fitting for inside/unqualified surfaces. Fitting commits require neutral rest pose and empty shape values on bound skeletons. The deformation overlay is a detached wireframe over the original fill, not shaded final deformation. No authentic clothing, desktop visual, viewer, or grid acceptance occurred.

## Conservative body solid qualification - 2026-12-18

- Clothing diagnostics now qualify the evaluated body surface before using ray-parity inside/outside results. The bounded pass checks boundary/nonmanifold edges, opposing orientation on shared edges, degenerate triangles, duplicate faces, connected shell count, and nonadjacent BVH-pruned triangle crossings/coplanar overlaps. Only a single closed oriented surface with no detected defects receives `suitable`; open, multiply connected, degenerate, duplicated, reoriented, or intersecting surfaces are `unsuitable`; over-limit work is `incomplete`. Unsuitable/incomplete bodies retain unsigned distance and body/garment crossing diagnostics, but no signed inside claim. The UI reports reasons.
- Synthetic tests cover a suitable box, open surfaces, flipped face orientation, duplicates, degenerates, nonadjacent crossing triangles, and qualification limits. Focused Clothing Fit tests: **10 passed, 0 failed, 0 skipped**. Full-suite validation is pending for this slice.
- Full isolated standalone suite: **390 run, 388 passed, 0 failed, 2 skipped**; both skips require the unavailable Ruth2 fixture. `compileall` and `git diff --check` passed. Expected injected OpenGL failure diagnostic came from CPU fallback coverage. Bounds: 250,000 triangles and 5,000,000 broad-phase candidate pairs. Face adjacency sharing a vertex is excluded from self-intersection pairs; complex vertex-touching overlaps and nested/disconnected shells are conservatively unsuitable or may remain undetected where adjacency masks a fold. There is no cached result and no high-poly timing yet. This is geometry qualification, not a proof of Second Life/OpenSim shape behavior.

## Visible-surface weight painting - 2026-12-18

- Added an opt-in Visible surface only brush setting. At stroke start the current deformed mesh is transformed to world space and an active-mesh triangle BVH is built; candidate vertices are ray-tested from the active viewport camera and hidden candidates are skipped. The mode refuses to run in wireframe, on meshes with no faces, or above 250,000 triangles, with a message to turn it off for through-mesh painting. It never silently falls back. Visibility results are cached per stroke; each completed stroke still commits as the existing single undoable edit and Escape still cancels the pending stroke.
- Ray tests verify that a front triangle occludes a back-side target while the target surface itself does not count as an occluder. Offscreen UI tests cover the visible-surface control and explicit through-mesh state. Focused weight-paint and animation-panel suite: **40 passed, 0 failed, 0 skipped**. The full-suite run for this slice is recorded below when available.
- This is algorithmic/synthetic coverage only. The full isolated standalone suite: **388 run, 386 passed, 0 failed, 2 skipped**; both skips require the unavailable Ruth2 fixture. `compileall` and `git diff --check` passed. The suite emitted its expected injected OpenGL initialization failure diagnostic from CPU fallback coverage. BVH build occurs synchronously at stroke start and is capped at 250,000 triangles; realistic high-poly responsiveness, complex camera/mesh visual acceptance, and desktop review remain unverified. Wireframe disables the mode because its display does not hide occluded surfaces.

## Detached transfer-weight viewport preview - 2026-12-18

- Controlled Weight Transfer now has a separate “Show proposed weights in viewport” toggle. It renders the selected bone’s proposed heat values on the target without applying weights or requiring an unbound garment to become bound. Both GPU geometry and the CPU fallback use the detached values. The preview is cleared on apply, cancel, selection/project changes, and stale-result rejection; committed/source weight data is unchanged before approval.
- Focused CPU/GPU renderer and offscreen UI tests passed. Full isolated standalone suite: **386 run, 384 passed, 0 failed, 2 skipped**; both skips require the unavailable Ruth2 source fixture. `compileall` and `git diff --check` passed. Expected injected OpenGL initialization failure diagnostic came from CPU fallback coverage.
- This is a bone-weight heat map, not a rendered deformed garment. The provisional deformation is still reported numerically; a detached mesh deformation overlay and actual clothing/viewer acceptance remain open. No desktop visual review was performed.

## Cancellable animation-sampled clothing diagnostics - 2026-12-18

- Avatar > Clothing Fit now samples a selected animation clip at a user-configured frame interval. Sampling is capped at 256 explicit frames, includes the clip end, reports discrete sample counts and the minimum-distance sample, and exposes flagged vertices/faces from that worst sample. It reports that samples are discrete and uses the current stored shape configuration; continuous motion and shape-preset batches are not tested. Work runs against a detached scene copy, reports progress, checks cancellation through geometry traversal, and leaves the project unchanged. The fit-face selection button is now present in the panel.
- Synthetic regressions verify a weighted garment moving across three frames, read-only scene state, progress, cancellation, invalid frame bounds, and offscreen panel controls. Focused fit/UI tests: **22 passed, 0 failed, 0 skipped**. Full isolated standalone suite: **384 run, 382 passed, 0 failed, 2 skipped**; both skips require the unavailable user-provided Ruth2 fixture. `compileall` and `git diff --check` passed. The suite printed its expected injected OpenGL initialization failure from CPU fallback coverage.
- No authentic clothing fixture was available. This is discrete synthetic animation diagnostics, not continuous collision detection, body self-intersection qualification, or viewer/grid validation. Desktop visual review was not performed.

## Explicit mirrored skin painting - 2026-12-18

- Weight Painting now offers an explicit source-bone/mirror-bone pair, symmetry axis and plane, positive-to-negative or reverse direction, and matching tolerance. Mutual nearest geometric correspondence is built in mesh-local space using a spatial hash; ambiguous, unmatched, and center-plane vertices are reported and skipped. A stroke edits the selected-side bone and paired-side bone through one validated operation, preserving one-step undo and the original weight baseline. The UI never infers bone pairs from L/R name patterns. Mirroring is based on explicit creator mapping, not an authority claim about a custom skeleton.
- Focused mirror, paint and offscreen UI tests: **39 passed, 0 failed, 0 skipped**. Tests cover symmetric and ambiguous/asymmetric geometry, tolerance validation, explicit bone pairing, paired brush operation and undo. Full isolated standalone suite: **381 run, 379 passed, 0 failed, 2 skipped** (`QT_QPA_PLATFORM=offscreen`); both skips require the unavailable Ruth2 source fixture. `compileall` and `git diff --check` passed. Expected injected OpenGL initialization failure diagnostic came from CPU fallback regression.
- Matching currently runs synchronously when a mirrored stroke starts; the UI disables it above 100,000 vertices and the bounded service rejects more than 500,000. There is no cancellation/progress for correspondence building, and no high-poly timing was recorded. Brush occlusion filtering is still absent, so mirrored painting inherits screen-projected brush coverage and can include hidden vertices. No authentic clothing or avatar fixture was used for symmetry acceptance.

## Weight copy/paste completion - 2026-12-18

- Avatar > Weight Painting now copies one selected vertex's editable influences and pastes that assignment to one or more explicitly selected vertices on the same exact skeleton. Replace and Blend policies are available; locked influences are preserved where feasible, and missing bones, invalid rows, lock conflicts, unresolved bindings, and cross-skeleton paste attempts fail without mutation. A paste is one validated operation and participates in undo/redo. Original imported `source_weights` are never changed. Multi-source-row correspondence is deliberately not inferred; this UI path is one-to-many from a single source vertex.
- Focused weight and offscreen animation/Avatar UI tests: **34 passed, 0 failures, 0 skips**. Coverage includes successful one-to-many UI paste, replace behavior, source baseline preservation, undo/redo, unknown bone rejection, and locked influence conflict rollback. Full isolated standalone suite: **376 run, 374 passed, 0 failed, 2 skipped** (`QT_QPA_PLATFORM=offscreen`). Both skips require the unavailable Ruth2 fixture. `compileall` and `git diff --check` passed; expected injected OpenGL failure diagnostic came from CPU fallback coverage.

## Clothing transform and surface-intersection increment - 2026-12-18

- New/manual `SkinBinding` data can store an additive mesh-local-to-skeleton affine bind matrix; absent matrices preserve the historical identity interpretation. Unrigged clothing binding now captures the garment's parent-composed world transform and uses an inverse-validated matrix for skinning. Translation, rotation, nonuniform and negative scales are supported as invertible affine transforms. Singular/nonfinite transforms reject before approval. New garment geometry, placement, UVs, materials and source state remain detached through preview; approval remains one undoable `creator_approved_transfer` operation. Transfer correspondence is measured in the current world space.
- Clearance diagnostics now use BVH broad-phase candidate pairs and triangle separating-axis checks to find triangle crossings even when all garment vertices lie outside the body. Coplanar overlap/contact is reported separately. The Avatar panel can color the current report on the garment and select affected vertices or faces. The overlay is display-only, and is suppressed when the scene generation changes. Existing weight colors remain available. Ray-parity inside candidates remain provisional because body self-intersection, consistent orientation, and robust closed-volume validation are not implemented.
- Focused synthetic regressions cover parented translation/rotation/nonuniform and mirrored scale binding, neutral transform retention, posed deformation against a skeleton-space reference, singular-transform rejection, triangle crossings with no inside garment vertices, and coplanar contact. Focused tests: **37 passed, 0 failures, 0 skips** across `test_weight_paint`, `test_clothing_fit`, and `test_animation_ui` after the final UI wording correction. Full isolated standalone suite: **373 run, 371 passed, 0 failed, 2 skipped** (`QT_QPA_PLATFORM=offscreen`); both skips require the unavailable Ruth2 source fixture. `compileall` and `git diff --check` passed. A first UI test invocation had one stale wording assertion fail; the wording was corrected and the focused suite rerun successfully. The suite emitted its expected injected OpenGL shader-failure diagnostic in the CPU fallback regression.
- This validates transform math on synthetic geometry and the repository's real Nexus_Rig_03 weight regressions, not an authentic clothing asset or viewer behavior. The existing COLLADA exporter writes world-space geometry and shared skeleton transforms; target viewer acceptance for newly transformed garment bindings remains unverified. Fitting adjustments, mirrored painting, copy/paste, occlusion filtering, transfer-deformation preview, shape/animation batch fit testing, and body self-intersection qualification remain open. No desktop visual review, push, workflow, build, package, installer, release or in-world upload occurred.

## Clothing bind workflow and clearance diagnostics - 2026-12-18

- The Avatar UI supports binding an unrigged garment from a confirmed body with the creator-selected, exact same skeleton. It builds a detached nearest-surface/nearest-vertex transfer preview and commits binding plus initial weights as one undoable approval. New binding provenance is `creator_approved_transfer`; no original source-weight baseline is fabricated. Identity world transforms are required for both meshes; other bind-space conversions reject safely. Unresolved imported skin candidates remain blocked.
- Clothing Fit Diagnostics samples all garment vertices against an accelerated body triangle surface at the current evaluated scene pose. It reports unsigned distance min/mean/max, below-threshold samples, and can select flagged garment vertices. Closed edge-manifold bodies also get provisional ray-parity inside candidates; self-intersections are not checked, so these are not definitive penetration labels. Open/nonmanifold bodies do not get inside classification. Triangle/triangle crossings, continuous animation, shape-preset batches, viewport color overlays and geometric fit adjustments are not implemented.
- Synthetic box-garment tests cover detached preview, approval, stale rejection, source and mesh preservation, ambiguity and transform safeguards, undo/redo, and `.nexus` save/reopen. UI tests cover approval and selection of diagnostic vertices. No authentic clothing asset exists in the fixture set. A synthetic nested-sphere timing run on `AMD64 Family 25 Model 117 Stepping 2, AuthenticAMD` (16 logical CPUs) used a 1,986-vertex/2,048-face body and 482-vertex/512-face garment proxy: 482 ray-parity inside candidates; 0.455444 s. Peak memory was not measured; this is a small synthetic run, not a performance guarantee or clothing qualification.
- Focused tests: **33 passed, 0 failures, 0 skips** across `test_clothing_fit`, `test_weight_paint`, and `test_animation_ui`. Full standalone suite using `C:\src\.nexus-studio-ui-test-env` and `QT_QPA_PLATFORM=offscreen`: **369 tests, 0 failures, 2 skipped** in 80.369 s. Both skips require the user-provided Ruth2 source fixture, which was unavailable to this checkout's test run. `compileall` passed. `git diff --check` passed after source changes. One expected OpenGL shader failure was injected by the CPU fallback regression. No interactive desktop, viewer/grid, build, package, workflow, installer, release or upload was performed.

## Unrigged clothing binding and approved weight transfer - 2026-12-18

- Added an Avatar-panel path for binding an unrigged garment using an established body and the explicitly selected same skeleton. The worker preview uses a detached scene and the existing nearest-surface/nearest-vertex transfer implementation. Apply revalidates the preview fingerprint and commits the new binding plus transferred rows in one operation. Serialization records `binding_origin="creator_approved_transfer"`; no source weights are invented for newly bound clothing. Preview/cancel preserves the original garment and source. Unresolved imported skin records are rejected.
- The current bind-space implementation accepts only identity world transforms for both body and garment. Arbitrary transform-to-skeleton bind conversion is not implemented and is rejected with an actionable error. The source and garment must use the exact same skeleton ID. Partial distance-limited transfer may leave unweighted vertices and is not export-ready until corrected.
- Synthetic box-garment tests covered detached preview, approval, weight assignment, source/mesh preservation, stale preview rejection, unresolved-source safeguard, identity-transform requirement, undo/redo, and `.nexus` save/reopen. The offscreen Avatar UI test exercised skeleton selection, detached preview, confirmation, provenance and undo. No authentic clothing asset is present in `Test Files`; no production garment or viewer fit was tested. Existing Nexus_Rig_03 tests remain the real-rig evidence; they do not establish clothing compatibility.
- Focused suite: **28 passed, 0 failures, 0 skips** across `test_weight_paint` and `test_animation_ui`. Full standalone suite using `C:\src\.nexus-studio-ui-test-env` with `QT_QPA_PLATFORM=offscreen`: **364 passed, 0 failures, 0 skips** in 76.883 s. `compileall` passed. `git diff --check` is recorded after final source/docs review. The expected injected OpenGL shader-failure message is from the CPU fallback test. This is source/offscreen validation; no GUI visual review, build, packaging, viewer, grid, or in-world test occurred.
- Still unimplemented: full Clothing Fit Studio, body/garment intersection and clearance diagnostics, penetration classification, clearance overlay, geometry fit previews/adjustments, shape/animation batch fit sampling, mirror painting, weight copy/paste, occlusion-aware painting, provisional deformed-target viewport display, skeleton remapping, and authentic garment validation.

## Native skin-weight painting and controlled transfer - 2026-12-18

- The native `SkinBinding` now keeps an optional verified imported/approved `source_weights` baseline separately from editable weights. The field is additive in `.nexus`; old files without it still load, and manually bound meshes without a verified baseline cannot use Restore Original. Blender imports and explicitly approved detached-map bindings seed the baseline while preserving their original source attachment/raw records.
- Avatar > Weight Painting exposes Add, Subtract, Replace, Smooth (one-ring mesh-edge adjacency), and Erase strokes; radius, strength, Smooth/Linear/Hard falloff, and stroke spacing; selected-vertex restriction; GPU/CPU weight colors and a 0–1 legend; exact selected-vertex influence editing; lock toggles; total-weight inspection; and Restore Original. A release commits one validated undoable edit, Escape/focus loss cancels. Painting maps the displayed/deformed vertices back to their original binding vertex indices and reevaluates deformation from immutable rest vertices after edits. Unresolved Ruth2 meshes remain unbound and cannot be painted or transferred. Viewport brushes are currently screen-projected rather than occlusion-aware; mirror painting, copy/paste, skeleton/wireframe overlays, and invalid-weight highlighting are not implemented.
- Controlled transfer has a worker-based detached preview and explicit Apply Preview confirmation. Avatar controls offer nearest-surface (triangle/BVH barycentric interpolation) and nearest-vertex transfer, Replace/Blend/Fill-unweighted policies, maximum distance, selected-target restriction, and locked target influences. Source and target must have confirmed bindings to the exact same skeleton ID. Previews report affected/unmatched counts, distance min/mean/max, four-influence warning counts, and current-pose deformation max/mean/RMS deltas. Stale source, target, skeleton, transform, settings, or project snapshots are rejected. Applying is one undoable owner-thread operation; cancellation leaves scene weights unchanged. The bounded API requires explicit target-to-source indices for exact-topology transfer, but that method is not exposed in the UI. Cross-skeleton remapping, a visual deformed-target overlay, and clothing-specific acceptance remain unavailable.
- Source weights, transfer source data, mesh UVs/materials, and topology are not altered by preview. Editable target weights survive `.nexus` save/reopen and can be undone/redone. Weight edits/transfer reevaluate the bound mesh from rest vertices and current pose/shape state. Existing export-only reduction remains a separate approval process.
- Real `Test Files/Nexus_Rig_03.blend`: an editable weight was changed on a confirmed mesh while its imported source baseline remained identical; undo/redo passed. A painted mesh with no more than four influences exported as `sl_fitted`; independent `pycollada==0.9.3` parsing confirmed that the selected vertex's joint names and edited weight values matched the editable layer. A separate real-asset transfer diagnostic used `Ruth2v4Body` (6,227 vertices / 6,182 faces) to `Chest_L` (541 / 516): preview affected 541 vertices, found no unmatched vertices within 1 m, maximum transfer distance `0.0020189348 m`, and measured max deformation delta `0 m` for that pair. This is a mesh-to-mesh diagnostic within the supplied rig, not a clothing compatibility result; Ruth2 remains unresolved and is not used as a transfer source.
- On this Windows machine (`AMD64 Family 25 Model 117 Stepping 2`, 16 logical CPUs), importing the 5,028,716-byte Nexus_Rig_03 fixture took 1.338 s and a separate nearest-surface preview of the above 6,227/541-vertex pair took 0.343 s. This is a one-run Python source measurement, not a performance guarantee or viewport brush benchmark. Transfer preview runs in a worker with bounded limits of 500,000 vertices per mesh, 1,000,000 staged triangles, and 2,000,000 staged influences. Cancellation is checked during index construction and target mapping; project snapshot creation and final owner-thread operation/undo snapshots still run on the UI thread.
- Focused tests: **24 passed** across `test_weight_paint` and `test_animation_ui`; includes real fixture editing/export parsing/transfer, paint operations, lock conflicts, cancellation, adjacency smoothing, GPU/CPU colors, source restoration, undo/redo, save/reopen, transformed nearest transfer, stale previews, explicit correspondence, and offscreen preview cancellation/approval UI. Full standalone PySide6 offscreen suite: **360 passed, 0 failures, 0 skips** in the available isolated environment. `compileall` and `git diff --check` passed. The suite's injected OpenGL initialization failure message is expected in its CPU fallback test. No interactive desktop or viewer/grid test was performed.
- Not implemented in this slice: mirrored paint and validated left/right vertex pairing, copy/paste weights, occlusion-aware brush filtering, a true viewport overlay of proposed transfer deformation, explicit compatible skeleton remapping, authentic clothing fixture testing, or visual desktop acceptance. No workflow, build, package, installer, release, push, or in-world action occurred.

## Ruth2 binding diagnostics and weight-map ownership review - 2026-12-18

- The real local `Ruth2v4Dev_PartialLindenSkeleton (1).blend` (11,321,928 bytes; SHA-256 `ea9c523da81753687c27e15000c77e27ec7f77ecaba7fded0b258a30eaddbdcb`) imports 18 meshes, 38,057 vertices, 40,668 faces, one 128-bone skeleton, and 66,406 raw per-vertex influence records. Twelve mesh objects have an Armature modifier reference to the skeleton; six directly parent to it. All 18 remain unbound because their per-mesh vertex-group list pointers are absent. The file contains 18 detached candidate maps for each mesh (324 possible mesh/map pairings, 13 unique ordered map contents); pointer/order/count/name similarity does not prove ownership. The prior Ruth2 inventory is in `RUTH2_BINDING_DIAGNOSTICS.md`.
- Unresolved records now preserve source object/mesh/armature block IDs, detached group-list record IDs, raw influence records in original per-vertex order, map names/indexes, and the existing content-addressed source attachment. New `.nexus` fields are optional and older unresolved-skin records remain readable. Diagnostics classify mesh-to-armature linkage separately from missing mesh-to-weight-map evidence, and report duplicate candidate content, group-name matches, unmatched bones, malformed indices/weights, duplicate raw records, uncovered vertices, and joint palette size.
- Avatar > Resolve Imported Skin exposes candidate identity/status, evidence warnings, candidate group-to-bone review, provisional viewport preview, Reject Candidate, Approve and Bind, and Return to Unresolved. Exact preview fingerprints cover the mesh, unresolved/raw data, skeleton, candidate map, and selected bone mapping. Changes invalidate approval. Rejections/approvals/return decisions retain an evidence snapshot and persist through `.nexus`; all three transitions are undoable/redoable. Returning to unresolved restores bind vertices and retains source weights. Candidate names and exact name matches are never automatically promoted to authoritative ownership. Duplicate raw group records and invalid map indices block preview/approval.
- A provisional real-asset diagnostic on `Ruth2v4Body` candidate map 1 (103 name matches) translated its copied `L_LOWER_LEG` by 0.02 m. 611/6,227 vertices moved; max/mean/RMS displacement was 0.0200004 / 0.00146983 / 0.00512691 m. The real scene stayed unbound and unchanged. This is a measured evaluation of a user-review candidate, not proof of original ownership; no Ruth2 association was approved or exported.
- Focused tests: **20 passed** across the Ruth2 diagnostics, Avatar/animation offscreen UI, and native animation modules. Coverage includes real-source inventory and provisional deformation, deterministic preview, absent/conflicting evidence, duplicate/malformed/nonfinite records, invalid indices, stale approval rejection, explicit approval and rejection (including rejecting an unpreviewable candidate), undo/redo, return-to-unresolved, and project save/reopen. The UI test confirms map selection, preview/restore, preview-then-reject, approval, and return behavior. `compileall` and `git diff --check` passed.
- Full isolated PySide6 offscreen suite: **342 tests passed, 0 failures, 0 skips**. The disposable environment lacked the already-pinned test-only `pybvh==0.9.0`; it was installed in that environment before the final run. One existing CPU-fallback test prints its expected injected OpenGL initialization failure diagnostic. These are source/offscreen checks, not desktop visual acceptance. No independent DAE export was run for Ruth2 because no source-authoritative or creator-approved map exists; rigged DAE export still rejects unresolved meshes. No viewer/grid test, build, package, workflow, installer, release, or push occurred.


## Shape XML interchange and parameter drivers - 2026-12-18

- Implemented bounded Linden `linden_genepool` 1.0 / `archetype` XML import and export. The original source XML is preserved byte-for-byte in `.nexus` and can be exported unchanged. Current-shape export overlays values by stable numeric ID and retains unrelated parameters, unknown nodes/attributes, texture UUID entries, and comments; its XML formatting is normalized, and semantic round-trip assertions use Python `minidom` independently of the production `ElementTree` parser.
- The pinned Second Life Viewer revision is `6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7`. Bundled metadata contains 672 viewer parameter IDs and 359 driver edges. Of those edges, 26 target the 42 direct skeletal/collision-volume preview parameters. The viewer's piecewise driver mapping is used in dependency order, including viewer-defined defaults for driver inputs omitted from imported XML. Defaults are evaluation-only and are not added to authored values; non-XML preset behavior remains unchanged. Explicit source values remain separate from generated preview values, and upstream driver inputs are counted through chains. The shape-sex switch uses viewer parameter ID 32 (`Male_Skeleton`); duplicate display names remain distinct by ID. Ambiguous or unsupported effects are kept in the source record and reported.
- XML rejects DTD/entity declarations, NUL/UTF-16/32 input, malformed or unsupported versions, conflicting duplicate IDs, nonfinite known/unknown values, malformed texture indices, files above 4 MiB, and documents above 100,000 elements. Texture UUIDs are preserved as opaque data and never fetched. Import is previewed before applying through one undoable operation; `.nexus` save/reopen and undo/redo retain original XML bytes.
- Real fixture: `Test Files/Nexus_Rig_03.blend` (19 bound meshes, 208 bones, 12,985 vertices). Applying viewer Body Fat driver ID 637 at `0.5` generated Fat Torso/Fat Legs parameters 634/635, moved all 12,985 vertices (max `0.0287204 m`, mean `0.0082448 m`, RMS `0.0095147 m`), preserved source weights, and reset to neutral exactly. This is an implementation measurement using the pinned mapping and real rig, not a numerical comparison against a running Second Life viewer. Ruth2 remains unbound pending source-map ownership resolution.
- Focused suite: **27 tests passed** across shape XML parsing/drivers, real-rig shape deformation, Avatar offscreen UI, and COLLADA export preservation. The full isolated PySide6 offscreen suite passed **334 tests**. `compileall` and `git diff --check` passed. No authentic viewer-generated archetype fixture was available; XML fixtures are controlled, and `minidom` checks the generated output independently. No desktop visual review, viewer/grid check, build, package, installer, workflow, release, or push occurred.
- Remaining: complete surface morph targets and appearance/material effects for the driven parameter IDs that lack modeled effect payloads, authoritative viewer comparison, an actual shape XML sample from a viewer, Avastar custom bind data, clothing-fit diagnostics, Ruth2 ownership, and desktop/viewer/grid validation. A later pinned-catalog audit found unambiguous ranges for all 359 driver edges; see the 2026-12-20 audit below. This increment does not claim full Second Life/OpenSim shape or Fitted Mesh compatibility.

# Fitted avatar shape preview slice (2026-12-18)

- Added an Avatar Shape Preview backed by 42 direct transform definitions extracted from the pinned Second Life Viewer `avatar_lad.xml` revision `6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7`. The preview evaluates direct `param_skeleton` bone scale/offset effects and `volume_morph` collision-volume scale/position effects only when exact bone names are present. Shape state is bounded, undoable, serialized in `.nexus`, and unknown numeric parameter IDs are retained inertly.
- Real fixture: imported `Test Files/Nexus_Rig_03.blend` (19 bound meshes, 208 bones). The official Fat Torso parameter (`634`) changed 10,109 of 12,985 vertices; maximum displacement was 0.05594 m and mean displacement 0.01336 m. Reset returned all displayed vertices exactly to neutral; source weights and bind vertices were unchanged. This fixture has weighted collision-volume bones but did not provide Avastar-authored bind/offset metadata, so it is evidence of the supported direct transform path, not Avastar equivalence.
- An offscreen PySide6 UI test exercised the Avatar category/parameter controls, value edit, deformation, undo and redo. `pycollada==0.9.3` independently parsed a generated Fitted DAE before and during a shape preview; exported bind-shape vertex positions and skin weights matched exactly, confirming preview deformation is not baked into the existing export path.
- Focused shape/UI/DAE tests: 13 passed. Full isolated offscreen suite: **320 passed, 0 failures, 0 skips**. `compileall` and `git diff --check` passed.
- No desktop visual review, Second Life/OpenSim/Northern Lights Viewer evaluation, avatar shape XML interchange, clothing intersection analysis, build, package, installer, workflow, release, or push occurred.
- Initial-slice limits at that commit: mesh surface morph targets and parameter-driver evaluation had not yet been implemented; only direct skeletal/collision-volume transforms were evaluated. The current shape XML/driver implementation and its remaining gaps are reported above. Effects are matched by exact bone name and missing influences are not synthesized. Ruth2 remains unbound until its group-map ownership is resolved. Standard-reference skeleton conversion, Avastar bind-pose interpretation, and custom joint-position export remain open.

# Avastar transform provenance and safe rig-data preservation (2026-12-18)

- Added distinct optional `.nexus` fields for imported rest-transform provenance, source bind matrices, standard-reference matrices, and authored joint-position offsets. Each value has validated provenance; old projects load with new categories marked unknown/not provided. No DAE export math or existing inverse-bind behavior was changed.
- Avatar panel now reports imported rest, source bind/inverse-bind, reference-transform and explicit offset counts. Blender skeleton import warns that it imports rest transforms only and does not infer Avastar bind pose or offsets.
- Examined `Test Files/Nexus_Rig_03.blend` and the supplied Ruth2 `.blend` at the Blender SDNA block level. Nexus_Rig_03's object properties include Max-oriented `MapChannel:1`/`MaxHandle` fields; Ruth2's armature object includes an `osl_object_linden_skeleton` descriptor (133 bones, 26 collision volumes). These are not Avastar bind-pose/joint-offset records. The supported importer does not operationalize those custom properties; original source files remain attached to their projects.
- Focused validation: **23 tests passed** across `test_skeleton_import`, `test_animation_ui`, `test_collada_interop`, and `test_weight_reduction`. The data-model round-trip test uses an explicit authored-transform fixture; the real `.blend` check verifies that source rest matrices are not mislabeled as source bind matrices or offsets. The real Nexus_Rig_03 export-only reduction/interoperability test passed. No genuine Avastar custom-bind-pose fixture was available for a positive parse/export test.
- Full isolated PySide6 suite: **310 tests passed, 0 failures, 0 skips** (`QT_QPA_PLATFORM=offscreen`). `python -m compileall -q nexus_studio tests/standalone` and `git diff --check` passed. An injected OpenGL shader-failure message during the CPU fallback test is expected.
- No new COLLADA bind-pose export mode is enabled. No standard-reference conversion or joint-offset minimization is performed. This avoids changing deformation based on unsupported assumptions. No viewer/grid, visual desktop, build, package, installer, workflow, release, or push was performed.

## BVH export and independent animation parsing (2026-12-18)

- Full standalone suite: **305 passed, 0 failures, 0 skips** using the disposable PySide6 validation environment and `QT_QPA_PLATFORM=offscreen`. This is isolated source/offscreen validation, not packaged-runtime or visual desktop acceptance. The suite printed the expected injected OpenGL shader-failure diagnostic before its CPU-fallback test.
- Focused export/UI tests: **16 passed** across `test_bvh_export`, `test_animation_ui`, and `test_animation_export`.
- BVH output is parsed with independent `pybvh==0.9.0` (MIT, test-only). Coverage checks hierarchy, Z-up offsets, frame duration/rate, sampled rotation and root motion, malformed multi-root rejection, cancellation, and failed/cancelled export preservation. The user-facing Motion controls are exercised offscreen.
- Real source fixture: `Test Files/Nexus_Rig_03.blend` imported as 19 bound meshes and 208 bones. Its Action contains 896 single-key curves and is not a moving clip. A labeled synthetic two-key diagnostic clip was applied to the actual weighted rig; vertex positions changed, its BVH output independently parsed as 208 joints / 49 frames, and the `.nexus` save/reopen retained rig, weights, clip, and exact source bytes. This does not claim compatibility with a source animation from the fixture.
- `.anim` output was parsed with Firestorm's viewer-derived `anim_tool.py` reference (upstream source and LGPL notice retained under `tests/standalone/references/`). A test-only Python 3 bytes API adaptation was applied at load time. It verified version/header, priority, duration, loop/ease fields, joint names, quantized rotation and pelvis position samples, empty constraints, and truncated-file rejection. This is independent format-parser evidence, not execution of the Second Life viewer.
- No source Avastar bind-pose/joint-offset reference comparison, independent viewer-reference comparison of shape deformation, Ruth2 authoritative map association, graphical desktop inspection, Northern Lights Grid Viewer playback, live-grid upload, application build, package, installer, workflow, release, or push was performed.

## Bento/Fitted rigged DAE profiles and Second Life animation export (2026-12-18)

- Full standalone suite: **290 passed, 0 failures, 0 skips** (`QT_QPA_PLATFORM=offscreen`). `compileall -q nexus_studio tests/standalone` and `git diff --check` passed.
- Focused rigged DAE coverage includes 139-bone source rigs with a one-joint Bento palette, Fitted `BELLY` weights, Bento rejection of fitted names, supported ancestor checks, separate palettes for meshes sharing a rig, 111 active joints rejected without overwriting output, and preserved supplied full rest/inverse-bind matrices.
- Focused `.anim` and Motion UI tests: **9 passed** after the bounded-output guard was added. Coverage decodes the version 1.0 little-endian file structure including the single constraint-count field after the complete joint array, checks quantized rotations/pelvis positions and loop/priority/easing values, rejects static/missing-bone/out-of-range/non-root translation cases, verifies failed writes preserve existing destinations, checks early rejection of output exceeding 250,000 bytes, and exercises the Motion panel file-export path offscreen. The decoder is project test code, not an independent viewer/parser.
- A read-only local data comparison found the exporter allowlist covers all 133 `m*` joint names and all 26 collision-volume names in `NLG-Veiwer/crates/nexus-viewer/assets/character/avatar_skeleton.xml`. This checks names against that local Viewer skeleton, not DAE runtime behavior. The `.anim` header version and field order were checked against the official Second Life viewer serializer and the Second Life format documentation.
- These are source/offscreen checks only: no independent COLLADA or `.anim` parser, desktop visual review, Avastar bind/joint-offset comparison, viewer playback, or Second Life/OpenSim grid operation was performed. No build, package, workflow, installer, release, or push was initiated.

## Rig binding resolution and animation UI - current results (2026-12-18)

- Focused tests: `tests.standalone.test_native_animation` passed 6 tests. `tests.standalone.test_animation_ui` passed 2 offscreen UI tests. The full `unittest discover -s tests/standalone -p "test_*.py"` suite with `QT_QPA_PLATFORM=offscreen` and the disposable PySide6 test environment passed **276 tests, 0 failures, 0 skips**. One existing OpenGL fallback test prints its expected injected shader-failure diagnostic. This verifies source/offscreen paths, not desktop visuals.
- `Test Files/Nexus_Rig_03.blend`: 19 meshes, 208 bones, one 896-curve single-key Action; explicit per-mesh Armature modifiers target the sole skeleton, and detached group chains have identical ordered names. All 19 meshes bind; source weights include rows with more than four influences. A labeled synthetic two-key clip deformed actual fixture vertices. `.nexus` save/reopen retained skeleton, 19 bindings, weights, synthetic clip, and exact original `.blend` bytes.
- User Downloads Ruth2 fixture: import now succeeds as static/unbound scene data (18 mesh objects, 128-bone skeleton, exact original source attached). It does **not** bind or retain operational weights: group lists are detached with differing index maps and some meshes lack Armature modifier references. This is fail-closed behavior, not a successful rigged-avatar acceptance test. Earlier reports claiming Ruth2 was fully bound and deformed were incorrect and are withdrawn.
- Animation UI tests exercise three clip slots, play/pause/stop restoration, keyframe display/edit/undo, and one-key clip handling. No actual desktop visual review, native packaged run, Avastar bind-pose qualification, rigged DAE round trip, BVH/`.anim` export, or viewer/grid test was performed. No build, package, workflow, installer, release or push was initiated.

## Universal Import fidelity corrections - 2026-12-18

- Focused source tests: 55 passed, including Zstandard-compressed Blender fixtures. Coverage includes original-source attachment metadata, `.nexus` save/reopen and import-budget rollback, colliding-ID rejection without scene mutation; `.blend` packed-image map extraction; Blender mesh/rig fixtures; Maya multi-UV/material/texture import; OBJ per-face material/image preservation; 3DS mesh-matrix/material/image preservation; glTF material/image data; DAE texture/material paths; STL geometry; and Universal Import dispatch.
- Historical source-only report: a prior Ruth2 import claim of bound/deformed weights was based on an unsafe inferred mapping. Current reinspection invalidated it. The current importer leaves Ruth2 meshes unbound because their group-index ownership cannot be verified; see the current results above.
- The pinned `manifold3d==3.5.5` and `zstandard==0.26.0` test dependencies were installed into a disposable venv under the system temp directory. The full `tests.standalone.test_foundation` suite passed: 236 tests, 36 skipped. `python -m compileall -q nexus_studio tests/standalone/test_foundation.py` and `git diff --check` passed. This is source-level/offscreen validation; no executable, packaged runtime, or GUI was built or launched. It does not establish full Blender/Avastar or standalone format parity.
- Original-file preservation is limited to supported dispatcher imports of files no larger than 512 MiB and the current 512 MiB combined in-memory asset budget. The source read itself is not cooperatively cancellable. Opaque preservation is not functional import support for the stored data.
- A first full-suite run without the missing packages had six Boolean errors and one dependency-masked rig assertion failure. Running with the pinned dependencies exposed that the assertion was stale: multi-mesh rigs intentionally allow a missing legacy singular binding alias. The regression now checks that a conflicting alias is rejected. The final full suite above passes.

## Standalone skeleton, skin binding and translation pose foundation - 2026-12-17

- Added Nexus-owned skeleton/bone hierarchy and optional per-object skin binding data to scene schema 1. Existing projects without rig data remain readable. Supports one mesh per skeleton, up to 256 bones, up to four normalized influences per vertex, bind/rest geometry, selected-vertex weight assignment, translation-only posing with inherited parent translations, and safe unbind that preserves posed geometry.
- Motion tab wiring creates a root skeleton, adds child bones, binds/unbinds the active mesh, assigns weights to selected vertices, and applies bone translation through validated, undoable operations. Protected rigs/meshes reject edits. Invalid hierarchy, missing bone, malformed weights, inconsistent binding, failed transaction rollback, and asset-bearing `.nexus` save/reopen are covered.
- Focused rigging/model/UI tests: 8 passed. Full isolated PySide6 suite: 248 tests passed, 0 failures. `compileall` and `git diff --check` passed. One expected OpenGL test emits a diagnostic while validating CPU fallback; suite result remained OK.
- Source/offscreen validation only. No graphical visual review, new executable, package, build, workflow, or release was performed. Rotation/scale deformation, bone viewport display, animation timeline/keyframes, production skinning, rigged interchange, and avatar/clothing workflows remain incomplete.

## UV editor gizmos and material selection - 2026-12-17

- Added direct UV polygon picking with Shift-add/remove, Select All and Clear controls. Select, Move, Rotate and Scale operate in the UV Editor. Move supports free, U-axis and V-axis drags; rotation and uniform scaling use the selected UV bounds center. Transform previews are temporary and a completed drag commits through `transform_uv_faces` as one undoable operation.
- UV island selection and packing now use UV-editor selection first, retaining the existing viewport face-selection path when no UV polygons have been selected.
- The material picker displays a diffuse swatch, adds Select Objects/Faces Using Material commands, and retains the chosen material when the active object uses it on faces.
- Focused offscreen Qt tests cover selecting and moving UV polygons, rotation, scaling, undo for each, Select All/Clear, and selecting scene objects/faces by material. Full isolated suite: 240 passed, 0 failures. `compileall` passed. No build or GUI visual review was performed.

## Top-toolbar Display, disk texture preview and Live Mesh bridge - 2026-12-17

- Moved all viewport display actions into the persistent top toolbar Display dropdown: Show Grid, Show Selection Overlays, Hide Selected Objects, Isolate Selected Objects and Unhide All Objects. Grid and overlay checks follow the active viewport; the redundant Display command tab is removed.
- Diffuse images selected from disk remain embedded in the project asset store and are now visibly sampled in the CPU fallback on UV-mapped faces. Regression coverage renders a controlled texture into an offscreen image and verifies UV corner mapping; another test assigns a temporary local PNG and verifies both embedded bytes and viewport texture preparation. Software preview is intentionally limited to 16-megapixel images and 50,000 textured triangles per frame. OpenGL remains preferred for high-poly work. Bump, normal, specular and alpha are not shaded by either path.
- Live Mesh uses the Aurora Viewer?s built-in authenticated localhost receiver; Nexus does not require a Blender add-on. All 9 targeted LiveMeshSnapshotTests pass against local/synthetic receiver paths. The actual Viewer process was open, but its configured port 17655 had no listener, and the Windows UI bridge was unavailable; actual Viewer receipt and visible preview remain unverified. No grid connection or upload was attempted.
- The isolated PySide6 suite passed: 238 tests, 0 failures. `compileall` and `git diff --check` passed. This records source/offscreen validation only; the new executable had not yet been built or visually checked at this point.
- Built a fresh one-folder Windows test executable from source commit `4ffb32272700340fee4cd200748e9abd8b4c1222`: `Test Builds/Aurora-Nexus-Standalone-Test-Build-20261217-DisplayTexturesLiveMesh/NexusStudio/NexusStudio.exe` (6,026,294 bytes; SHA-256 `1FF29ED10EEAB8E2CF1286F6E6C3765517BCC478CF43C3AEC3595B230F044832`). The executable has not been launched or visually reviewed. It is available for Nikki's interactive test; no installer, archive ZIP, workflow, or release was created.

## UV-free creation, UV projection selector, toolbar shading and Live Mesh target controls - 2026-12-17

- Verified fresh box, sphere, cylinder, cone, plane, torus, capsule, cloth, editable line and 3D text meshes contain no UV channel. Imported UV layers remain unchanged. Added operation coverage for Planar, Box, Cylindrical and Spherical map creation and named-channel activation.
- Offscreen UI coverage verifies shading is hosted by the top Quick Access toolbar, absent from Display, and that the Live Mesh grid/session label and Viewer port persist in preferences. The Viewer target grid remains controlled by its active login; Nexus does not send any grid identity or direct grid traffic.
- Full isolated suite: 235 passed, 0 failures. `python -m compileall -q nexus_studio tests/standalone` and `git diff --check` passed.
- Generated the one-folder standalone test executable from source commit `f7254443b3a6f5dbaa2ccc54bd2bc6f04fb8b758` using the existing isolated Python 3.11 build environment and `build_files/standalone/build-standalone.ps1`. Output: `Test Builds/Aurora-Nexus-Standalone-Test-Build-20261217-UVLiveMesh/NexusStudio/NexusStudio.exe` (6,021,482 bytes; SHA-256 `B57EFC4E60313F3A724F97C7FC3F4577741A7C7DC1A7C3089F0A42B16D38B278`). The executable was not launched; graphical behavior and Viewer interoperability remain unverified. No installer, archive package, Actions run, or release was created.

## Viewport selection, default layout, UV creation and GPU diagnostics - 2026-12-17

- Added offscreen coverage for marquee selection of all vertices, edges and faces, Alice default tabification, menu hover styling, and actionable OpenGL fallback diagnostics.
- Added coverage that built-in mesh, line and cloth creation has valid default UV maps, and that generated 3D text receives UVs which survive the validated custom-mesh operation.
- Full isolated PySide6 suite: 233 tests passed. `python -m compileall -q nexus_studio tests/standalone` and `git diff --check` passed.
- A hidden-window source check on this PC initialized all four OpenGL viewport contexts on the RTX 5050 Laptop GPU. It did not reproduce the user's fallback screenshot and is not a packaged GUI visual check. No new executable or package was generated. Seam-aware UV unwrap remains unimplemented.


## Single Quick Access toolbar - 2026-12-17

- Removed the vertical modeling toolbar and moved Frame Selected and Frame All to the existing horizontal top toolbar.
- An offscreen shell-wiring regression verifies the top toolbar contains the retained tools and that it is the only registered toolbar.
- Two focused offscreen shell/session tests passed. The full isolated PySide6 suite passed: 229 tests, 0 failures. `python -m compileall -q nexus_studio tests/standalone` and `git diff --check` passed.
- A fresh Windows one-folder test build was generated under `Test Builds/Aurora-Nexus-Standalone-Test-Build-20261217-SingleToolbar`, from source revision `555d24df7ff55a15a93d76c0510583bfd5f19231`. Its executable was not launched, so visual GUI review remains pending. The oldest prior build was moved outside the repository to preserve the three-build limit.


## Alice billing consent and connected-panel space - 2026-12-17

- The standalone Alice panel no longer shows the separately billed API checkbox. The setting is available in Preferences > Alice & AI and defaults off; after enabling it, each separately billed request still presents a confirmation, and Cancel prevents dispatch.
- When the selected workspace provider is connected, the introductory connection status and sign-in explanation hide while the provider selector retains the connected state.
- Four focused offscreen Alice and Preferences UI regressions passed, covering the hidden connected-state introduction, disconnected-state explanation, Preferences placement, preference gating, per-request cancel, and explicit confirmation dispatch.
- The full isolated PySide6 suite passed: 229 tests, 0 failures. `python -m compileall -q nexus_studio tests/standalone` and `git diff --check` passed.
- A fresh Windows one-folder test build was generated at `Test Builds/Aurora-Nexus-Standalone-Test-Build-20261217-AlicePreferences`, with source revision `7fb1b36169273ca5c1b4a51fa28ebc344a141732`. The executable was not launched; Nikki's GUI review remains pending. No provider request, credential action, installer, workflow or release was run.


## Standalone ChatGPT workspace sign-in migration and Alice provider - 2026-12-17

- Nine offline authentication tests cover callback state and client validation, browser cancellation, declined authorization, token exchange/plan scopes, identity state, refresh preservation, account selection, sign-out, and provider failure without API fallback. All network, browser and identity dependencies are test doubles.
- Seven service tests cover provider selection/status, fake sign-in/out state, disconnected no-send behavior, explicit per-request API consent, token redaction, provider cancellation, action allowlisting, approval, generation conflicts, and one-step undo. Offscreen Qt tests cover visible ChatGPT account settings while disconnected, prevented send without authorization, and a fake-provider approved undoable action.
- The focused auth/service/UI run passed 19 tests. `python -m compileall -q nexus_studio tests/standalone` passed, and the full isolated PySide6 suite passed: 227 tests, 0 failures. `git diff --check` passed.
- No real credential, browser sign-in, inference request, account action, or network call was made. No visual desktop review, build, package, installer, workflow or release was performed. Standalone Windows interactive sign-in remains unverified; Nikki's legacy Blender-based workspace authorization and plan inference are already confirmed.

## Standalone classic material maps - 2026-12-17

- Focused tests passed for all five map roles in `.nexus` save/reopen with embedded payloads; assignment, replacement and removal through UI operations; undo/redo restoration; malformed/missing image rejection without scene changes; raw normal-map inspection behind UVs; and GPU mesh batch generation using diffuse only.
- Existing OBJ/MTL round-trip coverage verifies diffuse, bump, normal, specular and alpha mappings and image sidecars. Existing COLLADA coverage verifies diffuse sidecar import/export and rejection of a missing diffuse asset; COLLADA non-diffuse map transfer is not implemented or claimed.
- `python -m compileall -q nexus_studio tests/standalone` passed. `git diff --check` passed.
- Full isolated PySide6 suite: 208 tests, 0 failures. Visual desktop inspection was attempted but the Windows Computer Use bridge could not connect; visual status is pending. No current executable was used, and no build, package, installer, workflow, release or external viewer/grid operation was started.

## Wavefront OBJ materials and texture sidecars - 2026-12-17

- `python -m compileall -q nexus_studio tests/standalone` passed.
- Focused tests passed for per-face material round-trip, diffuse/bump/normal/specular/alpha MTL mappings, names with spaces, and rollback when cancellation occurs during output-set publication.
- An offscreen UI-worker test confirmed the Export OBJ action publishes the OBJ, companion MTL and embedded texture sidecar.
- The full isolated PySide6 suite passed: 204 tests, 0 failures. No packaged executable or visual desktop review was performed; external OBJ/MTL consumer compatibility is not certified.


## Cooperative model interchange cancellation - 2026-12-17

- `python -m compileall -q nexus_studio tests/standalone` passed.
- Seven focused regressions passed for cancellation during high-poly DAE parsing/export, OBJ record parsing/export, binary STL parsing/export, partial temporary-file cleanup, existing destination preservation, and normal OBJ completion.
- The stale-project UI regression confirms opening a new project sets the active import's cancellation event, discards its result, and preserves assets from the newly active project.
- The broader offscreen PySide6 suite passed: 201 tests, 0 failures. Existing UI coverage also verifies stale project imports are discarded while the new project's assets remain intact, and export publication failure/cancellation restores prior output files.
- Cancellation is cooperative for DAE/OBJ/STL; other import formats and export validation/modifier evaluation remain non-cooperative. No packaged executable, installer, build workflow, release, live grid action, or visual GUI check was performed.


## Standalone preferences, recovery and staged interchange - 2026-12-17

- `py_compile` passed for the new preferences/recovery/diagnostics services, operation engine, standalone desktop shell, and regression suite.
- Focused offscreen Qt tests passed for Preferences migration and Apply, automatic recovery restore of an unsaved project, import staging and one-step undo, discarding an import after the active project changes, staged OBJ export, snapshot retention including the aggregate storage cap, and local rotating diagnostics.
- The complete isolated PySide6 suite passed: 193 tests, 0 failures.
- No packaged executable, installer, workflow, release, live grid action, or visual GUI check was performed for this increment.


## File actions, recent projects, and About - 2026-12-17

- Python bytecode compilation passed for `nexus_studio/qt_app.py` and `tests/standalone/test_foundation.py`.
- Offscreen Qt regressions passed for File shortcuts, deduplicated recent-project persistence, dialog folder selection, missing-project removal, `.nexus` save/open through the existing confirmation path, and About contents/copy action.
- The full isolated PySide6 suite passed: 179 tests, 0 failures.
- The Windows one-folder packaging script was updated to stage README, standalone guide, and license documents. It was not executed; no build or package was created.
- No interactive GUI visual check was performed. No standalone release version is assigned, and the prepared package build metadata has not been exercised. Persistent diagnostic logs remain unimplemented; About does not present the upstream engine version as Nexus's.

## Resizable command panel and session persistence — 2026-12-17

- `py_compile` passed for the modified desktop application and tests.
- Offscreen Qt regression verified a 760×700 window, a user-adjusted command dock width, active command tab, transform tool, display units, viewport count, and saved camera distance restore in a second application instance.
- The test now supplies isolated INI settings so it does not overwrite the user's application preferences.
- The full isolated PySide6 suite passed: 174 tests, 0 failures.
- A fresh one-folder executable was built at `C:\src\Aurora-Nexus-Standalone-Test-Build-20261217-PanelResizeFinal\NexusStudio\NexusStudio.exe`.
- The executable has not been launched for GUI review; visual panel resizing and preference restoration on the packaged build remain for Nikki to inspect.

## Interactive viewport transform gizmos — 2026-12-17

- `py_compile` passed for the viewport UI, renderer helpers, and regression tests.
- The complete isolated PySide6 source suite passed: 173 tests, 0 failures.
- Offscreen UI regression verified gizmo data, live multi-object Move preview and one-step undo, plus single-object Move/Rotate/Scale commits through the validated operation engine, including a 270-degree rotation drag.
- A fresh one-folder test executable was generated at `C:\src\Aurora-Nexus-Standalone-Test-Build-20261217-ModelingTools\NexusStudio\NexusStudio.exe` using the repository standalone build script. It has not yet been launched.
- Visual desktop interaction, pointer feel, and high-poly drag performance remain unverified; the executable's GUI acceptance remains for Nikki's next test.

## Selective edge bevel — 2026-12-17

- Python syntax compilation passed for the mesh operation, scene wrapper, operation registry, Qt UI, and regression tests.
- The full isolated PySide6 suite passed: 172 tests, no skips.
- Regression checks verify one- and two-edge bevels, multi-segment output, manifold winding, UV and face-material retention, selected output edges, undo/rollback, unsafe mesh rejection, and box/sphere/cylinder/cone/capsule input.
- A fresh standalone one-folder test executable was built. It has not been launched for interactive/visual inspection.

## Catmull-Clark modifier — 2026-12-17

- Changed modules passed `py_compile`; the isolated PySide6 suite passed all 168 tests with no skips.
- New checks verify cube output counts, preserved UV maps and face material IDs, serialized modifier settings, undo, rejection of non-manifold topology, and the maximum-level guard.
- The GUI wiring check confirms Subdivision is available in the Modify modifier selector. No interactive visual review or executable build has been performed for this increment yet.

## Cloth simulation and fabric presets — 2026-12-17

- `py_compile` passed for the changed scene, operation, UI, and regression-test modules.
- The isolated PySide6 suite passed: 166 tests, no skips. New coverage exercises cloth-sheet creation and persisted settings, pin preservation, simulated vertex movement, undo restoration, unsafe resolution rejection, and embedded fabric texture assignment from the desktop UI.
- Cloth draping is a bounded one-shot CPU mass-spring bake, not real-time timeline simulation. The UI accepts up to 240 steps; the operation engine caps at 600 steps and 2,500 vertices. Wind, self-collision, and collision objects are not implemented.
- GUI source wiring was exercised offscreen. No interactive desktop visual inspection has been performed.

## Scene object context menus and UV / Materials panel — 2026-12-17

- `python -m compileall -q nexus_studio` passed in the isolated UI environment.
- `QT_QPA_PLATFORM=offscreen PYTHONPATH=. C:\src\.nexus-studio-ui-test-env\Scripts\python.exe tests/standalone/test_foundation.py` passed: 159 tests.
- Qt wiring checks instantiate the shell, verify the UV / Materials tab and scene context menu actions, and enter polygon editing mode. The model operation test verifies active UV-map switching, validation, and undo.
- No GUI, packaged executable, build workflow, installer, or release was launched or created. Visual review and Nikki's user interaction test remain pending.

## Viewport selection and visibility source changes — 2026-12-17

- Source inspection only; no test suite or GUI run was performed for this increment.
- Added marquee selection, Shift-toggle object selection, view-plane Move handle and snapping, Frame Selected, hide/isolate/reveal, hidden-state serialization, hidden-object render/pick exclusion, and quad-based edge-loop selection.
- The Move handle commits the transform on release; it does not update the mesh preview during the drag. This behavior and the Scene Explorer visibility controls need graphical review after a future rebuild.

## Live Mesh protocol-boundary and hierarchy checks — 2026-12-17

- `python -m py_compile nexus_studio/live_mesh.py tests/standalone/test_foundation.py` passed.
- `python -m unittest tests.standalone.test_foundation.LiveMeshSnapshotTests -q` passed: 8 tests.
- `python -m unittest tests.standalone.test_foundation -q` passed: 157 tests, 11 optional Qt/Manifold3D skips.
- `C:\src\.nexus-studio-ui-test-env\Scripts\python.exe -m unittest tests.standalone.test_foundation -q` passed: all 157 tests, no skips.
- Added coverage for ancestor transform baking, flattening nested selected parts to the selected root, parent-inherited reflections, and rejection of offsets above the Northern Lights Viewer’s 65,536 m protocol bound. Transformed vertex values outside float32 range now fail with an actionable error.
- These are source tests and a synthetic local receiver fixture. No PySide6 GUI, actual Viewer session, grid operation, package, or build was run.

## COLLADA material binding and assembly export checks — 2026-12-17

- `python -m unittest tests.standalone.test_foundation.ColladaImportTests -q` passed: 12 tests.
- `python -m py_compile nexus_studio/collada_export.py tests/standalone/test_foundation.py` passed.
- Export now emits standard `bind_vertex_input` links from the `UVSET0` material semantic to `TEXCOORD` set 0, including per-face material groups. A textured material without an active UV map is rejected rather than exported as an unmapped texture.
- Parented objects are now exported with their complete world transforms baked into geometry. Mirrored hierarchy transforms reverse face winding while retaining corner-to-UV associations.
- Tests parse generated XML and check material/UV bindings, different diffuse images per face, missing-UV rejection, transformed assembly positions, and mirrored face/UV order. Fixture-level XSD validation passed; viewer/grid upload remains untested.
- Generated both mirrored textured and two-material/two-image DAE fixtures and validated them against Khronos's official COLLADA 1.4.1 XSD using the Windows .NET XML schema validator. This exposed missing required `created` and `modified` asset metadata and invalid free-form values in NCName `name` attributes; the exporter now emits timestamps and safe NCName values while retaining original human-readable object/material names in an Nexus extra that Nexus's importer restores.
- The actual NLG Viewer parser and OpenSim upload/grid behavior have not been runtime-tested.

## Copperwind package import and texture round-trip — 2026-12-17

- Inventoried the local Copperwind collection: 510 DAE files, 4.646 GiB total. The first bounded corpus pass imported all 218 files at or below 1 MiB with no parser failures: 343 objects, 680,316 vertices and 607,904 faces. Across those repeated/archived files the importer read 754 diffuse image instances totaling 2,930,515,372 bytes.
- Three source files reference texture paths whose image files are actually missing. The importer reported these instead of silently fabricating or substituting images.
- Added bounded package-relative texture resolution for DAE files stored under `models/`, restricted to conventional sibling asset folders; callers may provide an explicit package root. Paths escaping the chosen package and remote references remain rejected.
- Imported the real `Flower_Crescent_Left_01_low_lod.dae` package asset with six images (23,235,948 bytes), then exported and re-imported it. The round-trip retained 7,328 faces and all six image payload sizes.
- This corpus excludes the larger files because they were previously profiled separately; only import parsing was exercised here. No GUI frame-rate test, Viewer upload, grid operation, build, or package was run.

## Blender-free text modeling and display units — 2026-12-16

- The standalone source suite passed: `compileall` completed and `unittest discover -s tests/standalone` ran 78 tests successfully.
- In an isolated PySide6 offscreen session, loaded `C:\Windows\Fonts\arial.ttf`, created editable 3D mesh for “Nexus Studio” (2,310 vertices, 3,437 faces), validated the scene and closed edge topology for `O`, `A`, `Nexus`, and `Nexus Studio`, and confirmed text height converts between centimeters and inches and back. The original saved display-unit preference was restored after the check.
- Added operation tests for custom mesh creation, geometry-result reporting, undo/redo, and rollback when invalid geometry is submitted. No complete GUI test, installer/build, package, or Actions workflow was run. This does not certify broad font compatibility or a first user test build.

- Native validation [run 49717455847](https://github.com/badwolf5213/Nexus-Studio/actions/runs/49717455847): exact pinned Windows LFS retrieval/integrity, toolchain setup, and CMake configuration passed. The method-level trace showed `add_enum()` and SDNA setup succeeded, then `items()` raised an access violation. Root cause: fixed-size enum arrays supplied as `Span` included a null-identifier C terminator, while the Span builder iterates all entries and dereferences every identifier. Removed the invalid sentinels from `command_tabs` and `editor_modes`. This fix has not yet been compiled; one follow-up native validation run is authorized. No runtime tests or package were produced by #11.

## Authorized native compilation — runs 49691157112 and 49698776230

- Run [49711931375](https://github.com/badwolf5213/Nexus-Studio/actions/runs/49711931375) passed pinned Release LFS retrieval and integrity, runner/toolchain setup and CMake configuration; `makesrna.exe` built and started. The preflight's DNA directory lacked a trailing separator, so Blender's `parse_dna_headers` concatenated the directory with `DNA_ID.h` and failed. The preflight now appends `DirectorySeparatorChar` and checks the required header. This run did not compile the application or stage/test a runtime.
- Run [49713754261](https://github.com/badwolf5213/Nexus-Studio/actions/runs/49713754261) passed the corrected DNA input, fully defined RNA through `rna_sequencer.cc`, then raised an access violation while processing `rna_space.cc`. The native engine and runtime tests did not run. Added opt-in per-step trace markers to the custom Nexus Space RNA registration to isolate the failing property/registration operation on the next attempt.
- Run #8 used the standard `windows-2022` hosted runner and no paid runner: 8 GiB physical memory, 71.1 GiB free on D: before LFS, and 68.39 GiB after LFS cache cleanup. Dependency retrieval, toolchain and configuration succeeded; no paid runner or additional compute was used.

- Run [49691157112](https://github.com/badwolf5213/Nexus-Studio/actions/runs/49691157112) retrieved and integrity-checked the exact pinned Release LFS libraries, passed runner/toolchain/CMake configuration, then failed on unsupported `add_boolean` builder calls. The calls were corrected to `add_bool` in commits `02edbddc` and `3a43b9d2`.
- Run [49698776230](https://github.com/badwolf5213/Nexus-Studio/actions/runs/49698776230) passed the same gates and compiled `makesrna.exe`, but RNA source generation crashed with Windows `Access violation` at `rna_ID_gen.cc.rule` (MSB8066). Compilation later failed; runtime staging and smoke/interface tests were skipped.
- Run [49709509711](https://github.com/badwolf5213/Nexus-Studio/actions/runs/49709509711) built `makesrna.exe` in the new early preflight, then the standalone execution exited `0xc0000135` (missing required DLL) before entering the generator. The workflow's direct invocation lacked the DLL search PATH supplied by CMake's Windows `PLATFORM_ENV_BUILD`; the next source correction mirrors that PATH and retains per-stage tracing. This run does not verify RNA generation or full compilation.
- Runner facts: standard Windows Server 2022 (`windows-2022`), 8 GiB RAM, 71.1 GiB free before dependency retrieval and 68.39 GiB afterward; no larger runner or paid compute was used. The 704-object / 2.21-GiB Release LFS set passed `git lfs fsck` from the official Blender mirror at unchanged pin `877c39f494ea17402a1d9ce8cc078bddb754cc74`.
- Added opt-in `makesrna` stage tracing and an early native RNA generator preflight. The DLL search path and DNA directory argument have both been corrected from observed run failures. The remaining `rna_space.cc` access violation is under targeted source diagnosis with additional trace markers. `git diff --check` passed. Do not mark native compilation or runtime validation passed yet.
- No runtime launch, GUI verification, application package, installer or release has occurred.


## Native Windows build infrastructure source review — 2026-12-15

- VSCodium GitHub Actions extension 0.34.0 recognized `.github/workflows/nexus-native-validation.yml` as a workflow and showed no Problems. The GitHub Actions sidebar recognized the repository and workflow listing.
- Static review confirmed `git submodule sync` would overwrite the selected mirror URL; workflow ordering is corrected.
- Pinned LFS inventory: 1,260 objects / 6.97 GiB total; Release filter selects 704 objects / 2.211 GiB and excludes 556 debug/symbol objects. The calculated transfer floor is 4.551 GiB (object store + hydrated files + largest 0.129-GiB object in flight). CMake is restricted to Release and the LFS cache is removed only after integrity checking.
- Local `git lfs fsck` reports absent cache objects. No remote unavailability is asserted; official endpoints previously returned HTTP 502, and retries were not executed.
- Repository Settings shows no self-hosted runners. No native compile, GitHub Actions run, runtime check or GUI validation was started. Full compile/stage peak disk and elapsed time remain unmeasured.

## Native interface completion source checks — 2026-12-15

- `python -m py_compile` passed for `space_nexus_modeling.py`, `space_nexus_ai.py` and `nexus_interface_native_test.py`.
- `git diff --check` passed after removing an extra EOF blank line.
- Rechecked the local toolchain: `cl`, CMake, Ninja, MSBuild, `vswhere` and the Windows SDK include root are absent; `python --version` is 3.11.9. `dotnet.exe` is present but reports no installed SDK. `git lfs fsck` confirms missing pinned LLVM/debug objects; no dependency retrieval was attempted.
- Manually reviewed the manually dispatched workflow, Windows storage guard, official LFS endpoint/retry path, CMake stage flow and runtime staging helper. No YAML parser was installed, so YAML parser validation was not performed.
- Prepared native regression assertions for the new DNA/RNA scroll flag, collapse boundary selection, bounded dispatcher rejection and valid operation, operator registration, and temporary-project save/reopen of native editor/workspace state. **These tests have not been executed.**
- No C++ compilation, native runtime start, visual interface test, keyboard test, save/reopen runtime test, workflow dispatch, package, installer or release occurred. Runtime and visual status remain **Verification deferred**.

## Native interface implementation source review — 2026-12-15

- Read `NEXUS_MODELING_INTERFACE.md` and `ALPHA_BUILD_HOWTO.md`.
- Confirmed `HEAD` was the requested `fe85756b7fa84eda94cc4003882411d80235ffdf` on `main`, tracking `origin/main`; existing unrelated `lib/macos_arm64` submodule modification was preserved.
- Verified Windows library submodule `lib/windows_x64` is at its expected pinned SHA. `git lfs fsck` reports absent objects; no LFS download was attempted.
- Added source changes for native operator context dispatch, active viewport targeting, Scene Explorer collapse/reopen, Alice scroll requests, and submit-on-Enter multiline text boxes. Added native runtime check and manual workflow source; no execution results are claimed.
- Python syntax compilation passed for the edited Nexus modules, startup hook, and native smoke/interface checks. All eight PowerShell workflow blocks plus the runtime-integration helper parsed. `git diff --check` passed. Manual source inspection confirmed the native workflow only exposes `workflow_dispatch` and contains no packaging, release or artifact-upload action; a YAML parser is not installed in the host environment.
- C++ compilation, native dependency retrieval, Blender runtime, editor/layout, save/reopen, keyboard, provider and visual validation remain deferred.
- No workflow was dispatched. No Alpha package, installer, release or native build was generated.

## Native interface second pass

Source review confirmed editor type, DNA/RNA state, native registration/CMake target, panel-only window region and Python workspace wiring. Python source compilation and `git diff --check` passed. No C++ compile was run because the Windows C++ toolchain is absent and required pinned LFS objects are missing. No Blender runtime or graphical inspection was available. Therefore native editor rendering, horizontal tab interaction, independent area initialization, Alice operation behavior and visual acceptance are **not verified**. No Actions workflow, package, installer or release was started.
Baseline: portable upstream Blender 5.0.1 and 5.3.0 module tests, Windows and Linux, six COLLADA schema fixtures passed per repo. Baseline preview installation smoke tests passed (run 49431466693). Actual custom 5.4 application compilation and live viewer upload not certified.

New Studio module: test suite added for nine primitives, UVs, exact box dimensions, tube topology, ten modifier equivalents, profile persistence, five selection operations. No pass claimed until job logs confirm execution. GUI interaction, layout and tooltips not verified by headless tests.

Milestone 1 CI 49433161649: both Windows and Linux passed. Nine primitives, UVs, exact box dimensions, manifold tube, ten modifiers, persistent profile, five selections and legacy exporter regression verified. Six generated DAEs passed COLLADA schema on Linux.
Milestone 2: preflight tests added, pending CI. Workspace duplication and GUI controls require interactive verification.

Milestone 2 run https://github.com/badwolf5213/blender/actions/runs/49433465683: both operating systems passed preflight scope, clean cube, intentional open boundary warning, missing UV/singular transform rejection, JSON report, object selection, scene vertex preservation, all milestone 1 and previous exporter regression tests. Linux validated six DAE fixtures. No GUI or in-world tests claimed.

Nexus identity and local Alice preferences regression checks added; awaiting actual CI.

### Nexus Studio branding baseline
Run 49436371903: Windows and Linux module smoke tests passed, including Nexus identity, Alice label and local profile persistence, prior model/preflight/export tests; Linux six DAE schema fixtures passed. Run 49436477098 also succeeded. Run 49436477245 artwork render and native Windows launcher compilation succeeded; launcher smoke test passed but launcher-specific configuration/theme/compatibility test returned nonzero. No installer was published. Diagnostic run 49436710088 was started with child-process log capture; do not mark this test as passed until logs confirm.

Diagnostic run 49436710088 confirmed the launcher configuration path is isolated under AppData/Roaming/Aurora Systems/Nexus Studio/5.3. The 5.3 preset loader requires ThemeStyle in addition to Theme; 5.4 requires only Theme. Added empty ThemeStyle to preserve default font style while satisfying the 5.3 parser; awaiting rerun.

Alice direct actions tests added; pending CI. Prior Nexus 1.0.0 release 49436893251 successfully published after launcher, install and uninstall tests.

1.0.1 smoke run 49438756696 and package run 49438756673 passed. 1.0.2 tests added for credential vault save/read/delete round trip and vault-over-environment precedence; no live API calls or actual interactive installer UI automation.

1.0.3 tests cover completed SSE, truncated/failed response rejection, no manual API fallback, local project and account isolation, DPAPI round trip, and packaged signed ID-token validation with wrong audience/nonce rejection. No live sign-in or purchased inference in CI. Results pending.

1.0.4 added mocked GitHub endpoint, repository scope, token type, credential filter, project-link identity and native operator tests. CI pending.

## Development update · 2026-12-14

Blender 4.3.2 Linux, factory startup with repository modules registered. nexus_alice_actions_test.py, nexus_github_test.py and nexus_alice_chatgpt_test.py passed. Real mesh, UV, recovery file contents, injected rollback, memory persistence and opt-in request checks passed. Stale selection rejection is expected. Simulated provider and branch responses. Windows DPAPI checks skipped on Linux. No live authorization, inference, interactive undo or Windows GUI verification. No workflow results returned for the hold commit or its three predecessors.

## Development update · 2026-12-15

Materials / UV milestone: Python syntax compilation passed for space_nexus_studio.py. Blender runtime registration, edit-mode UV projection and material rendering remain unverified.

## Phase 2 update · 2026-12-15

Phase 2 Module Manager: Python syntax compilation completed for registry and integrated UI modules. No Blender runtime or interactive preference testing performed yet.

## Phase 2 update

Testing deferred per Nikki. No Blender runtime or UI tests have been run for Module Manager or Recovery Manager. Prior Python syntax-only checks predate Recovery Manager changes.

## Expansion 03 progress

No tests run for Asset Library, Recovery Manager or Module Manager, per Nikki request to defer testing until implementation work is complete.

## Phase 2 implementation progress

Per Nikki, no testing has started for current Phase 2 modules. Blender API compatibility and interactive behavior remain unverified.

## Expansion 10 progress

No tests run for Phase 2 modules. Performance calculations are unverified in Blender runtime.

## Expansion 09 progress

Testing remains deferred until roadmap implementation is complete. Archive handling has not been runtime tested.

## Phase 2 implementation progress

Testing remains deferred by Nikki until roadmap feature additions are complete. New architecture and texture map behavior is unverified.

## Local provider progress

Testing is still deferred. Local endpoint connection, response compatibility and privacy isolation are not runtime verified.

## GitHub asset progress

Testing remains deferred. GitHub download behavior has not been exercised against mock or live endpoints.

## Migration progress

Migration importer behavior remains untested pending the requested consolidated test phase.

## Update Manager progress

Update discovery is untested. No live release query was performed.

## Recovery component progress

Testing remains deferred. Component append and datablock dependencies are not runtime verified.

## Asset library progress

Library metadata persistence is untested.

## Local provider credential progress

Windows Credential Manager write/read/delete and model discovery are untested.

## Git LFS progress

Git LFS pointer parsing, batch endpoint, URL allowlist and object integrity remain untested pending the consolidated phase.

## Architecture component progress

Architecture generator mesh orientation, dimensions, intersections and OpenSim export remain untested.

## Recovery comparison progress

Snapshot comparison untested.

## Project context transfer progress

Context export/import remains untested pending the requested test phase.

## Classic materials package progress

Classic materials package workflow is untested. Testing remains deferred until feature additions are complete.

## Height map conversion progress

Height conversion and package interoperability remain untested.

## Texture adjustment progress

Color adjustment node graph behavior is untested pending consolidated verification.

## Offset preview progress

Image offset behavior remains untested.

## Asset import safety progress

Asset append/link behavior remains untested.

## Asset thumbnail progress

Thumbnail behavior is untested.

## Recent asset view progress

Asset metadata and recent-view behavior remain untested.

## Door and window progress

Door pivot transforms and architecture geometry remain untested.

## Classic map UV progress

UV mapping in classic map graphs is untested.

## Alice reference image progress

Image payload formatting and provider vision compatibility are untested.

## Component protection progress

Protection flag behavior and UI are untested.

## Architecture assembly progress

Assembly grouping and world-transform preservation are untested.

## Collection protection progress

Collection-wide protection scope is untested.

## Local connection check progress

Local endpoint connection test UI is untested. No Rain service was contacted.

## GitHub Asset Library integration progress

GitHub Asset Library registration is untested.
# Alpha 1.0.8 Test 3 correction source pass · 2026-12-15

- **Source changes only.** No Blender runtime was available in the standard path checked; no test script, preview workflow, installer, package, or native build was executed.
- Python AST parsing passed for 13 changed Python files. Source integration assertions passed for Alice send/settings registration, identity version, import recovery routing, preview bundler integration and statusbar branding. `git diff --check` passed; only line-ending normalization notices were emitted.
- Added deferred runtime regression coverage for session chat/modeling operators, default/unsaved import recovery, a UV-mapped manifold capsule, and the delegated-access denial explanation. These have not been run and are not claimed as passed.
- Nikki must visually inspect the Alice sidebar, persistent Modeling menu, startup workspace, recovery message and branding in the eventual 1.0.8 preview. No visual or interactive validation is claimed.

## Alpha 1.0.8 interface reconstruction second pass · 2026-12-15

- Source now creates four independent View3D areas in Modeling, uses Layout as the single-view workspace, converts the right Properties area to the Nexus command host, and retains the Outliner as Scene Explorer. Horizontal command controls and the Alice conversation are drawn in the converted area.
- Topbar switching/maximize/restore controls and per-viewport maximize controls are added to the runtime overlay. The command area still uses Blender's View3D UI region and single vertical Command strip; a native editor type was not added.
- Source changes rename Info Log/File View captions in C++ and update the launcher to brand every top-level engine window and icon. Existing Alpha executables do not include these changes.
- Python AST syntax passed for the changed Python integration files. Workspace/operator/registration/branding source assertions and an in-memory preview-topbar insertion check passed. `git diff --check` passed with only line-ending normalization notices. The successful preview workflow remains unchanged.
- No runtime, GUI or visual tests were run. No Blender runtime was available in the checked locations. Native compilation, preview packaging and installer work remain prohibited for this pass.

## Standalone modeling source pass — 2026-12-16

- The isolated Python 3.11 environment passed all **126** standalone tests, including five Manifold3D Boolean tests, Qt UV diffuse-preview coverage, multi-segment bevel, and compressed undo history. The system interpreter also passed 126 tests and skipped seven cases that require optional Manifold3D or Qt dependencies.
- Focused bevel checks passed for one and three segments, closed edge incidence on five built-in convex primitives, UV coverage, curved intermediate points, torus rejection, invalid segment values, and undo. Compressed undo/redo, snapshot size reduction, and rollback after a simulated compression failure also passed. A local 20,000-triangle operation sample retained 0.60 MiB of compressed before/after history versus 2.38 MiB of uncompressed JSON; one 0.29-second sample is not a performance guarantee. Two offscreen Qt tests verified diffuse image decode/cache, missing asset handling, rendered canvas pixels, and preview toggle. `compileall` and `git diff --check` passed.
- A fresh full-window offscreen Qt bevel smoke did not complete reliably, so it is not counted as successful UI validation. No desktop visual test, application build, package, installer, workflow or release was run.

## Blender-free `.blend` importer follow-up — 2026-12-16

- Added regression coverage for the repository's Blender 2.72 multi-object fixture: nine stored meshes, stable names, and representative object transforms import without Blender.
- Added a real Blender 2.78 Zstandard-compressed hierarchy fixture check: all 13 meshes import and 12 parent links remain within the imported set.
- Added an actual Blender 2.83 Zstandard fixture check for first-UV-layer import, plus an additional Zstandard compressed payload generated from the legacy gzip fixture; gzip and modern Blender 4.5 fixture checks remain passing.
- The isolated Python 3.11 suite passed all 131 tests. The system Python ran the same 131 tests: 121 passed and ten skipped cases require optional Manifold3D, Qt, or Zstandard dependencies.
- `python -m compileall -q nexus_studio tests/standalone` and `git diff --check` passed. No GUI, package, installer, release, or GitHub Actions workflow was run.
- Limitations are unchanged: this imports stored polygon meshes, object transforms, supported mesh-parent links, and the first UV map; modifiers are not evaluated and materials, textures, curves, armatures, animation, linked libraries, and collections are not reconstructed.

## High-poly triangle preparation follow-up — 2026-12-16

- The standalone viewport uses OpenGL for model rasterization. QPainter is used for labels and the explicit fallback when OpenGL initialization or drawing fails.
- Added a direct path for already-triangulated mesh faces that skips the generic polygon triangulator and per-face temporary polygon/triangle objects.
- On the same synthetic 50,000-triangle scene, source geometry preparation measured 0.8071 seconds before and 0.4246 seconds after, with an unchanged 5.72 MiB triangle stream. This is one before/after sample, not a sustained frame-rate or production benchmark.
- Regression coverage checks triangle positions, flat normal direction, default material color, output size, and the full viewport test suite. The isolated environment passed 131 tests; system Python passed 121 and skipped ten optional dependency/UI cases. `compileall` and `git diff --check` passed.
- High-poly geometry preparation and direct CPU picking still run synchronously on the UI thread. GPU frame rate, dense-scene edit latency, larger scenes, and cross-driver behavior remain unqualified.

## OpenSim COLLADA and high-poly import follow-up - 2026-12-16

- The standalone COLLADA importer now streams geometry XML, accepts triangle fan/strip primitives in addition to triangles/polylist/polygons, and commits imports without cloning the existing scene. Hard limits are 2 GiB per DAE, 10 million scene vertices, 10 million polygons, 60 million indices and 120 million floats per geometry.
- Added a static COLLADA 1.4.1 exporter connected to the File and Utilities menus. It emits meter/Z-up geometry with baked object transforms, polygon topology, active UVs and diffuse colors. A source regression exports a transformed UV-mapped box and imports it back.
- The full standard-library suite passed: 134 tests run, 124 passed and ten optional dependency tests skipped. `compileall` and `git diff --check` passed.
- Local Copperwind fixtures imported: 49.169 MiB / 483,553 vertices / 307,492 faces; 71.197 MiB / 753,840 vertices / 251,280 faces; 183.337 MiB / 1,252,393 vertices / 1,779,888 faces; 443.616 MiB manor / 4,353,726 vertices / 1,451,242 faces. The manor imported in 67.32 seconds and CPU buffer preparation took 16.60 seconds. Minimum free RAM was 3.98 GiB from 4.29 GiB initially; the safety cutoff was not reached.
- The 443.616 MiB manor was exported to a temporary 269,596,811-byte DAE, then re-imported by Nexus. Counts matched exactly: 134 objects, 4,353,726 vertices and 1,451,242 faces; import/export/re-import took 127.02 seconds total. The temporary DAE was discarded. This proves Nexus reader/writer mesh-count round-trip for this fixture, not viewer acceptance.
- These are source importer and CPU buffer-preparation observations, not graphical frame-rate, viewer-upload, COLLADA XSD or OpenSim grid validation. The standalone exporter omits texture transfer, per-face material assignments, rigs, LOD and physics mesh generation; direct authenticated grid upload is not implemented.

## DAE package textures and per-face image round trip - 2026-12-17

- Verified two distinct diffuse images assigned to separate polygons through DAE export, import and re-export. The generated material groups each retain their own diffuse sidecar, and the imported faces resolve back to the two original image payloads.
- Added safe package texture resolution for DAE files in a `models` folder, explicit asset roots, and contained Windows absolute paths. Remote URLs, missing roots, roots that do not contain the DAE, and texture paths escaping the selected package remain rejected.
- The focused COLLADA import/export tests passed (13 tests). The complete standalone foundation suite passed in the pinned UI environment (156 tests) before the desktop-shell test was added; the latest focused shell test also passed. No application package or installer was produced, and no GitHub Actions workflow or grid upload was run.

## Desktop shell save/reopen wiring - 2026-12-17

- Added an offscreen full-window check for the six horizontal command tabs, dedicated Command Panel/Scene Explorer/Alice docks, and `.nexus` save/reopen with a UV-mapped object, four-view layout, and centimeter display setting.
- The new focused test passed. Full-suite validation passed: all 157 tests in the pinned UI environment; base Python ran 157 with 11 optional Qt/Manifold3D cases skipped. `compileall` and `git diff --check` passed.

## Local standalone Windows build - 2026-12-17

- PyInstaller 6.22.3 completed successfully from source commit `3d893c229488fd4b5cef479cc5ccd44fa8b9de05` using the isolated Python 3.11.9 environment. Output is `C:\src\Aurora-Nexus-Standalone-Test-Build-20261217`; the executable is 5,321,019 bytes and the one-folder runtime totals 146,317,230 bytes across 259 files.
- Confirmed that the output includes Qt OpenGL, NumPy, Zstandard, Mapbox Earcut, Manifold3D's `.pyd`, Nexus artwork and license notices. PyInstaller reports expected optional/conditional missing imports and the `--collect-all manifold3d` package warning; the required extension is present.
- The built executable was deliberately not launched; interactive startup, graphics, import and modeling behavior are awaiting Nikki's test. This did not invoke GitHub Actions or create an Alpha distribution, installer, or release.

## Rotation undo safety correction - 2026-12-17

- Reproduced a history guard defect: transient selection context could invalidate an otherwise safe modeling undo. The guard now ignores current object/component selection and active-object context when comparing model content, then preserves that selection if compatible with the restored geometry. Real out-of-band geometry edits still block undo. Operation-authored selection changes remain undoable.
- Added operation regression for rotate - change selection - undo - redo, plus a viewport gizmo regression that undoes and redoes its committed rotation immediately.
- The isolated PySide6 suite passed: 175 tests, 0 failures. The rotation gizmo UI regression passed.
- Built a fresh local one-folder test executable at `C:\src\Aurora-Nexus-Standalone-Test-Build-20261217-PointerRecovery\NexusStudio\NexusStudio.exe`. It has not been launched; the GUI/runtime verification is Nikki's next interactive check. No installer, distribution package, workflow, or release was created.

## Viewport pointer and context-menu correction - 2026-12-17

- Viewport mouse handling now explicitly captures and releases the pointer, clears stale marquee/drag state on a new press, Escape, or focus loss, and cancels interrupted transform previews safely. Right-click menus are dispatched on right-button release, avoiding platform context-event differences; a selected active object remains a menu target if point picking misses.
- Added Qt regressions for a missed left-release followed by right-click, right-click menu dispatch, and active-selection fallback. The full 177-test suite and both focused pointer tests passed in the isolated PySide6 environment.
- Built a new one-folder test app at `C:\src\Aurora-Nexus-Standalone-Test-Build-20261217-PointerRecovery\NexusStudio\NexusStudio.exe`. It has not been launched for desktop validation.

## Avatar rigging and UV readiness review - source/offscreen validation (2026-12-17)

- Added a dedicated Avatar command tab with classic 26-joint and custom skeleton creation, hierarchy, one-mesh binding, selected-vertex weights, automatic starting weights, translation/rotation pose preview, and a rigged DAE structural preflight.
- Rigged COLLADA export fails closed unless the canonical classic hierarchy/rest profile is used and every mesh vertex has one to four normalized weights. Regression checks validate joint names, controller references, all 26 inverse-bind translations, weight indices/counts/sums, and invalid preflight rejection. `.nexus` save/reopen and undo/redo coverage remains green.
- UV / Materials remains a dedicated command tab. UV creation uses a projection dropdown; editor select/move/rotate/scale, island selection/packing, map selection, and material/image assignment are source-tested. No GUI visual review was performed.
- Full isolated PySide6 suite: 226 passed, 0 failed. Focused rigging/Avatar/UV tests: 12 passed. `py_compile`, `compileall`, and `git diff --check` passed.
- Rigged DAE structure is checked, but no Second Life/OpenSim upload or viewer deformation test was run. Automatic weights are starting weights, not Avastar-equivalent; weight-paint visualization, fitted/Bento mesh support, and animation are outstanding. The preflight is not a quality or in-world certification.
- Built one local onedir Windows test build at `Test Builds/Aurora-Nexus-Standalone-Test-Build-20261217-AvatarRigging` from source commit `305c3e72930687d829a433e5deb0df20ad607282`. PyInstaller 6.22.3 / Python 3.11.9 completed; 389 files, 157,845,654 bytes total, executable 6,074,619 bytes (SHA-256 `8BDBDE8E874B5435B8C6695E6875B447B65A19E0C1B955B62FF7C231D0E99E3D`). Build diagnostics retain expected platform-conditional/optional import warnings. The executable was not launched, so packaged startup and UI are not runtime-validated. No installer, ZIP, GitHub Actions run, or release was created.
## Avastar `.blend` rigged-avatar import increment - 2026-12-17 (weight-binding claims withdrawn)

- Historical implementation attempt, superseded by the current binding analysis above. It used detached-group block ordering as an ownership signal and that assumption was invalid for Ruth2. Do not rely on the weight counts, binding, pose, or deformation assertions below as valid evidence.
- The current importer requires explicit armature modifier ownership and verified group maps; the Ruth2 fixture remains unbound. See the current results at the top of this report.
- Focused skeleton/multi-mesh tests: 7 passed. `compileall` and `git diff --check` passed. Full standalone suite: 259 tests ran; 7 Boolean tests errored/failed because the pinned `manifold3d` dependency is not installed in this interpreter; remaining tests passed or skipped as configured.
- No GUI review, build, package, workflow, installer, release, Blender launch, or viewer/OpenSim test was performed. Unsupported Avastar data includes actions/animation, constraints, shape keys, material/texture setup, non-armature modifier evaluation, full scene state, and rigged export for noncanonical Bento/custom skeletons.
# Blender project material/UV preservation increment - 2026-12-18

- `.blend` import now preserves supported UV layers, classic material names and diffuse colors, and mesh polygon material-slot assignments in the Nexus scene model. Added a repository-fixture regression asserting five materials and 54 face assignments survive `.nexus` save/reopen.
- Focused `BlendImportTests`: 12 run, 9 passed, 3 skipped because optional `zstandard` is not installed. The previously existing test failed once after warning text changed; wording was corrected and the complete focused class then passed.
- Broader standalone suite: 260 tests ran; 49 skipped, with the remaining failure/errors limited to Boolean tests because `manifold3d` is not installed in the system Python 3.11 environment (six dependency errors and one assertion that expected a Boolean result). This does not indicate a `.blend` regression. `compileall`/diff checks are recorded after the final source review.
- Direct source import of Nikki's supplied Ruth2 `.blend`: 18 meshes, 16 used materials, 18 UV maps, one 128-bone skeleton, 38,057 vertices, and 66,281 positive influences; a temporary `.nexus` save/reopen preserved mesh, materials, UVs and skeleton. The source file was not copied into the repository.
- Blender external textures/shader graphs, animation/actions, constraints, shape keys, evaluated modifiers, full hierarchy/collection/workspace state, and broader Blender scene semantics remain unsupported. No GUI review, Blender launch, build, package, workflow, installer, release, viewer, or grid test was performed for this increment.

# Native animation and Blender Action import increment - 2026-12-18 (superseded binding claims)

- Added an additive animation-clip schema to the Nexus-owned scene model: bounded transform curves/keyframes, linear/constant/Bezier sampling, clip frame ranges, safe JSON metadata, and backward-compatible loading when old projects lack animation data. The Motion tab now supports creating clips, keying the selected bone's current translation/Euler pose, and evaluating a selected frame. The operation engine makes frame changes and keys undoable and subject to existing protection/rollback checks.
- Blender legacy Action import now reads supported pose-bone location, Euler rotation and quaternion rotation F-curves into native clips. It preserves each imported bone's deform flag; inverse-bind matrices are computed from the imported rest matrices, not claimed as a separate original bind-pose field. Actions without the legacy curve layout and unrecognized channels produce explicit warnings. No NLA, drivers, constraints, object curves or shape-key channels are evaluated.
- `Test Files/Nexus_Rig_03.blend` was later resolved using explicit armature references and same-map detached group chains; current measurements are listed above. Its single-key Action is not motion.
- Previous Ruth2 weight/deformation claims were based on an unsafe inferred group association and must not be relied on. Current results above verify unbound import and preservation, not Ruth2 deformation.
- The earlier 273/36 run had skipped UI tests. It is superseded by the 276-test run above, which used the disposable PySide6 environment and had zero skips. It remains an offscreen source test, not visual desktop validation.
- No graphical desktop review, playback runtime, animated DAE export, viewer/OpenSim deformation test, package, installer, workflow, or release was performed. Shape keys, NLA/constraints/drivers, animation playback UI, Avastar custom bind data, fitted/Bento output and standalone FBX/MAX/MB/STEP/USD support remain incomplete.
# Ruth2 unresolved-weight workflow and safe DAE export - 2026-12-18

- Focused tests: `test_native_animation`, `test_animation_ui`, and `StandaloneRiggingTests` passed **20 tests** using the disposable PySide6 environment and `QT_QPA_PLATFORM=offscreen`. Coverage includes Ruth2's 18 meshes/128 bones, raw index-weight retention, `.nexus` unresolved and resolved save/reopen, a user-selected candidate's deformation, undo, Avatar UI preview/restore/approval, and classic rigged DAE structural checks. The selected candidate proves the code path can deform, not that it is the original map for each Ruth2 mesh.
- Added a DAE export guard and regression: unresolved imported skin cannot silently become a static DAE, and an existing destination file remains byte-identical after rejection.
- Full standalone suite: **278 passed, 0 failures, 0 skips** (`QT_QPA_PLATFORM=offscreen`). `compileall -q nexus_studio tests/standalone` passed. This is isolated source/offscreen validation only; it does not certify desktop visual behavior.
- No desktop GUI visual inspection, Avastar ground-truth comparison, independent COLLADA parser round trip, BVH/`.anim` export, viewer/grid upload, build, workflow, package, installer, release, or push was performed.
# Independent COLLADA parser interoperability tests - 2026-12-18

- Added optional `pycollada==0.9.3` test dependency; it is test-only and is not imported by the Nexus application.
- Independent parser tests passed **3 tests**: all four rigged DAE target profiles parsed; palettes, weights, bind-shape and inverse-bind matrices, exported skeleton nodes, geometry/topology, UV source, diffuse material references, and meter/Z-up declaration were inspected. A test-side linear-blend-skinning evaluator using parser-read geometry, joint transforms and inverse-bind matrices matched Nexus's two-joint skin result at 0, 23, and -41 degrees (absolute vertex tolerance 2e-6). A two-mesh export parsed with distinct palettes sharing one skeleton.
- These are synthetic controlled rigs and parser-backed checks. They do not establish viewer/grid acceptance or Avastar joint-offset semantics. No real Avastar rigged DAE or Ruth2 file completed the export path; Nexus_Rig_03 has over-four-influence vertices and Ruth2 still has unresolved source group-map ownership. No weight reduction was performed.
- `.anim` remains validated by Nexus's test decoder plus comparison with the official viewer serializer source; no independent `.anim` decoder or running viewer was available. BVH was not implemented by this increment.
- Full isolated PySide6 standalone suite: **293 tests passed, 0 failures, 0 skips** (`QT_QPA_PLATFORM=offscreen`). The expected OpenGL shader-failure diagnostic occurred in its CPU-fallback test. No standalone build or graphical desktop review was performed.
- The suite's real Blender-source rig regressions also ran successfully for repository fixture `Test Files/Nexus_Rig_03.blend` and the user-provided Ruth2 download in `Downloads`. Those checks cover source import, armature association/data retention, `.nexus` preservation, and Ruth2's unresolved mapping workflow; neither source asset completed independent rigged-DAE export or Avastar equivalence validation.
# Real Nexus_Rig_03 target-weight conversion and DAE export - 2026-12-18

- Added deterministic export-only influence reduction, per-mesh palette/weight totals, three synthetic diagnostic bends, configurable displacement threshold, cancellation checkpoints, and a detached-snapshot application path. The UI now calculates preview off-thread, reports affected mesh/vertex counts and weight details, asks explicit approval, and provides cancellation/decline. A project fingerprint rejects stale previews.
- Real fixture pipeline passed: import `Test Files/Nexus_Rig_03.blend` (19 meshes, 208 bones) → save `.nexus` → reopen and verify weights plus original source attachment → preview/reduce an export copy → `sl_fitted` preflight → export DAE → parse independently with pycollada. 80/12,985 vertices were affected; 83 influences removed. Original-vs-converted diagnostic pose displacement: max 0.000487664 m, mean 0.000000716493 m, RMS 0.0000117373 m; 0 vertices exceeded 0.01 m.
- Independent DAE parse: no parser errors; 19 controllers, 19 geometries, 23 materials, all per-mesh palettes within 110 joints, rows with at most four normalized influences, weight rows equal to the approved converted snapshot, and bind-pose reconstruction within tolerance. Across three articulated poses, parser-reconstructed output vs converted Nexus deformation had max/mean/RMS differences 0.000000136805 / 0.0000000421521 / 0.0000000530263 m; max movement was 0.0864830 m. This validates that parser-readable data reproduces the converted Nexus skinning calculation, not target-viewer acceptance.
- Added `Bone.inverse_bind_source` provenance (`source`, `derived_rest`, `unknown`, `not_provided`). The tested Blender rig path has derived inverse binds from rest matrices; source-specific Avastar offsets or distinct bind-pose data were not extracted. No imported multi-frame animation was available in this fixture. Ruth2 remains unresolved for export. `.anim` still has no independent decoder, BVH remains unimplemented, and no GUI desktop/viewer/grid validation was performed.
- Focused reduction/export tests passed (3); offscreen UI approval/decline tests passed (2); all 8 related reduction/parser tests passed together. Full isolated PySide6 standalone suite: **298 passed, 0 failures, 0 skips** (`QT_QPA_PLATFORM=offscreen`). The expected shader-failure diagnostic occurred in the CPU-fallback regression. `compileall` and `git diff --check` passed. No standalone build, desktop GUI review, viewer/grid test, or upload was performed.

## Explicit creator-authored COLLADA bind-space override - 2026-12-19

Added a creator-directed path for a controller whose source bind matrices fail. Avatar > Resolve Imported Skin now lists every source-failing palette joint with per-joint residuals and the source joint-global, inverse-bind, and product translations. The creator can edit a separate row-major 4x4 inverse-bind matrix for the selected joint, save the draft, preview a diagnostic pose on detached data, clear/reset the draft, and explicitly approve it. No residual-derived correction, shared root offset, inferred transform, or skeleton replacement is performed. Only source-failing joints require authored overrides; the whole effective palette must pass neutral-bind checks before approval. Overrides are labeled `creator_authored`, stored separately from the imported DAE controller arrays and source skeleton transforms, and copied to that mesh's `SkinBinding` only on approval. Export preflight and serialization require current context fingerprints, explicit approval, matching provenance, and matching per-mesh matrices. Draft edits and approval are undoable; `.nexus` save/reopen retains provenance and gating, while older controller records without overrides remain readable.

Analytic fixture: a two-joint DAE was deliberately authored with a wrong child inverse-bind translation (`-0.25 m` instead of the known synthetic bind value `-1 m`). The UI/test creator explicitly entered the matrix; source data was not changed. The complete effective bind check passed, detached 90-degree pose output matched independently hand-calculated positions within `1e-8 m`, cancellation left the object unresolved, and approval/undo/redo/save/reopen/export worked. Independent `pycollada==0.9.3` parsed the exported creator override matrix within `1e-7`. Raw source controller matrices, raw weight records, and embedded source bytes were unchanged. The fixture is synthetic and does not establish a real asset's correct bind pose.

Real files: `Ruth2v4.dae` and `Ruth2v4Body.dae` each remain 0/103 source joints passing the `1e-4` bind test. Every failing joint is shown; each has 103 missing creator overrides and zero authored overrides. Generic binding and rigged export remain blocked. No Ruth2 override was entered, no real deformation was claimed, and no Ruth2 mesh was exported. The cause remains unknown. The two Blender files were not used to infer or approve any DAE bind relationship.

Validation: `tests.standalone.test_collada_ruth2_import` ran **17 passed, 0 failed, 0 skipped**; `tests.standalone.test_animation_ui` ran offscreen **32 passed, 0 failed, 0 skipped**; the complete standalone suite ran **454 passed, 0 failed, 0 skipped**. `compileall` and `git diff --check` passed. All four user test-file SHA-256 hashes matched their pre-existing values. This includes synthetic analytic checks, real-file blocked-by-default checks, independent `pycollada` export parsing, and offscreen UI tests. No interactive desktop review or Second Life/OpenSim viewer/grid test occurred.

## Practical creator bind transform editor - 2026-12-19

Avatar > Resolve Imported Skin now shows the source inverse-bind matrix in a separate read-only control and the creator-authored draft matrix in a separate editable control. The creator can enter the exact 4x4 matrix or use TRS fields when strict lossless decomposition succeeds. TRS is explicitly labeled as COLLADA controller space, Z-up, meters, with the row-major matrix display and intrinsic XYZ Euler degrees. The helper accepts only affine rigid matrices with an orthonormal proper-rotation basis and no Euler gimbal lock; it verifies recomposition against the original at `1e-7`. Scale, shear, reflection, gimbal-lock and out-of-range cases disable TRS and leave exact raw matrix editing enabled with a reason. Applying TRS writes only the draft text field; **Save Joint Override** is still an explicit separate operation. **Reset Selected Joint** removes just that creator entry and displays the immutable source value; **Clear Overrides** clears the unapproved draft. Existing preview cancellation, stale context rejection, undo/redo, `.nexus` persistence, approval gating, and export guards remain in force.

Analytic tests cover multi-axis translation/rotation round-trip, scale/shear/reflection/gimbal rejection, UI space/unit labels, immutable source versus draft display, field application without scene mutation, selected-joint reset, raw-matrix fallback, save/reopen, stale edits, explicit approval, and independent DAE parsing of the previously validated analytic override export. Both `Ruth2v4.dae` and `Ruth2v4Body.dae` remain blocked with 0/103 source joints passing and zero creator overrides. No Ruth2 matrix was authored or approved. All four user fixture hashes match their previously recorded SHA-256 values.

Validation: focused COLLADA plus offscreen Avatar UI suites ran **52 passed, 0 failed, 0 skipped**; the full standalone suite ran **457 passed, 0 failed, 0 skipped**. `compileall` and `git diff --check` passed. UI validation was offscreen only; no interactive desktop, Viewer, or grid acceptance was performed.

## NLG-accepted Ruth2 COLLADA round trip - 2026-12-20

The prior `0/103` result was a test of `active visual-scene joint global * source inverse-bind * bind-shape = identity`. That assumes the visual-scene pose is the bind pose. For these two user-confirmed NLG-accepted files, that assumption was wrong: the files carry their own 103-entry inverse-bind palettes, and the visual scene is not the controller bind context. Under COLLADA's skinning equation, the inverse bind encodes the inverse joint bind transform; the current scene node transform is the animated/rest scene transform and is not itself a bind-pose proof. Both files use identity bind-shape and controller wrapper transforms, meter units, and Z-up coordinates.

For controller review, Nexus now derives a separate, per-binding bind context from the source inverse-bind records, leaving imported visual-scene rest transforms, source inverse binds, weights, controller arrays, and source attachments intact. The diagnostic report still exposes the large active-visual-scene residual as informational. At the time of this technical validation, no live-grid test of a Nexus-generated file had been reported; subsequent user-reported acceptance of two exact exports is recorded below.

For an explicitly reviewed, untouched imported controller, OpenSim Custom export can write the verified attached DAE bytes exactly. Eligibility is gated by the source SHA-256, unchanged controller and editable geometry fingerprints, persisted binding approval, unchanged controller-owned weights, neutral pose/shape, and supported source profile. If any check fails or the rig/controller is edited, export uses the normal serializer and existing validations. This avoids reducing a 103-name source palette to the smaller set of joints currently carrying nonzero weights during a source-preserving round trip. Export remains detached from scene/source data.

For both `Ruth2v4.dae` and `Ruth2v4Body.dae`, tests explicitly approved only each DAE's own controller-to-own-geometry mapping, saved and reopened `.nexus`, then exported and independently parsed the DAE. Output bytes match the original fixture byte-for-byte (therefore exact geometry, UV/material data, controller geometry reference, palette order, hierarchy/SID references, bind-shape, inverse binds, weight arrays, instance transforms, and unit/up-axis metadata). `pycollada==0.9.3` independently parses each output. The original DAE weights were not associated with either Blender fixture. `Ruth2v4Dev.blend` remains non-rigged/no-armature and is not used as a rigged source.

Synthetic edited-rig export remains covered separately by analytic controller tests and independent `pycollada` export/reimport checks. Real DAE diagnostic poses are compared against a direct reference calculation using each source controller's inverse-bind matrices; this verifies the implemented COLLADA calculation, not actual viewer playback. The original DAEs were user-reported NLG fixtures. Nikki subsequently reported rigged NLG success for the exact Nexus-produced Body and full-avatar edited-controller exports; see the acceptance record below.

Validation for this increment (2026-12-20): focused COLLADA controller and offscreen Avatar/Motion UI suite **53 passed, 0 failed, 0 skipped**; full `unittest discover -s tests/standalone` suite **458 passed, 0 failed, 0 skipped** in 132.487 s. The CPU-renderer fallback test emitted its expected injected OpenGL initialization diagnostic. `compileall -q nexus_studio tests/standalone` passed. Final `git diff --check` passed after removing two test-line trailing spaces. Validation is synthetic/real-file/parser/offscreen only, not interactive desktop or live NLG acceptance.

## Edited real Ruth2 controller export - 2026-12-20

The edited-controller serializer is now exercised using in-memory imports of both user-confirmed NLG-tested DAE files. For each file, the test explicitly approves only that DAE controller's own geometry mapping, performs a deterministic `0.01` replace edit on one two-influence vertex row, confirms the edited row remains normalized and within four influences, and confirms every unrelated row is unchanged. The source controller arrays and preserved source-weight baseline remain unchanged. The edited `.nexus` project is saved and reopened before export, so the normal serializer is used after the active binding no longer matches the source fingerprint.

The normal OpenSim Custom path now retains the reviewed 103-name source palette in its exact order. Its skeleton nodes are emitted from the separate controller-derived bind context; the imported scene/rest transforms remain unchanged in `.nexus`. If multiple meshes would need different contexts for one shared skeleton, export rejects the conflict rather than mixing transforms. Edited weights outside the reviewed palette are rejected for explicit mapping review.

Independent `pycollada==0.9.3` and raw XML checks pass for both files. Palette order and hierarchy parent relationships match exactly; skeleton references resolve. All 103 inverse binds compare within `1e-6`; maximum vertex influence-weight error is `3.0143e-8` for `Ruth2v4.dae` and `2.9969e-8` for `Ruth2v4Body.dae`. All unrelated weight rows compare exactly. Geometry compares within `2e-6`, UVs within `1e-6`, and material names/face assignments exactly. Independently evaluated neutral bind products have maximum residual at most `1e-6`; a 15-degree pelvis pose matches the engine deformation at all vertices within `1e-5`. These are file/parser/math results, not NLG behavior results.

The unchanged-source byte-preserving tests continue to pass separately. The edited tests also save/reopen, undo/redo the active edit, restore the original editable weights, and confirm the imported controller records remain identical. The test fixtures remain read-only; `Ruth2v4Dev.blend` has no armature and is not used as a rigged source. No DAE weight ownership was inferred between either DAE and either Blender asset.

At the time of this exporter-code validation, focused COLLADA controller plus offscreen Avatar/Motion UI suite **54 passed, 0 failed, 0 skipped**; full standalone suite **459 passed, 0 failed, 0 skipped** in 148.258 s. `compileall` and `git diff --check` passed. The expected injected CPU-renderer fallback diagnostic occurred. No interactive desktop review or user-reported NLG test of Nexus-produced exports had yet been recorded.

## Creator-approved DAE-to-Blender rig transfer - 2026-12-20

Added a dedicated, detached exact-correspondence transfer for an explicitly approved COLLADA controller onto a clean, unrigged Blender mesh. The target must have the same vertex count/order, a verified rigid local coordinate transform within `1e-5 m` maximum component residual, and polygon boundaries consistent with the DAE triangle partition. The source must have an explicit approval for its own controller-to-own-geometry relation and a complete controller-derived bind context. Nonidentity object/parent transforms, partial/unresolved Blender maps, incomplete palettes, and ambiguous topology are rejected. The service never consults or approves any detached Blender candidate map.

The real pairs tested are `Ruth2v4.dae` -> `Ruth2v4` and `Ruth2v4Body.dae` -> `Ruth2v4Body` in `Ruth2v4Dev.blend`. Both match by identity vertex ordering and polygon partition. The best-fit proper rigid source-to-Blender basis transform is approximately `(x,y,z) -> (y,-x,z)`; maximum component residuals are `5.0103e-6 m` and `5.0231e-6 m`, respectively, below the `1e-5 m` review tolerance. Their controller bind context supplies all 103 source joints. Neutral preview displacement is `0 m`; no source geometry, DAE controller records, source attachments, or Blender weights change during preview.

The user-facing transfer method appears in Avatar/Weight Transfer as “Exact verified DAE controller -> Blender geometry.” Its report shows vertex/topology evidence, residual, and source joint count. Apply is a separate confirmation and one undoable operation. Provenance is stored as `creator_approved_collada_transfer`, with the exact source controller ID, geometry ID, source asset ID/fingerprint, correspondence tolerance, and mesh-to-skeleton conversion. The approved DAE and transferred Blender layer remain separate. The target uses the controller's currently approved editable rows; original controller arrays and attachments remain unchanged.

For `Ruth2v4Body.dae` compared read-only against `Ruth2v4Body` in `Ruth2v4Dev_PartialLindenSkeleton (1).blend`, candidate maps 0 and 1 each differ from the DAE raw rows on **775 of 6,227** vertices, with maximum absolute per-joint difference `0.1815635235`. The comparison is exposed in Binding Review as evidence only. All 18 partial-fixture meshes remain unresolved; this transfer route rejects them. This does not establish DAE-to-Blender original map ownership.

After approval, the normal OpenSim Custom exporter creates a new controller from the Blender target. It uses a per-mesh palette of 97 actually weighted names for `Ruth2v4.dae` and 97 for `Ruth2v4Body.dae` (the six unused names are pruned from each mesh palette); the exported joint hierarchy includes every weighted joint and required ancestor. Independent `pycollada==0.9.3` checks compare all rows, inverse binds (maximum difference below `2e-6`), geometry (`2e-6`), UVs (`1e-6`), materials, and face assignments. Weight error is at most `5e-8`. The `.nexus` save/reopen retains transfer provenance and binding. Undo removes the binding and restores the Blender mesh state; redo reapplies it. A geometry change after preview rejects the stale decision.

The synthetic validation category is the deliberate stale-preview geometry edit and transactional undo/redo checks; the transfer and export fixtures above are real files. Parser checks are independent of Nexus through `pycollada`; no desktop visual, Viewer, or new NLG acceptance test was performed. Nikki's earlier NLG acceptance remains limited to the two previously named edited-controller artifacts; it does not cover this DAE-to-Blender transfer output.

Validation for this increment: the focused transfer module passed **2/2** in `95.657 s`; the full `unittest discover -s tests/standalone` suite passed **462/462, 0 failures, 0 skips** in `252.807 s`. This final rerun used a temporary environment outside the repository populated from the pinned `requirements-standalone-interchange-tests.txt` and `requirements-standalone-ui.txt`. The base interpreter lacked `pycollada`, `manifold3d`, and PySide6; its initial full run therefore had dependency-caused errors/skips and is superseded by the complete-environment run. `compileall -q nexus_studio tests/standalone` and final `git diff --check` passed. An offscreen QApplication check confirmed the exact DAE-to-Blender method is visible in the transfer selector. No interactive desktop, Viewer, or NLG upload was performed.

## Native painting of explicitly approved COLLADA controller weights - 2026-12-20

Approved COLLADA controller bindings now pass through the same guarded editable-weight service used by native rigs. Add, Subtract, Replace, Smooth, Erase, exact numerical edits, locked influences, copy/paste, and undoable stroke commits operate on `SkinBinding.weights`. The controller's imported arrays and `SkinBinding.source_weights` stay separate and immutable. Original-weight restoration uses the preserved baseline. The Weight Editor identifies approved COLLADA rows as an editable layer and states that the source controller and attached DAE remain unchanged. Scene-level edit entry points verify current explicit approval and the original controller fingerprint; stale, malformed, returned-to-unresolved, or unapproved data is rejected before changing weights. Existing export checks remain in force, and an actual edit bypasses unchanged-source byte passthrough.

For both read-only real fixtures, the regression performs import, explicit own-controller approval, a deterministic `0.01` replacement on one two-influence row, `.nexus` save/reopen, and normal OpenSim Custom serialization. Independent `pycollada==0.9.3` and raw XML checks confirm the intended row changed, every unrelated row is unchanged, total edited-row weights remain 1, and the controller retains its 103-joint palette, hierarchy references, and inverse-bind matrices. Maximum serialized weight error is bounded by `5e-8`; inverse-bind tolerance is `1e-6`, geometry `2e-6`, UV `1e-6`, and material names/face assignments exact. The test also checks preserved source weights/controller records and byte-identical source attachment and fixture bytes. Undo/redo and restoring the original editable baseline are covered. Existing synthetic weight-paint tests exercise all brush modes, locks, cancellation, mirroring and stroke history; the shared tools are not a claim that either DAE was uploaded or accepted in-world by Nexus.

A stale valid inverse-bind mutation after approval is rejected without changing editable or source weights. The same scene gate protects numerical edits and copy/paste. Unresolved Ruth2 Blender map ownership remains unchanged; no DAE controller weights are mapped onto the Blender candidates. `Ruth2v4Dev.blend` remains excluded from rigged source tests because it has no armature.

Focused controller, weight-paint and offscreen UI validation for this increment: **81 passed, 0 failed, 0 skipped**. Full standalone suite with the declared interchange and UI dependencies: **460 passed, 0 failed, 0 skipped**. `compileall` and `git diff --check` passed. UI validation was offscreen. At the time of that run, no Nexus-produced file had NLG acceptance; see the subsequent user report below.

## User-reported NLG acceptance and second edited Ruth2 export - 2026-12-20

Nikki reports that both exact Nexus-produced edited-controller exports were uploaded to NLG and worked perfectly rigged: `Test Output/Ruth2v4Body_Nexus_WeightEdit/Ruth2v4Body_Nexus_WeightEdit.dae` (SHA-256 `85A387A26CBF190608DEC0EC99AC1B6B4DD002D5B305B23AC71CAB11E723E536`) and `Test Output/Ruth2v4_Nexus_WeightEdit/Ruth2v4_Nexus_WeightEdit.dae` (SHA-256 `8EFEB5EB2A3DFA328F6FE2C0E6AAABD440F73995D523CB12133F28D5B495413F`). This is **user-reported in-world acceptance** of those two exact artifacts, distinct from the independent `pycollada`/raw-XML and numerical checks. It does not imply acceptance of other exports.

Prepared a second artifact from `Ruth2v4.dae` (source SHA-256 `734D5885CC26E6A63C3943331302CF11E81C1F4B6EA4D43DD75268A2E94D3F99`) under `Test Output/Ruth2v4_Nexus_WeightEdit/`. The controller-to-own-geometry mapping was explicitly reviewed and approved. A deterministic Replace operation changed vertex 2 from `{"NECK":0.840371,"mFaceRoot":0.159629}` to `{"NECK":0.850371,"mFaceRoot":0.149629}`. The saved/reopened `.nexus` retained the edit, source baseline, controller records, and attached source bytes. The serializer output differs from the input, so unchanged-source byte passthrough was not used.

Independent validation with `pycollada==0.9.3` and raw XML confirmed all 103 palette names/order, hierarchy and resolvable skeleton root set, inverse binds exactly (max error `0`), geometry and UV streams exactly (max errors `0`), and exact material names/face counts. The edited row matches the reopened editable row within `3.15094e-9`, remains normalized and uses two influences. Untouched output rows differ from the raw source by at most `1.01328e-6` (documented tolerance `2e-6`); Nexus's normalized source baseline differs from raw DAE weights by at most `1.03954e-6`. The report includes these distinctions and hashes. At the time of this artifact preparation, the second file had not yet been uploaded; Nikki later reported its successful rigged NLG test in the acceptance record below.

The focused existing test `test_real_ruth2_edited_controller_uses_normal_export_path` was run and passed for both DAE fixtures. No full suite rerun was needed for this artifact-only increment. The four source fixtures, prior Body DAE/project/report, and dirty `lib/macos_arm64` submodule were left unchanged.

## User-reported NLG acceptance of both Nexus-produced edited Ruth2 controllers (date not supplied)

Nikki reports that both exact Nexus-produced edited-controller exports uploaded to Northern Lights Grid and worked perfectly rigged:

- `Test Output/Ruth2v4Body_Nexus_WeightEdit/Ruth2v4Body_Nexus_WeightEdit.dae` - SHA-256 `85A387A26CBF190608DEC0EC99AC1B6B4DD002D5B305B23AC71CAB11E723E536`. Its recorded one-row Replace edit changed vertex 2 from `NECK 0.840371` / `mFaceRoot 0.159629` to `NECK 0.850371` / `mFaceRoot 0.149629`. Independent checks recorded 103 palette joints, inverse-bind max error 0, untouched raw-source row error `1.01328e-6` (tolerance `2e-6`), geometry and UV max error 0, and exact materials/face counts.
- `Test Output/Ruth2v4_Nexus_WeightEdit/Ruth2v4_Nexus_WeightEdit.dae` - SHA-256 `8EFEB5EB2A3DFA328F6FE2C0E6AAABD440F73995D523CB12133F28D5B495413F`. Its recorded one-row Replace edit changed vertex 2 from `NECK 0.840371` / `mFaceRoot 0.159629` to `NECK 0.850371` / `mFaceRoot 0.149629`. Independent checks recorded 103 palette joints, inverse-bind max error 0, untouched raw-source row error `1.01328e-6` (tolerance `2e-6`), geometry and UV max error 0, and exact materials/face counts.

This is **user-reported NLG in-world acceptance** of these two specific files. It is separate from independent parser inspection, numerical round-trip validation, and offscreen UI tests. It does not establish universal Avastar compatibility, full Second Life Viewer parity, or fitted-clothing compatibility. The unresolved Blender mesh-to-weight-map ownership conclusion and bind-provenance caveats remain unchanged. No upload date, region, or test conditions beyond Nikki's report are asserted.


## Failed NLG DAE-to-Blender transfer and correction (2026-12-20)

Nikki reports that `Test Output/Ruth2v4Body_CreatorApprovedTransfer/Ruth2v4Body_CreatorApprovedTransfer.dae` failed NLG acceptance: the upload preview showed a sharply distorted arm and the worn body had grossly elongated limb geometry. Its prior verification report now records this failure; the DAE and saved project are preserved unchanged.

Raw XML and independent `pycollada==0.9.3` comparisons establish the cause in the cross-source export path. The DAE-to-Blender correspondence is an approximately 90-degree local-axis rotation. The failed exporter wrote the Blender-local geometry without applying the recorded target-to-controller transform, while retaining source-controller inverse binds and weights. The failed geometry differs from the source DAE by up to `0.686895795 m` in direct coordinates. The export also failed to carry the stored controller bind-global context: it emitted 25 weighted palette joints, 25 joint nodes and 23 skeleton references, while the accepted output has the complete 103-name palette and 26 references. The 25 weighted names and their vertex indices were semantically consistent; palette pruning alone is not established as the cause. The related exporter branch omitted both source-frame geometry conversion and bind-context preservation.

An independent file-based LBS calculation with a 15-degree `L_LOWER_ARM` pose found accepted-versus-failed pose-displacement max difference `4.10281201 m`, mean Euclidean difference `0.199925 m`, RMS `0.820279 m`. This is mathematical comparison of file data, not a viewer test.

The OpenSim Custom exporter now validates the persisted source controller approval, source/controller/binding fingerprints, original DAE attachment hash, bind-shape, object transforms and recomputed ordered geometry correspondence. For this transfer kind it serializes geometry in the DAE controller frame and preserves the exact 103-name source palette plus the controller-derived hierarchy. Stale or unsupported transfer contexts fail closed.

A corrected candidate is saved separately at `Test Output/Ruth2v4Body_CreatorApprovedTransfer_Corrected/`. It was saved/reopened as `.nexus`, exported through the normal serializer, and independently parsed. Positions differ from source ordered geometry by <=`5.0068e-6 m`; inverse binds are exact and all 103 exported global bind transforms match saved controller context within `4.7511e-9` (test tolerance `1e-7`). The palette and 26 skeleton references match the accepted output. In the same 15-degree diagnostic calculation, accepted-versus-corrected pose-displacement max difference is `7.3385e-8 m`, mean `1.7253e-9 m`, RMS `7.6776e-9 m`; this small difference includes the accepted file's prior one-row weight edit, which the corrected candidate intentionally does not include. Weights match the transferred layer within `5e-8`; raw source-row normalization difference is <=`1.0133e-6` (tolerance `2e-6`). UV, materials and face assignments pass independent checks.

Nikki subsequently reported that this exact corrected Body transfer DAE uploaded to NLG and worked perfectly rigged. Record this only as **user-reported NLG in-world acceptance** of `Ruth2v4Body_CreatorApprovedTransfer_Corrected.dae` with SHA-256 `009A944F0FB70A63901EF1E832FD7B596440164683D1BBF9572BE650631A2946`. This is distinct from parser/numerical validation and does not accept any other output. Ruth2 Blender candidate-map ownership remains unresolved.

The focused real-controller regression (`test_collada_to_blender_rig_transfer.py`) passed **2 tests, 0 failures, 0 skips**. The full standalone suite passed **462 tests, 0 failures, 0 skips** in 275.544 seconds with the declared test dependencies available. `compileall` and `git diff --check` passed. The real-file pose calculations and independent COLLADA checks above are parser/math validation; no desktop visual check or corrected-candidate NLG upload was performed.

## User-reported Body transfer acceptance and full-avatar transfer candidate

Nikki reports that the exact corrected Body transfer file above uploaded to NLG and worked perfectly rigged. No upload date, region, or additional conditions were supplied. The previous `Ruth2v4Body_CreatorApprovedTransfer.dae` remains marked failed NLG acceptance and unchanged. Parser/numerical validation remains separate evidence.

Prepared a full-avatar candidate from `Test Files/Ruth2v4.dae` and `Test Files/Ruth2v4Dev.blend` under `Test Output/Ruth2_CreatorApprovedTransfer_FullAvatar/`: `Ruth2_CreatorApprovedTransfer_FullAvatar.dae` (SHA-256 `3D78068041FCEE35544D90E9DFD58D61ED3D2EA804F25265F5120E31A536D7F0`), `.nexus` project (SHA-256 `5FCF4391D1633CB4A81A259E0B068562AEF525AB7175FF69BE394275C6BD900B`), and `Ruth2_CreatorApprovedTransfer_FullAvatar_REPORT.txt`. The flow explicitly approved the DAE controller to its own geometry, reviewed and approved the detached DAE-to-Blender transfer, saved/reopened the project, and exported using the normal OpenSim Custom serializer.

The verified ordered correspondence covers 10,708 vertices, with maximum component residual `5.01025556e-6 m` (tolerance `1e-5 m`). Independent `pycollada==0.9.3` and raw XML checks found one controller, one geometry, the complete 103-name palette in source order, all 103 palette joints and required ancestors, and 26 skeleton references. Inverse-bind maximum absolute difference is `9.06372e-7` (tolerance `2e-6`); geometry maximum component difference is `4.99977e-6 m` (tolerance `1e-5 m`). Serialized weights match the reopened transferred layer within `3.01428e-8` (tolerance `5e-8`); row sums differ from 1 by at most `4.47035e-8`, with at most four influences. UV corner records match by vertex at `1e-6` rounding; material and face counts match.

The saved project contains byte-identical DAE and Blender source attachments and preserves source controller records. The matching `Ruth2v4` mesh in `Ruth2v4Dev.blend` has no armature and no unresolved imported weight layer, so no Blender candidate weights were available or substituted. The creator-approved DAE transfer does not establish original Blender map ownership. Source fixtures, the accepted Body transfer artifact, the earlier failed candidate, and the previously accepted edited-controller outputs were not changed.

## User-reported NLG acceptance of the full-avatar transfer

Nikki reports that the exact `Test Output/Ruth2_CreatorApprovedTransfer_FullAvatar/Ruth2_CreatorApprovedTransfer_FullAvatar.dae` (SHA-256 `3D78068041FCEE35544D90E9DFD58D61ED3D2EA804F25265F5120E31A536D7F0`) uploaded to NLG and works rigged in-world. Nikki supplied a screenshot showing the avatar worn correctly. No upload date, region, or further test conditions are asserted.

The acceptance covers this exact Nexus-produced file. It used the explicitly approved DAE controller weights on geometry-matched Blender geometry, with the DAE controller binding and cross-source transfer reviewed and approved. This provenance does not establish original Blender map ownership. Independent parser/numerical validation is described above and remains a separate evidence level; the screenshot and in-world result are user-reported evidence. This does not establish universal Avastar compatibility, fitted-clothing compatibility, or complete Second Life Viewer parity. The offscreen UI results remain separate and do not constitute desktop visual validation.

## Canonical Second Life Viewer BVH target - implementation and validation (2026-12-20)

Motion now has a separate, explicitly selected animation skeleton generated from the pinned Second Life Viewer revision `6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7`. It contains the Viewer `avatar_skeleton.xml` 133 bone-joint hierarchy with one `mPelvis` root. The separate 26 collision-volume records are excluded. Motion clips may target this skeleton without binding or changing any mesh-controller rig; BVH export rejects a noncanonical or modified target, extra roots/joints, unsupported bone references, non-root translations, or curves belonging to another skeleton.

The BVH target names come from the same revision's Viewer aliases and are passed by the Viewer preview floater to `LLBVHLoader`; the root must resolve through the alias `hip` to `mPelvis`. The exporter writes the Viewer alias tokens, hierarchy offsets in inches, Z-up basis conversion, Viewer-required XYZ BVH rotation channels (the loader reverses their composition order internally), root translation channels, and a reference frame plus terminal sample. A neutral -> raised -> neutral two-second bilateral shoulder/elbow/wrist clip is available from Motion. BVH does not carry loop/ease metadata, constraints, scale, or joint priorities.

Independent `pybvh` parsing and sampled forward kinematics verify exactly one `hip` root, 133 unique joints, alias hierarchy, 24 fps / 50 frames / 2 seconds, bilateral hand rise and return, and the Viewer-basis root translation conversion. The reference skeleton is not retargeted from or substituted for the accepted Ruth2 DAE mesh-controller skeleton. The accepted DAE and its project were not used as the animation target. This is source-backed format validation, distinct from runtime evidence. Nikki later reported NLG playback acceptance of this exact BVH after removing her animation overrider; see the separate acceptance record below.

Focused BVH plus offscreen Motion-panel tests: **43 passed, 0 failed, 0 skipped**. Full standalone suite: **467 passed, 0 failed, 0 skipped** in 270.197 seconds. `compileall` and `git diff --check` completed successfully. The suite logged the existing intentional CPU-renderer fallback after a test shader compile failure; tests still passed.

The generated package is `Test Output/SL_Viewer_Canonical_ArmRaise_BVH_Test/`: `SL_Viewer_Canonical_ArmRaise.bvh` (SHA-256 `A0AAAE5D8D11087D22A363AC2ADF14E8BA931FC5C3DED7E9ECFAE44D5943A8FB`), `SL_Viewer_Canonical_ArmRaise.nexus` (SHA-256 `631F5D646DBD696CFF802643098DE52BF2E8EBE250AC8DF7EC8514589EF8DD30`), and `VERIFICATION.txt` (SHA-256 `5B9A88A99F8BFA2E4B1AFD4392B420F60F1D8B30CB8717446EAB361FF3B89C59`). The project was reopened before export and its target skeleton and clip matched the authored data exactly. Independent `pybvh` parsing found one `hip` root, 132 child joints, and all parent links matching the pinned Viewer hierarchy. Both parsed hand positions rose from `17.87401574` to `34.14949699` BVH units and returned to within `1e-6` units of neutral. Nikki's exact-file NLG playback report is recorded below.

## User-reported NLG playback acceptance of the canonical arm-raise BVH

Nikki reports that `Test Output/SL_Viewer_Canonical_ArmRaise_BVH_Test/SL_Viewer_Canonical_ArmRaise.bvh` worked in Northern Lights Grid after she took off her animation overrider (AO). This is user-reported in-world playback acceptance for this exact BVH file only. The file SHA-256 is `A0AAAE5D8D11087D22A363AC2ADF14E8BA931FC5C3DED7E9ECFAE44D5943A8FB`. No upload date, region, or additional playback conditions are asserted.

Keep this result distinct from independent `pybvh` parsing and sampled synthetic forward-kinematics checks, which validated the one-root `hip` hierarchy, 133 joints, frame timing, bilateral raised pose, and return to neutral; and from offscreen Motion-panel UI tests. This report does not establish acceptance of all BVH clips, skeletons, or Viewer configurations, and it is not `.anim` runtime acceptance. No direct runtime test in the Second Life Viewer is claimed.


## Canonical Viewer looping walk-in-place BVH test (2026-12-20)

Added a native Motion action for a one-second, 24 fps walk-in-place example on the separate pinned Viewer animation skeleton. It animates `mPelvis`, `mHipLeft/Right`, `mKneeLeft/Right`, and `mAnkleLeft/Right`; the BVH alias tokens are `hip`, `lThigh/rThigh`, `lShin/rShin`, and `lFoot/rFoot`. It uses no collision-volume joints, adds only a 0.012 m vertical pelvis bob, and has no horizontal root travel. The sampled endpoint matches the cycle start.

The independent `pybvh` parser confirmed one `hip` root, 133 unique joints, exact pinned hierarchy and aliases, Viewer channel order, 26 frames with the reference/terminal convention, 1/24 second frame spacing, and one second duration. Parsed FK confirmed visible alternating hips/knees plus ankle/foot movement and endpoint closure within `1e-6` BVH units. `.nexus` save/reopen preserved the canonical skeleton and clip exactly. This parser and synthetic pose evidence is separate from Nikki?s later user-reported NLG playback acceptance of this exact walk BVH, recorded below.

Focused BVH and offscreen Motion-panel tests: **45 passed, 0 failed, 0 skipped**. Full standalone suite: **469 passed, 0 failed, 0 skipped** in 317.931 seconds. `compileall` and `git diff --check` passed. The full run logged the existing CPU renderer fallback after a test shader compilation failure; all tests passed.

Output files under `Test Output/SL_Viewer_Looping_Walk_BVH_Test/`: `SL_Viewer_Looping_Walk.bvh` (SHA-256 `3CAE625B9C5B6D9B5D7DB8C9BE6CCA6A1E3BEF6E2F7E7480FC781EF0487840F2`), `SL_Viewer_Looping_Walk.nexus` (SHA-256 `B1705F62B93D224614B804CF4B618375EB929CDE33A563C9ED6103DC3870BBC9`), and `VERIFICATION.txt` (SHA-256 `A22A1FA36F09DFB097694D6D31D1BEF7B8086B9D48564FA1A1533B4A3FF43D9C`).


## User-reported NLG playback acceptance of the looping walk BVH

Nikki reports that `Test Output/SL_Viewer_Looping_Walk_BVH_Test/SL_Viewer_Looping_Walk.bvh` works in Northern Lights Grid. The file SHA-256 is `3CAE625B9C5B6D9B5D7DB8C9BE6CCA6A1E3BEF6E2F7E7480FC781EF0487840F2`. No additional upload conditions are asserted.

This user-reported in-world result applies to this exact BVH only. It is distinct from independent `pybvh` parsing, synthetic pose/FK validation, and offscreen Motion UI tests. The cycle's terminal pose matches its first motion sample, enabling seamless looping; BVH itself does not encode a loop flag, so looping is a separate upload setting. This does not claim acceptance of other clips, skeletons, or Viewer configurations, and does not establish `.anim` playback acceptance.


## Pinned avatar morph/driver evidence audit (2026-12-20)

Reviewed `nexus_studio/avatar_shape.py`, `nexus_studio/rigging.py`, `nexus_studio/data/avatar_shape_parameters.json`, and the focused shape tests against the project-pinned Second Life Viewer revision `6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7`. The derived JSON contains 672 catalog IDs, 359 driver edges, and 42 direct bone/collision transform records; every direct record has `body_surface_morph_supported: false`. A new XML-driver regression checks that the 359-edge graph is acyclic and each applicable source and target has one unambiguous range for female and male shape contexts. All edges can produce driven parameter values, but only 26 edges target one of the 42 modeled transforms. Parameter ranges do not provide missing visual effects.

The sibling NLG Viewer checkout supplied a candidate `avatar_head.llm`. Its bytes were compared against `indra/newview/character/avatar_head.llm` at pinned Viewer revision `6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7`: both are 1,665,493 bytes with SHA-256 `2cee010a3b15cff6e6489d34bed7fe6127167ce82fe98dadce49f6936231939e`. The exact pinned file is now tracked at `nexus_studio/data/viewer/avatar_head.llm` with its Second Life Viewer artwork notice and attribution in `licenses/SL_AVATAR_SHAPE_ATTRIBUTION.md`. Pinned `avatar_lad.xml` maps head parameter ID 20001 (`Big_Brow`) to the same-named sparse mesh target. `nexus_studio/viewer_morphs.py` parses base positions/normals/binormals/UVs, face indices, and sparse morph records, then applies this target's position, softened-normal, and UV deltas to copied arrays. The source mesh and original shape records remain unchanged.

At this recorded step the first morph slice was data-layer only; later sections below document its isolated preview integration and multi-mesh extension. Binormal deltas are retained by the parser but are not applied. Seam remapping, masked and synthesized physics morphs, broader driver appearance effects, and Viewer-derived end-to-end outputs remain unimplemented or unverified. No Viewer, grid, Avastar, installer, or release validation was performed.

Validation commands and results:

- `python -m unittest discover -s tests/standalone -p 'test_avatar_shape.py'` - **14 passed, 0 failed, 0 skipped**.
- `python -m unittest discover -s tests/standalone -p 'test_avatar_shape_xml.py'` - **14 passed, 0 failed, 0 skipped**.
- `git diff --check` - passed. No full suite, Viewer, grid, desktop, Avastar, or installer validation was performed.

Evidence needed to connect surface morphs to imported Avatar Studio geometry: an explicit, tested correspondence from an imported mesh to the exact Viewer mesh vertex order and compatible coordinate frame, plus reference outputs for the chosen morph and weight. Broader driver appearance behavior still needs its target payloads and parameter/material semantics.

Focused morph validation:

- `python -m unittest discover -s tests/standalone -p 'test_viewer_morphs.py' -v` — **2 passed**. The regression checks the exact pinned asset size/hash, 1,132 base vertices, 1,844 faces, 62 sparse `Big_Brow` entries, ID 20001 catalog mapping, half-weight position/UV change, normalized softened normal, immutable source arrays, and invalid target/weight rejection.


## Initial temporary pinned Viewer head reference preview (2026-12-20; superseded below)

At this recorded step Avatar Studio had an isolated preview mode for the bundled pinned Viewer head and the single `Big_Brow` target. The later section below supersedes that target and mesh scope. The immutable preview payload is built from copied morph arrays and contains only the reference identity, target ID/name, weight, positions, and faces. `project_reference_surface` uses the existing viewport camera projection but takes no `Scene` or object ID. While active, the canvas shows only the reference head, grid, and a visible “REFERENCE ONLY” banner; normal project geometry is hidden. Selection and scene-edit gestures are blocked. Middle/right drag and wheel navigation modify copied viewport states, not the saved viewport layout.

The mesh and temporary camera states are fields on the desktop window only. They are never added to a scene, operation history, recovery snapshot, project asset, or export input. Explicit close and Escape clear them. New/open project paths clear the preview before switching, and preview-build or rendering errors clear it. The UI regression cases compare scene dictionaries and saved/reopened project scene/layout data during the preview and after cancellation, and check cleanup after project switches and build errors.

No imported mesh is eligible: the available head-like avatar fixtures have mismatched vertex and face counts/topology, and none has a verified coordinate/index correspondence to the pinned head. This preview therefore does not deform or bind to imported geometry. No running Viewer output was compared. The application was launched with the isolated PySide6 environment for visual inspection; reference-only labeling, the temporary mesh, wheel zoom, close, and Escape were observed. Middle/right drag pan/orbit were exercised by synthesized Qt mouse events in the offscreen regression test; the available desktop automation did not support manually issuing those button drags. No Viewer, grid, Avastar, desktop acceptance, installer, or release validation is claimed.

Validation commands and results:

- `C:\src\.aurora-nexus-ui-test-env\Scripts\python.exe -m unittest discover -s tests/standalone -p 'test_avatar_shape_ui.py' -v` with `QT_QPA_PLATFORM=offscreen` - **7 passed, 0 failed, 0 skipped**, including saved-project equality, synthesized pan/orbit and blocked scene-edit drags, temporary camera state, cancel, project-switch, and build-error cleanup.
- `C:\src\.aurora-nexus-ui-test-env\Scripts\python.exe -m unittest discover -s tests/standalone -p 'test_viewer_morphs.py' -v` - **3 passed**.
- `C:\src\.aurora-nexus-ui-test-env\Scripts\python.exe -m unittest discover -s tests/standalone -p 'test_avatar_shape.py' -v` - **14 passed**.
- `C:\src\.aurora-nexus-ui-test-env\Scripts\python.exe -m unittest discover -s tests/standalone -p 'test_avatar_shape_xml.py' -v` - **14 passed**.
- Environment: existing isolated `C:\src\.aurora-nexus-ui-test-env` based on CPython 3.11.9, with pinned `PySide6-Essentials==6.12.1` from `requirements-standalone-ui.txt`; no project dependency pins changed. The first Qt-backed run exposed a UI startup lookup defect: Big_Brow ID 20001 is in the pinned parameter catalog, not the direct-transform map. The reference weight control now reads that catalog entry. The lifecycle test fixture also now uses valid UUID project IDs.
- `git diff --check` - passed.


## Pinned standard Viewer mesh reference previews (2026-12-20)

Avatar Studio's reference-only preview now supports seven standard LOD 0 mesh files, each selected and displayed separately. The exact source-derived parameter IDs, names, ranges, defaults, payload names, geometry counts, and byte hashes are in `nexus_studio/data/viewer/reference_mesh_catalog.json`.

| Pinned mesh | Vertices | Faces | Supported unique names | Parameter IDs |
| --- | ---: | ---: | ---: | ---: |
| `avatar_head.llm` | 1,132 | 1,844 | 92 | 94 |
| `avatar_hair.llm` | 627 | 1,020 | 47 | 47 |
| `avatar_eyelashes.llm` | 48 | 46 | 33 | 33 |
| `avatar_upper_body.llm` | 2,211 | 3,688 | 26 | 27 |
| `avatar_lower_body.llm` | 977 | 1,654 | 19 | 19 |
| `avatar_eye.llm` | 145 | 272 | 1 | 4 |
| `avatar_skirt.llm` | 182 | 294 | 12 | 12 |

The supported set totals 230 unique mesh/name pairs and 236 mesh-specific parameter IDs. ID 664 `Pop_Eye` is resolved from per-mesh pinned `avatar_lad.xml` entries: head range `[-1.3, 1.3]`, eyelash range `[-2, 2]`. It is no longer treated as globally ambiguous. Exact names and IDs are enumerated in the JSON catalog.

The pinned Viewer source was read from revision `6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7`. Its `indra/newview/character/avatar_lad.xml` is 354,436 bytes with SHA-256 `ace7a7aebac5bee593d2ec2f5a487404cf53859e54537d00e53173c8fa1ee2cd`. The sibling NLG Viewer checkout's `avatar_lad.xml` differs in bytes and was not used to derive mappings. Its seven LOD 0 `.llm` files were each byte-compared with the same-named pinned Viewer file before being copied into the Nexus checkout. Their individual SHA-256 values are recorded in the JSON catalog and `licenses/SL_AVATAR_SHAPE_ATTRIBUTION.md`; runtime preview loading also checks size and SHA-256 against the catalog.

Seven payloads named in the pinned `morph_masks` section are excluded: `Displace_Hair_Facial`, `Displace_Loose_Upperbody`, `Shirtsleeve_flair`, `Displace_Loose_Lowerbody`, `Leg_Longcuffs`, `Leg_Pantflair`, and `Low_Crotch`. Their masks are dynamic baked-region alpha composites, not standalone images embedded in the XML or LLM payload. Other payloads without an exact same-mesh `param_morph` record are not selectable. Each selected target applies to copied arrays from one pinned mesh. The preview stays outside project scenes, undo, recovery, save and export. There is no imported-mesh vertex or coordinate correspondence, so imported project geometry is not morphed. Mesh combinations, seam remapping, baked-mask effects, physics morphs, broader appearance drivers, Viewer parity, and in-world acceptance remain unsupported or unverified.

Focused validation used the existing isolated environment `C:\src\.aurora-nexus-ui-test-env` (CPython 3.11.9, pinned `PySide6-Essentials==6.12.1` from `requirements-standalone-ui.txt`; no global installation or dependency pin changes):

- `$env:QT_QPA_PLATFORM='offscreen'; & 'C:\src\.aurora-nexus-ui-test-env\Scripts\python.exe' -m unittest discover -s tests/standalone -p 'test_viewer_morphs.py' -v` - **7 passed, 0 failed, 0 skipped**. Covers all seven verified assets and expected payload counts, hash checks, mesh-specific ID/range mapping, a hair payload application, invalid/masked targets, and detached projection.
- `$env:QT_QPA_PLATFORM='offscreen'; & 'C:\src\.aurora-nexus-ui-test-env\Scripts\python.exe' -m unittest discover -s tests/standalone -p 'test_avatar_shape_ui.py' -v` - **8 passed, 0 failed, 0 skipped**. Covers head-to-hair-to-head selection and weights, unchanged scene/layout/dirty and saved-project data, close/Escape, project switching, cached-frame cleanup, and build-error cleanup.
- `git diff --check` - passed.

No Viewer output, Viewer parity, in-world/grid acceptance, Avastar acceptance, or installer validation was performed.

### Pinned standard Viewer LOD 1 reference previews (2026-12-20)

Five LOD 1 face-only assets were fetched from pinned Viewer revision
`6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7` and recorded separately in
`nexus_studio/data/viewer/reference_mesh_catalog.json`. Each file's byte count
and SHA-256 match the raw pinned source file. The matching `avatar_lad.xml`
LOD 1 `<mesh>` entry has an explicit `reference` attribute to the LOD 0 source
listed below. Viewer `LLPolyMeshSharedData::setupLOD` shares the referenced
base coordinate, normal, binormal, UV, and skin arrays while keeping this LOD's
own face list. Nexus therefore parses the LOD file's independent faces and
uses only the exact declared base's copied vertex arrays and morph mapping; it
does not infer vertex correspondence. These LOD1 assets have no morph payload
of their own.

| LOD 1 file | Explicit XML reference | Vertices from reference | LOD 1 faces | Bytes | SHA-256 |
| --- | --- | ---: | ---: | ---: | --- |
| `avatar_head_1.llm` | `avatar_head.llm` | 1,132 | 1,290 | 7,875 | `2dd607f388b4b39698c8dfb7e2c269cbfadd059075ca81ac1547f5d3d5f92955` |
| `avatar_hair_1.llm` | `avatar_hair.llm` | 627 | 816 | 5,031 | `dd2d764f2e1ba0217530e3ae2c5bb5e48ca891e0439463b8bc919dfbd2c3924b` |
| `avatar_lower_body_1.llm` | `avatar_lower_body.llm` | 977 | 1,158 | 7,083 | `e2387b3f7d62f91c93ea882e9305e49f30aac1faf86bf8a8db296ac030bff7e6` |
| `avatar_skirt_1.llm` | `avatar_skirt.llm` | 182 | 294 | 1,899 | `65750cfb86580d7ef52e1dc24fd546b55da211f4ddb658c98c50330f9fdf3f90` |
| `avatar_upper_body_1.llm` | `avatar_upper_body.llm` | 2,211 | 2,582 | 15,627 | `66ae869e8365c9e546905a5b30853ffad153f3531d3e6b9f320889f6ffd5f496` |

The exact `avatar_eye_1.llm` asset exists at the pinned revision, but its XML
entries have no `reference` attribute and their `param_morph` nodes are empty.
No eye vertex mapping or morph payload was inferred, so it is not selectable.
The pinned revision has no `avatar_eyelashes_1.llm` file or XML entry; it is
also unsupported. LOD 0 mappings and existing partial-weight source-formula
evidence are unchanged. No Viewer output, parity, or in-world result is claimed.

Focused tests in the existing isolated PySide6 environment
`C:\src\.aurora-nexus-ui-test-env` (CPython 3.11.9,
`PySide6-Essentials==6.12.1`):

- `$env:QT_QPA_PLATFORM='offscreen'; & 'C:\src\.aurora-nexus-ui-test-env\Scripts\python.exe' -m unittest discover -s tests/standalone -p 'test_viewer_morphs.py' -v` — **11 passed, 0 failed, 0 skipped**. Covers hashes/sizes, explicit references, LOD index bounds, payload mapping/application and the existing source-formula checks.
- `$env:QT_QPA_PLATFORM='offscreen'; & 'C:\src\.aurora-nexus-ui-test-env\Scripts\python.exe' -m unittest discover -s tests/standalone -p 'test_avatar_shape_ui.py' -v` — **9 passed, 0 failed, 0 skipped**. Includes LOD1 selection/application, unchanged scene/layout/save data, Escape cleanup, and project-switch cleanup.
- `git diff --check` — passed.

### Pinned standard Viewer LOD 2 reference previews (2026-12-20)

Pinned `avatar_lad.xml` at revision `6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7`
declares explicit LOD 2 `reference` attributes for head, hair, upper body,
lower body, and skirt. Five matching face-only assets were fetched from that
revision and byte-verified by size and SHA-256. Each is a separate selector
entry and catalog mesh; its faces are validated against only the explicitly
referenced LOD 0 vertex data. Morph parameter mappings are resolved only
through that declared reference, and are applied to copied arrays. No LOD2
morph payload is claimed.

| LOD 2 file | Explicit XML reference | Referenced vertices | Faces | Bytes | SHA-256 |
| --- | --- | ---: | ---: | ---: | --- |
| `avatar_head_2.llm` | `avatar_head.llm` | 1,132 | 590 | 3,675 | `9994e6b26a71deeefb59c808b8f5591faaef66c3d06b4d8c1444ba233074a281` |
| `avatar_hair_2.llm` | `avatar_hair.llm` | 627 | 521 | 3,261 | `963a6cf56b4095ab0e26fce2a7af62deb1e2df42d4007f2b0b52c562f36ea036` |
| `avatar_lower_body_2.llm` | `avatar_lower_body.llm` | 977 | 662 | 4,107 | `da9491afa47610692b8201daec15752dfb4ca2a6b0eec191ab819e699a393a77` |
| `avatar_skirt_2.llm` | `avatar_skirt.llm` | 182 | 236 | 1,551 | `31b543a5ce7d5697717fdb73b742cd02d07ffeb0ade83d6541f0335168d8118e` |
| `avatar_upper_body_2.llm` | `avatar_upper_body.llm` | 2,211 | 1,476 | 8,991 | `594a186a8806232ce04f1aba2aefdbd597e02182110d3d923623d6f0d6fde5a2` |

Pinned XML has no eye LOD2 file or reference and no eyelashes LOD2 asset or
mesh entry; neither mapping is inferred or exposed. Existing eyes/eyelashes
LOD0 and supported LOD1 records remain as previously recorded. Morph evidence
remains limited to the source-formula comparison; no Viewer output, parity, or
in-world result is claimed.

Focused validation used the existing isolated PySide6 environment
`C:\src\.aurora-nexus-ui-test-env` (CPython 3.11.9,
`PySide6-Essentials==6.12.1`):

- `$env:QT_QPA_PLATFORM='offscreen'; & 'C:\src\.aurora-nexus-ui-test-env\Scripts\python.exe' -m unittest discover -s tests/standalone -p 'test_viewer_morphs.py' -v` — **12 passed, 0 failed, 0 skipped**. Includes LOD1 and LOD2 asset hash/size checks, explicit reference and index-bound checks, payload selection/application, plus existing source-formula cases.
- `$env:QT_QPA_PLATFORM='offscreen'; & 'C:\src\.aurora-nexus-ui-test-env\Scripts\python.exe' -m unittest discover -s tests/standalone -p 'test_avatar_shape_ui.py' -v` — **9 passed, 0 failed, 0 skipped**. Includes LOD selection, temporary application, unchanged project/save data, Escape and project-switch cleanup.
- `git diff --check` — passed.

### Single-morph math compared with pinned Viewer source (2026-12-20)

The branch's pre-change `apply_viewer_morph` implementation was compared with
a small source-level reference harness translating pinned Viewer
`LLPolyMesh::initializeForMorph` and `LLPolyMorphTarget::apply`, from a neutral
base and one selected morph. At each sparse index the harness applies the
weight-scaled position delta, adds `normal_delta * weight * 0.65` to the base
scaled normal and normalizes it, and applies the weight-scaled UV delta. This
matches the pinned code's neutral-base, single-morph path. It does not emulate
Viewer SIMD `normalize3fast` bit-for-bit, sequential morph accumulation, skin or
joint deformation, masked weights, or baked textures. It is not an output
comparison with a running Viewer.

The regression uses all seven exact catalog mesh/name targets at an interior
partial weight, and checks both mesh-specific ID 664 `Pop_Eye` mappings:

| Mesh | ID / morph | Weight | Sparse indices |
| --- | --- | ---: | ---: |
| `avatar_head.llm` | 872 / `Arced_Eyebrows` | 0.37 | 26 |
| `avatar_hair.llm` | 149 / `Bangs_Back_Down` | 0.74 | 74 |
| `avatar_eyelashes.llm` | 58 / `Blink_Left` | 0.37 | 13 |
| `avatar_upper_body.llm` | 104 / `Big_Belly_Torso` | 0.37 | 148 |
| `avatar_lower_body.llm` | 156 / `Big_Belly_Legs` | 0.37 | 94 |
| `avatar_eye.llm` | 679 / `Eyeball_Size` | -0.1205 | 145 |
| `avatar_skirt.llm` | 849 / `skirt_belly` | 0.37 | 129 |
| `avatar_head.llm` | 664 / `Pop_Eye`, range [-1.3, 1.3] | -0.338 | 251 |
| `avatar_eyelashes.llm` | 664 / `Pop_Eye`, range [-2, 2] | -0.52 | 45 |

For all vertices and the three checked channels, maximum absolute differences
from the source-level formula were: position `0.0`, normal
`3.368952372628797e-08`, UV `0.0`. Assertions use absolute tolerance `1e-7`.
The input `ViewerMesh` position, normal and UV tuples retain object identity and
values after each application. No discrepancy warranting a source change was
found. These results validate the implemented neutral-base formula against
the source translation; they do not establish Viewer parity or rendered output
equivalence.

Pinned implementation references at revision
`6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7`:

- `indra/llappearance/llpolymorph.cpp`, SHA-256
  `c589ea52c67354bbd1389d34bed7fe6127167ce82fe98dadce49f6936231939e`:
  `NORMAL_SOFTEN_FACTOR` at line 42 and morph application at line 542.
- `indra/llappearance/llpolymesh.cpp`, SHA-256
  `ebe99549e9c4207a806e55e2361aa54b3e2f6ce5ab0440d39269dee5313b12a8`:
  neutral morph-array initialization at line 983.

Validation in the existing isolated `C:\src\.aurora-nexus-ui-test-env`
(CPython 3.11.9, `PySide6-Essentials==6.12.1`):

- `$env:QT_QPA_PLATFORM='offscreen'; & 'C:\src\.aurora-nexus-ui-test-env\Scripts\python.exe' -m unittest discover -s tests/standalone -p 'test_viewer_morphs.py' -v` — **8 passed, 0 failed, 0 skipped**.
- `$env:QT_QPA_PLATFORM='offscreen'; & 'C:\src\.aurora-nexus-ui-test-env\Scripts\python.exe' -m unittest discover -s tests/standalone -p 'test_avatar_shape_ui.py' -v` — **8 passed, 0 failed, 0 skipped**.

### Runtime Viewer output availability check (2026-12-20)

No numerical arrays from a running Viewer were produced in this environment.
The pinned C++ source was inspected, but the inspected workspaces contain no
build of revision `6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7` or configured local
checkout/build for that revision. The NLG checkout is Rust, with the live
`scene::morph::morphed` path available in source, but it has no `target` build
output or executable in the inspected checkout/build directory. `cargo`,
`rustc`, CMake, and MSVC `cl` are unavailable on PATH, so that source path could
not be compiled or invoked here. The NLG implementation is itself a translated
and modified Viewer implementation; it was not used as a substitute runtime
oracle.

The seven NLG `.llm` files do byte-match the pinned meshes, but NLG's bundled
`avatar_lad.xml` is different (371,349 bytes, SHA-256
`33e0a61703cd757e641adb8e0a0a336357daf103cb774653c9391e4264da2d28`, compared
with the pinned XML hash above). The available installed Firestorm executable
reports version `7.2.5.81788` in `build_data.json`; no evidence ties that binary
to the pinned source revision, and this check did not have an interface to
export its intermediate geometry deterministically. It was not used for
comparison.

Blocker: a runtime output comparison needs either a build of the exact pinned
Viewer source exposing neutral-base morph arrays, or an available NLG Rust
toolchain plus a harness that feeds the exact pinned `avatar_lad.xml` and mesh
bytes through its live `morphed` implementation. Until then, the claim remains
limited to the source-level formula comparison above. No test result or
implementation claim changed in this check; the focused Python tests were
rerun and passed as recorded above.

### Investigation of the seven mask-dependent morphs (2026-12-20)

The authoritative source checked was Second Life Viewer revision
`6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7`. Its pinned
`indra/newview/character/avatar_lad.xml` is 354,436 bytes, SHA-256
`ace7a7aebac5bee593d2ec2f5a487404cf53859e54537d00e53173c8fa1ee2cd` (same
hash as `nexus_studio/data/viewer/reference_mesh_catalog.json`). Its seven
`morph_mask` entries set region/layer associations: head/facialhair for
`Displace_Hair_Facial`, upper_body/upper_clothes for `Displace_Loose_Upperbody`
and `Shirtsleeve_flair`, and lower_body/lower_pants for the other four.
`invert` is omitted for all seven, so the XML parser default is false.

Pinned runtime source establishes that these associations do not name a baked
mask asset. `llavatarappearance.cpp` parses region, layer, morph name and
optional invert, maps region to the baked texture set, and registers the morph.
`lltexlayer.cpp` `LLTexLayerSet::gatherMorphMaskAlpha` clears output alpha to
255, gathers alpha from active layers, then renders/resets alpha-mask texture
state. The `upper_clothes` and `lower_pants` XML layers use local textures
`upper_shirt` and `lower_pants`; those wearable images are not included as exact
pinned fixtures. The `facialhair` layer includes `head_hair.tga` with
`file_is_mask="false"` and driven facial-hair alpha parameters. The layer alpha
is dependent on avatar/wearable layer state; an individual clothing or
facial-hair texture ingredient is not the resulting mask.

`llvoavatar.cpp` applies the resulting region alpha to each registered masked
morph. `llpolymorph.cpp` `LLPolyVertexMask::generateMask` samples the final
alpha component at each sparse morph vertex's UV-derived pixel coordinate,
normalizes byte alpha to 0..1, applies optional inversion, then caches weights.
The morph's sparse position, normal, binormal, UV and clothing deltas are scaled
by those per-vertex weights. Therefore treating these payloads as unmasked, or
substituting a guessed mask texture, changes their behavior.

Fetched pinned runtime source hashes:

- `indra/llappearance/llavatarappearance.cpp`: SHA-256
  `91403fe08eaf4a0f16525aa95b2d2edb153828b4a0a35bff5c1e8c08825abbab`
- `indra/llappearance/lltexlayer.cpp`: SHA-256
  `82df77ca1794d855e091eaa74a9cc4d0a88707355635bc162a3f8ffa7d6a97b9`
- `indra/llappearance/llpolymorph.cpp`: SHA-256
  `c589ea52c67354bbd1389d34bed7fe6127167ce82fe98dadce49f6936231939e`
- `indra/newview/llvoavatar.cpp`: SHA-256
  `f852e00818aaa612603a64aa40c300cfc4829c15847eccce8f50b237f3d75e1a`

The sibling NLG checkout is at `1946c189710655d891d46488918f31deb84a8be7`;
its `avatar_lad.xml` differs from the pinned file, and its bake directory
contains TGA ingredients (including facial-hair and clothing alpha images).
Those local files were not established as byte-identical inputs from the
pinned revision or as final per-avatar baked composites. The inspected NLG
candidate TGA SHA-256 values were:

| NLG candidate | Bytes | SHA-256 |
| --- | ---: | --- |
| `facehair_chincurtains_alpha.tga` | 34,610 | `a855d69630f404ea71a95c8df9a9c32a64e226514973296928a782a33c596b54` |
| `facehair_moustache_alpha.tga` | 14,017 | `b373c83536c7f2bbb3456b615a9ce5c8826e3ee11af0cc2dccd094070bc6be24` |
| `facehair_sideburns_alpha.tga` | 27,328 | `2c530eeae1dd16ea512080fb2245409dfdc6fab037ad73253256350e66ef681d` |
| `facehair_soulpatch_alpha.tga` | 11,277 | `edbdd8ceedb7edba67e4fe542e949536737e29786dddbc84ffa8506fa678e79d` |
| `jacket_length_lower_alpha.tga` | 9,768 | `e6f7c87f356258c317d49a4e9b28f6a64893c136cb10fd39fbb18999c7282a66` |
| `jacket_length_upper_alpha.tga` | 14,617 | `2d40a4c818a05c3112c8185c9ac5fe96a6cc1675722ec73ee310e1a3d5d55801` |
| `pants_length_alpha.tga` | 26,843 | `dcbdfd9be0fe0ee3948f18681ec3076b060dac9be4ab90ee24ba29cdb06fd23b` |
| `shirt_sleeve_alpha.tga` | 72,196 | `363654ffdd35d80f42c13e13c834d349e925210b940a2abfe97c2d9f833eb359` |

`head_alpha.tga` was also inspected (6,066 bytes, SHA-256
`6b8b7d9bc4dd54f6b2a1d977875f02d00e687608749089fa7a504531718cf877`). Their
asset-level pinned provenance and applicable license path were not established
from the inspected project records. No mask image was copied or added, so
there is no new asset attribution/license claim. Existing Linden artwork
attribution remains in `licenses/SL_AVATAR_SHAPE_ATTRIBUTION.md`.

Blocker: exact pinned wearable local texture inputs and active layer/alpha
parameter state needed to generate expected composite pixels are unavailable.
Without those, no Viewer-derived per-vertex expected mask weights can be
produced for faithful regression tests. The seven payloads remain excluded; no
source behavior or reference asset was changed.

Validation in existing isolated environment `C:\src\.aurora-nexus-ui-test-env`
(CPython 3.11.9, `PySide6-Essentials==6.12.1`, no dependency changes):

- `$env:QT_QPA_PLATFORM='offscreen'; & 'C:\src\.aurora-nexus-ui-test-env\Scripts\python.exe' -m unittest discover -s tests/standalone -p 'test_viewer_morphs.py' -v` — **7 passed, 0 failed, 0 skipped**.
- `$env:QT_QPA_PLATFORM='offscreen'; & 'C:\src\.aurora-nexus-ui-test-env\Scripts\python.exe' -m unittest discover -s tests/standalone -p 'test_avatar_shape_ui.py' -v` — **8 passed, 0 failed, 0 skipped**.
- `git diff --check` — passed.


### Pinned Viewer LOD 3 reference previews (2026-12-20)

The authoritative mesh list and base mappings come from pinned Second Life
Viewer revision `6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7`'s
`indra/newview/character/avatar_lad.xml` (354,436 bytes, SHA-256
`ace7a7aebac5bee593d2ec2f5a487404cf53859e54537d00e53173c8fa1ee2cd`). Its
LOD 3 entries explicitly map head, hair, upper body, lower body, and skirt to
their corresponding LOD 0 vertex meshes. No eye or eyelashes LOD 3 entry with
an explicit reference is present. The five exact mesh payloads were fetched
from that pinned source and stored unmodified; parser validation confirmed
their separate face sets and indices against the declared LOD 0 vertex counts:

| Asset | Reference | Faces | Bytes | SHA-256 |
| --- | --- | ---: | ---: | --- |
| `avatar_head_3.llm` | `avatar_head.llm` | 277 | 1,797 | `877049a7ddaabce74e5bed4414aa13085c71c06b13502374bb90e520be72d1cd` |
| `avatar_hair_3.llm` | `avatar_hair.llm` | 285 | 1,845 | `8e8414703f8800129215e01c90b3ab1827b682c8dcc2b29349df5ebc0e231bcf` |
| `avatar_upper_body_3.llm` | `avatar_upper_body.llm` | 737 | 4,557 | `e50e97d1a03928f1e5ebabd2737d25d030885296a48e7aa0fea6055f21ada680` |
| `avatar_lower_body_3.llm` | `avatar_lower_body.llm` | 330 | 2,115 | `d4283f20871fdea044d0602089e7717d7a481187885c23c5cc6d4eee24852eba` |
| `avatar_skirt_3.llm` | `avatar_skirt.llm` | 176 | 1,191 | `232f11049767ecc3191a0d43075b2d514562669ab724dc8b62355adf544b0069` |

Catalog records, selector entries, and face-only assets remain per LOD. Morph
selection resolves through each explicit LOD 0 reference and applies to copied
LOD 0 arrays; the selected LOD contributes its own face list. No imported mesh
is targeted. The LOD 3 morph preview test checked each mesh with a partial
weight and confirmed its output positions equal the referenced LOD 0 preview,
while its mesh name and face set remain LOD 3-specific. This checks the
existing source-formula path only; no running Viewer output was compared, and
there is no Viewer parity or in-world acceptance claim.

Validation used isolated environment `C:\src\.aurora-nexus-ui-test-env`
(CPython 3.11.9, `PySide6-Essentials==6.12.1`), offscreen Qt, with no dependency
pin changes:

- `$env:QT_QPA_PLATFORM='offscreen'; & 'C:\src\.aurora-nexus-ui-test-env\Scripts\python.exe' -m unittest discover -s tests/standalone -p 'test_viewer_morphs.py' -v` - **13 passed, 0 failed, 0 skipped**.
- `$env:QT_QPA_PLATFORM='offscreen'; & 'C:\src\.aurora-nexus-ui-test-env\Scripts\python.exe' -m unittest discover -s tests/standalone -p 'test_avatar_shape_ui.py' -v` - **9 passed, 0 failed, 0 skipped**. The project-switch case opened an LOD 3 reference preview, then confirmed temporary state cleared and replacement scene data stayed unchanged.
- `git diff --check` - passed.


### Assembled reference-avatar preview assessment (2026-12-20)

No assembled preview was added. Source inspection used pinned Viewer revision
`6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7`:

- `avatar_lad.xml` (354,436 bytes, SHA-256
  `ace7a7aebac5bee593d2ec2f5a487404cf53859e54537d00e53173c8fa1ee2cd`)
  declares mesh types and LOD files. Its nonzero-LOD `reference` attributes
  identify the LOD 0 vertex source; they do not provide a complete assembled
  transform or wearable visibility state.
- `avatar_skeleton.xml` (43,221 bytes, SHA-256
  `adf352f0f4a65f19cbfd4665fc71c0450bc0a23a489ac6eb52987e343f221e19`)
  defines joint transforms including `mSkull`, `mEyeLeft`, and `mEyeRight`.
  `llavatarappearance.cpp` (74,167 bytes, SHA-256
  `91403fe08eaf4a0f16525aa95b2d2edb153828b4a0a35bff5c1e8c08825abbab`,
  `loadSkeletonNode`) parents head, eyelashes, upper body, lower body, and skirt
  mesh joints under the avatar root, hair under `mSkull`, and left/right eye
  meshes under their corresponding eye joints.
- The pinned base mesh headers contain different stored positions: head, hair,
  upper body, lower body, and skirt report `(0, 9, 0)`; eye and eyelashes
  report `(0, 0, 0)`. All have zero rotation and unit scale. Viewer
  `llavatarjointmesh.cpp` (12,332 bytes, SHA-256
  `a7c41ad9a1a5aa5a21294e32dd702f350705d7127501f66450910cd94af0d561`)
  assigns each mesh header transform to its mesh joint and resolves joint names. The
  weighted draw path uploads skeleton palette matrices multiplied by live GL
  modelview; source does not show the mesh-joint matrix composed into that
  palette. `llpolymesh.cpp` (43,768 bytes, SHA-256
  `ebe99549e9c4207a806e55e2361aa54b3e2f6ce5ab0440d39269dee5313b12a8`)
  confirms LODs share the referenced LOD 0 coordinate, normal, UV, and weight
  arrays while retaining their own faces.
- `llvoavatar.cpp` (441,794 bytes, SHA-256
  `f852e00818aaa612603a64aa40c300cfc4829c15847eccce8f50b237f3d75e1a`)
  includes avatar-state visibility behavior such as hair/skirt hiding; the
  skirt's texture handling also depends on whether a skirt wearable is active.

The existing `parse_viewer_llm` skips the stored mesh transform, per-vertex
weight fields, and joint-name records. The temporary viewport applies morphs
to copied arrays but does not reproduce Viewer skeleton skinning or wearable
visibility. Thus a correct assembly cannot be established by concatenating or
placing the current parsed arrays. No mesh was assembled and no placement was
inferred. The current separate one-mesh reference preview remains unchanged.

The existing focused tests were rerun in isolated environment
`C:\src\.aurora-nexus-ui-test-env` (CPython 3.11.9,
`PySide6-Essentials==6.12.1`, offscreen Qt):

- `$env:QT_QPA_PLATFORM='offscreen'; & 'C:\src\.aurora-nexus-ui-test-env\Scripts\python.exe' -m unittest discover -s tests/standalone -p 'test_viewer_morphs.py' -v` - **13 passed, 0 failed, 0 skipped**.
- `$env:QT_QPA_PLATFORM='offscreen'; & 'C:\src\.aurora-nexus-ui-test-env\Scripts\python.exe' -m unittest discover -s tests/standalone -p 'test_avatar_shape_ui.py' -v` - **9 passed, 0 failed, 0 skipped**. Existing coverage confirms single-mesh cancellation, project-switch cleanup, and unchanged scene/save data; it does not test assembled placement because assembly is blocked.
- `git diff --check` - passed.


### Pinned LLM transform and skin metadata parsing (2026-12-20)

`parse_viewer_llm` now preserves the mesh header position, rotation, stored
rotation-order byte, and scale; the detail-UV flag and values; per-vertex
weight floats; joint names; geometry/morph arrays; and the SHA-256 of the
source bytes. `pinned_viewer_mesh` continues to require catalog-matching byte
size and SHA-256 before returning a mesh, so the metadata used by the app has
pinned asset provenance. The LOD face parser now preserves its own header
transform, flags, and source hash. LOD face files do not contain their own vertex weight arrays or joint-name
list. Viewer `setupLOD` shares the referenced LOD 0 coordinate and weight
arrays; the base mesh retains the joint-name records used by its skin path.

The pinned Viewer reader `indra/llappearance/llpolymesh.cpp` at revision
`6ecec6386d172cf074d7b5ee7cf7ce41a4f3f7d7` (SHA-256
`ebe99549e9c4207a806e55e2361aa54b3e2f6ce5ab0440d39269dee5313b12a8`) reads the stored header fields,
then reads one float weight record per base vertex and fixed 64-byte joint
names when the weight flag is set. It reads but overrides the stored rotation
order to zero before constructing the mesh rotation. Nexus retains the stored
byte and does not apply these fields to preview geometry. Weight floats are
retained as read; this increment does not interpret them as a deformation
formula or apply skinning.

Exact pinned LOD 0 metadata was checked through the catalog-hash-verifying
loader:

| Asset | Stored position | Vertex weight floats | Joint names |
| --- | --- | ---: | ---: |
| `avatar_head.llm` | `(0, 9, 0)` | 1,132 | 2 |
| `avatar_hair.llm` | `(0, 9, 0)` | 627 | 2 |
| `avatar_eyelashes.llm` | `(0, 0, 0)` | 48 | 1 |
| `avatar_upper_body.llm` | `(0, 9, 0)` | 2,211 | 12 |
| `avatar_lower_body.llm` | `(0, 9, 0)` | 977 | 7 |
| `avatar_eye.llm` | `(0, 0, 0)` | 0 (weight flag clear) | 0 |
| `avatar_skirt.llm` | `(0, 9, 0)` | 182 | 6 |

All seven pinned assets have zero stored rotation, stored rotation-order byte
zero, unit scale, and no detail UV payload. Existing LOD 1-3 assets retain
separate header transforms and hashes; their face payloads remain separate.

Parser bounds and malformed-data checks cover invalid header flags, truncated
records, nonfinite transforms/weights, joint counts above 256, and empty or
non-ASCII joint names. Added tests also verify the exact pinned metadata,
source hashes, different stored-position groups, and LOD header provenance.
No preview code path consumes the new metadata, and no assembly or skin
deformation was added. The effective Viewer meaning of its weight floats is
not claimed here beyond the pinned reader's field layout; the stored rotation
order is explicitly ignored by the pinned reader.

Validation used isolated environment `C:\src\.aurora-nexus-ui-test-env`
(CPython 3.11.9, `PySide6-Essentials==6.12.1`, offscreen Qt):

- `$env:QT_QPA_PLATFORM='offscreen'; & 'C:\src\.aurora-nexus-ui-test-env\Scripts\python.exe' -m unittest discover -s tests/standalone -p 'test_viewer_morphs.py' -v` - **16 passed, 0 failed, 0 skipped**.
- `$env:QT_QPA_PLATFORM='offscreen'; & 'C:\src\.aurora-nexus-ui-test-env\Scripts\python.exe' -m unittest discover -s tests/standalone -p 'test_avatar_shape_ui.py' -v` - **9 passed, 0 failed, 0 skipped**.
- `git diff --check` - passed.
