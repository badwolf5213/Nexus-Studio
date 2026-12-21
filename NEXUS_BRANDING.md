# Nexus Studio branding

The current owner-provided artwork in `build_files/nexus_studio/branding` is:

- `Nexus_Emblem_Clean.png`: square application and window emblem.
- `Nexus_Banner.png`: wide Nexus Studio wordmark and tagline.

`NS_Emblem_Clean.ico` is the exact owner-provided Windows icon and is copied
without conversion. `render-artwork.py` derives standard raster icon sizes
from the emblem PNG. It derives the wordmark and dark Nexus Midnight splash
from the banner, and copies all three originals into the rendered artwork
folder. Alice's separate artwork remains generated from `alice.svg`.

The standalone Qt app and Windows development build load these same three
canonical images. The PNG emblem is used for raster interface icons and the
supplied ICO is used for Windows application/window icons; the banner is used
for the startup splash. The native runtime stage uses the supplied icon and
generated splash.

On first launch, Nexus Studio copies missing files from the former per-user
application-data directory and missing preference keys into its new settings
namespace. The old files and settings are retained, and existing files in the
new location are never overwritten. Alice credential reads continue to check
the former Credential Manager targets until a new target is saved. Existing
`.nexus` projects, old embedded source-document media types, and older custom
COLLADA profile identifiers remain readable. New saves use Nexus Studio
identifiers. The GitHub repository identity remains `badwolf5213/Nexus-Studio`;
`Aurora-Nexus` is the local checkout directory. The existing `origin` remote
points to the Nexus-Studio repository.

Historical test-build paths retain their literal names so they still identify
the existing untouched artifacts. `logo.svg`, `logo-mono.svg`, `wordmark.svg`,
and `splash.svg` are retained as historical artwork and are no longer
authoritative brand sources.
