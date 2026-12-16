# Aurora Nexus artwork

The owner-provided PNG files in `build_files/aurora/branding` are the
authoritative product artwork:

- `AN_Emblem.png` is the square emblem. Use it for application/window icons,
  launcher and shortcut icons, and Aurora interface branding.
- `AN_Logo.png` is the full Aurora Nexus logo and tagline. Use it for the
  startup splash and wordmark treatments.
- `AN_Logo.jpg` is a supplied alternate copy; the transparent PNG is the
  canonical splash source.

`render-artwork.py` derives the Windows ICO and standard PNG icon sizes from
`AN_Emblem.png`, and generates the wordmark and dark Aurora Midnight splash
from `AN_Logo.png`. It copies both canonical PNGs into the rendered artwork
folder so the standalone Qt shell and packaged runtime can load the exact
artwork. Alice's separate artwork remains generated from `alice.svg`.

The standalone shell sets the application/window icon from the emblem and
shows the full logo on a dark startup screen. The Windows runtime launcher uses
the generated ICO for secondary windows, and passes the generated splash image
to the runtime through its supported custom-splash setting.

The older `logo.svg`, `logo-mono.svg`, `wordmark.svg`, and `splash.svg` files
are retained as historical assets; they are no longer authoritative sources
for Aurora Nexus identity artwork. No installer, application build, preview
package, or release was generated while wiring these assets.
