# Nexus Studio

<p align="center">
  <img src="build_files/nexus_studio/branding/Nexus_Banner.png" alt="Nexus Studio: Imagine it. Create it. Bring it to life." width="520">
</p>

Nexus Studio is a 3D creation program for people who build for virtual worlds such as OpenSim and Second Life. You can make homes, furniture, vehicles, clothing and more. It works much like 3ds Max, and it is meant to be easy for beginners.

It is a program of its own and does not need Blender or any other 3D program. Aurora Systems develops it.

## Where it stands

**Version 0.1.128, December 27, 2026. Nexus Studio is still being made.**

- Early versions for Windows are under **Releases** on GitHub. There is no finished release yet.
- The 3D modeling tools come first. Version 1.0.0 follows when all of them are done.
- The automatic tests pass (1,756 on December 27, 2026). They run without a visible window, so they do not show how the program looks or feels. Many of the newest tools have not been tried by a person yet.
- Uploading to a Viewer and wearing or using the results in-world have not been confirmed.

Keep copies of work you care about.

## What you can do with it

| Area | What is there |
|---|---|
| **Create** | Boxes, spheres and other starter shapes, 3D text, lines and curves, lights |
| **Build** | Walls, doors, windows, roofs, stairs and railings that fit together |
| **Edit models** | Points, edges, borders, polygons and elements, with Extrude, Inset, Bevel, Chamfer, Cut, Connect, Swift Loop, Weld, Soft Selection and a sculpting brush |
| **Turn lines into models** | Extrude, Lathe, Sweep and Loft |
| **Change a whole model** | Bend, Twist, Taper, Stretch, Noise, FFD cages, Mirror, Symmetry, Slice, Shell and Subdivision, with creases that stay sharp. You can change or remove them later |
| **Copy and arrange** | Copy, Array, Align, snaps, groups, layers, freezing and exact measurements |
| **Colors and pictures** | Diffuse, bump, normal, specular and alpha maps, UV mapping and unwrapping, AO maps, and Paint Light to keep the glow of lights on a model |
| **Clothing and avatars** | Skeletons, weight painting, ready-made weights and garment fitting for Ruth2 v4 and Roth2 v2, tested with simple garments only |
| **Animation** | Bone keyframes, BVH export, and `.anim` import and export |
| **Saving** | Autosave every 5, 10 or 30 minutes, numbered saves (House01, House02), and saving to other drives and computers on your network |
| **Get ready for upload** | LOD models, physics shapes and a land impact estimate |

The views can show one to four sides of your scene. **Focus** fills a view with what you selected, **Isolate** hides the rest, and the view turns around your selection.

### Files

| | Formats |
|---|---|
| **Open** | FBX, BLEND, DAE, glTF, GLB, Maya ASCII, OBJ, STL, 3DS |
| **Save for other programs** | FBX, DAE, OBJ, STL |
| **Your project** | `.nexus`, one file with its pictures inside |

Not everything in every file comes across. For example, modifiers in a Blender file are not used.

### Not finished yet

- **Live Mesh**, to show a model in the Viewer while you work: written, but the connection with a Viewer has not been confirmed.
- **Nyx**, the assistant: answers questions through your own OpenRouter or ChatGPT account. Neither sign-in has been tried by a person in this version, and Nyx cannot change the scene yet.
- **Views:** they show the diffuse picture only, not the other maps.
- **Updates:** Nexus can look for a new version when it opens and update itself after asking. It gets them from the releases on GitHub. No update has been done this way by a person yet.

## Start using it

**To install:** double-click the file that ends in `-Setup.exe` and follow the steps. Nexus goes to Program Files and the Start menu, and your own work gets folders in `Documents\Nexus Studio`.

**Without installing:**

1. Extract the **whole** zip of a test build to a normal folder. Nexus cannot run from inside the zip window.
2. Double-click `NexusStudio.exe`. To put Nexus in your Start menu, double-click **Install Nexus Studio** instead.
3. Follow [Getting Started](wiki/Getting-Started.md).

If Nexus does not start, see [Troubleshooting](wiki/Troubleshooting.md).

## Help

- [User guide](wiki/Home.md): how to use every part of Nexus
- [Report a problem or ask for a feature](https://github.com/badwolf5213/Nexus-Studio/issues/new/choose)

## Learn more about the project

- [Roadmap](ROADMAP.md) and [list of modeling tools](MODELING_BASICS.md)
- [Known issues](KNOWN_ISSUES.md) and [test results](TEST_RESULTS.md)
- [Technical foundation](NEXUS_STANDALONE_FOUNDATION.md)
- [Builds and releases with Jenkins](build_files/standalone/JENKINS.md)
- [Branding and artwork](NEXUS_BRANDING.md)

## For developers

All work happens on `Nexus-Development`, the only branch. The app is in `nexus_studio` and its tests are in `tests/standalone`. To run it on Windows with Python 3.11:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-standalone-ui.txt
.\.venv\Scripts\python.exe -m nexus_studio
```

The repository also holds an older, Blender-based version of Nexus as a reference. The current app does not use it.

## License

This repository includes code from Blender, work made for Nexus and parts by others. Keep existing notices and follow the license of each part: see [COPYING](COPYING), [release/license](release/license/license.md) and [licenses](licenses). Nexus Studio is an independent project, not an official Blender Foundation product.

---

<p align="center">
  <img src="build_files/nexus_studio/branding/Nexus_Emblem_Clean.png" alt="Nexus Studio emblem" width="150">
</p>
**Imagine it. Create it. Bring it to life.**
Nexus Studio | Developed by Aurora Systems
