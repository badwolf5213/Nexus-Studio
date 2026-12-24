# Building Nexus Studio on Jenkins

The `Jenkinsfile` at the top of the repository makes the portable Windows test build. Jenkins keeps the
zip and its SHA-256 checksum with the build. It does not publish a release or make an installer.

## One-time setup by a Jenkins administrator

1. Create a folder named `Nexus-Studio`.
2. Make a new SSH key pair for this job only. Keep the private half in a credential in that folder. Send
   the public half to the owner of the private GitHub repository `badwolf5213/Nexus-Studio`, who adds it
   under **Settings > Deploy keys** with write access left off. Jenkins must also trust GitHub's SSH host key.
3. Create a Pipeline job named `Build-Portable`:
   - Definition: **Pipeline script from SCM**, Git
   - Repository: `git@github.com:badwolf5213/Nexus-Studio.git`, with the credential from step 2
   - Branch: `*/Nexus-Development`
   - Script path: `Jenkinsfile`
   - Lightweight checkout: on
   - No triggers. Builds start only when someone presses Build.
4. Give the user `nikki` **Job/Read**, **Job/Build** and **Job/Cancel** on this folder, so they can start builds and download them.

## What the build machine needs

- The label `rain-windows`. To use another Windows x64 machine, change the label in the `Jenkinsfile`.
- Git, and 64-bit Python 3.11 with the `py` launcher. Python 3.12 is used when 3.11 is missing.
- Internet access to GitHub and PyPI. Nothing is installed system-wide.

## Making a build

1. Check `__version__` in `nexus_studio/__init__.py`. Versions are `release.feature.bugfix.commit`: raise the
   second number for a feature, the third for a bug fix or minor update. The build adds the Git commit ID,
   for example `0.1.59.5fbf3808`, and the splash screen and zip name show all four parts.
2. Press **Build with Parameters**. `SOFTWARE_GRAPHICS` makes a build whose 3D views skip the graphics card.
3. Download the zip from the finished build.

The build downloads only the files Nexus needs, about 8 MB, not the whole repository of about 1 GB. If that
does not work, the log says `The small download did not work` and the build uses the normal, slower checkout.

The build starts the finished app once with no visible window and checks its log. Nobody sees the app in
that check, so it says nothing about how the app looks.

## Building on a Windows PC instead

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File build_files\standalone\make-portable.ps1 -OutputRoot C:\NexusBuild -SoftwareGraphics
```
