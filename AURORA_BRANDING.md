# Nexus Studio branding

The current owner-provided artwork in `build_files/aurora/branding` is:

- `AN_Emblem_Clean.png`: square application and window emblem.
- `Nexus_Banner.png`: wide Nexus Studio wordmark and tagline.

`NS_Emblem_Clean.ico` is the exact owner-provided Windows icon and is copied
without conversion. `render-artwork.py` derives standard raster icon sizes
from the emblem PNG. It derives the wordmark and dark Aurora Midnight splash
from the banner, and copies all three originals into the rendered artwork
folder. Alice's separate artwork remains generated from `alice.svg`.

The standalone Qt app and Windows development build load these same three
canonical images. The PNG emblem is used for raster interface icons and the
supplied ICO is used for Windows application/window icons; the banner is used
for the startup splash. The native runtime stage uses the supplied icon and
generated splash.

Existing preferences, Alice credential targets, the repository directory,
internal Python package, and `.nexus` extension retain their stable identifiers
for compatibility. Dated `TEST_RESULTS.md`, build, and development records may
refer to the former Aurora Nexus product name when describing historical
results. `logo.svg`, `logo-mono.svg`, `wordmark.svg`, and `splash.svg` are
retained as historical artwork and are no longer authoritative brand sources.
