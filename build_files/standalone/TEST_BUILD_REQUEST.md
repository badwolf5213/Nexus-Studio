# Portable test build request

Pushing a change to this file on `Nexus-Development` or a `claude/` branch builds a portable Windows
test build of that branch (`.github/workflows/nexus-portable-test-build.yml`).
Ordinary pushes do not build. Add a new line at the top of the list, and raise
`__version__` in `nexus_studio/__init__.py` by one so the splash screen shows
which build is open.
The finished zip and screenshots land in a private draft release.

Add `[software graphics]` to the new line to make a diagnostic build whose 3D
views bypass the graphics driver. Without it, builds use the graphics card.

- 2026-12-23: [software graphics] Version 0.1.58: startup fix, light mode, ready-made weights with a garment list, garment cloth fitting
- 2026-12-23: [software graphics] Version 0.1.57: Rotate View, Nyx, gradient title bar, new splash screen, remembered sections
- 2026-12-22: [software graphics] Side panel buttons no longer cut off, splash screen 25% smaller, Clothing Fit check
- 2026-12-22: [software graphics] Nexus-Development with Clothing Fit, the shading fix, readable panel labels and the preview Escape key
- 2026-12-23: [software graphics] Same code as the previous build plus the viewport shading fix, for the white screen check (third try, corrected start check)
- 2026-12-22: Nexus-Development f14c3b1b plus PR 2 (Clothing Fit previews)
