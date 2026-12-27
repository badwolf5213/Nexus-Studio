# Import and Export

## Open a file from another program

Choose **File > Import Model…**. Nexus opens FBX, BLEND, DAE, glTF, GLB, Maya ASCII (.ma), OBJ, STL and 3DS files. You do not need the other program.

Not everything in every file comes across. For example, modifiers in a Blender file are not used.

## Save for another program

These are all in the **File** menu:

| Choose | For |
|---|---|
| **Export OpenSim COLLADA (.dae)…** | Uploading with a Viewer |
| **Export FBX (.fbx)…** | 3ds Max, Maya, Blender and Unity |
| **Export OBJ…** | Most 3D programs |
| **Export STL…** | Programs that only need the form |

Pictures are saved beside a DAE file. Keep them together.

## Get a model ready for upload

A model in-world needs simpler versions for far away (LOD) and a shape that avatars bump into (physics).

First [check your model](Editing-Models.md#check-and-repair-a-model) for holes and other mistakes. Then:

1. Select your model.
2. At the bottom of the right column, click **Nexus**, then open **LOD and Physics**.
3. Click **Make LOD and Physics**. You also see an estimate of the land impact.
4. Click **Export for Upload…** and choose a folder.
5. In your Viewer, upload the model and pick the files Nexus made for each level.

### Choose the main prim

When you upload several parts together, they become one linked object, and one part is its main (root) prim. For a house that is usually the floor.

1. Select only the floor.
2. Open the **Nexus** tab and click **Make Main Prim**. Or click the floor with the right mouse button and choose it there. The Scene Explorer shows **[Main]** behind its name.
3. Select all parts and export them as COLLADA.

You choose it once; it is saved with your project. Every group can have its own. Without a choice, a part that all others are linked to in Nexus is used. In the file, the name of the main prim may start with **A-**, because Firestorm goes by the names.

Nexus does not upload anything itself. Your Viewer and grid decide the final land impact and cost.

## Live Mesh

Live Mesh is meant to show your model in the Viewer while you work, on your own computer only. It is under **Nexus > Live Mesh**. The connection with a Viewer has not been confirmed yet, so do not count on it.
