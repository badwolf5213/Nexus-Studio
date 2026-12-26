# SPDX-License-Identifier: GPL-2.0-or-later
[CmdletBinding()]
param(
    [string]$Python = "python",
    [string]$OutputRoot = (Join-Path $env:TEMP ("NexusStudio-Standalone-Test-" + (Get-Date -Format "yyyyMMdd-HHmmss"))),
    # Diagnostic builds only: draw viewports with Qt's bundled software OpenGL.
    [switch]$SoftwareGraphics
)

$ErrorActionPreference = "Stop"
$repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$output = [System.IO.Path]::GetFullPath($OutputRoot)
$repoPrefix = $repo.TrimEnd('\') + '\'
if ($output.StartsWith($repoPrefix, [System.StringComparison]::OrdinalIgnoreCase) -or $output -eq $repo) {
    throw "Build output must be outside the Git working tree: $output"
}
if (Test-Path -LiteralPath $output) {
    throw "Output directory already exists; choose a new path to avoid overwriting files: $output"
}

$pythonCommand = Get-Command $Python -ErrorAction Stop
$pythonPath = $pythonCommand.Source
& $pythonPath -c "import PySide6, numpy, mapbox_earcut, zstandard, manifold3d, PyInstaller, PIL, jwt, cryptography; print('Standalone build dependencies available')"
if ($LASTEXITCODE -ne 0) { throw "The selected Python environment is missing standalone build dependencies." }

$brand = Join-Path $repo "build_files\nexus_studio\branding"
$applicationDocs = @(
    "README.md",
    "NEXUS_STANDALONE_FOUNDATION.md",
    "licenses\AVATAR_SKELETON_ATTRIBUTION.md",
    "licenses\SL_AVATAR_SHAPE_ATTRIBUTION.md",
    "licenses\RUTH2_ROTH2_ATTRIBUTION.md",
    "licenses\AGPL-3.0-or-later.txt",
    "COPYING",
    "doc\license\GPL-license.txt",
    "release\license\license.md"
)
foreach ($document in $applicationDocs) {
    if (-not (Test-Path -LiteralPath (Join-Path $repo $document) -PathType Leaf)) {
        throw "Required in-app documentation or license notice is missing: $document"
    }
}
foreach ($name in @("Nexus_Emblem_Clean.png", "NS_Emblem_Clean.ico", "Nexus_Banner.png")) {
    if (-not (Test-Path -LiteralPath (Join-Path $brand $name) -PathType Leaf)) {
        throw "Required Nexus artwork is missing: $name"
    }
}

$work = Join-Path ([System.IO.Path]::GetTempPath()) ("NexusStudio-PyInstaller-" + [guid]::NewGuid().ToString("N"))
$stage = Join-Path $work "stage"
$icon = Join-Path $brand "NS_Emblem_Clean.ico"
$buildInfo = Join-Path $work "nexus-build-info.json"
New-Item -ItemType Directory -Path $stage -Force | Out-Null

try {
    $sourceRevision = "Not embedded"
    $revisionOutput = & git -C $repo rev-parse --verify HEAD 2>$null
    if ($LASTEXITCODE -eq 0 -and $revisionOutput) { $sourceRevision = $revisionOutput.Trim() }
    # Under "Stop", Windows PowerShell 5.1 turns redirected stderr into an error.
    $ErrorActionPreference = "Continue"
    $changedFiles = & git -C $repo status --porcelain -- nexus_studio build_files/standalone 2>$null
    $ErrorActionPreference = "Stop"
    $buildMetadata = @{
        source_revision = $sourceRevision
        source_modified = [bool]$changedFiles
        build_date = [DateTime]::UtcNow.ToString("o")
        software_graphics = $SoftwareGraphics.IsPresent
    } | ConvertTo-Json
    [System.IO.File]::WriteAllText(
        $buildInfo,
        $buildMetadata,
        [System.Text.UTF8Encoding]::new($false)
    )

    $args = @(
        "-m", "PyInstaller", "--noconfirm", "--clean", "--onedir", "--windowed",
        "--name", "NexusStudio", "--paths", $repo,
        "--distpath", $stage, "--workpath", (Join-Path $work "work"), "--specpath", $work,
        "--icon", $icon, "--collect-all", "mapbox_earcut", "--collect-all", "manifold3d",
        "--collect-all", "cryptography", "--hidden-import", "jwt",
        "--hidden-import", "zstandard",
        "--add-data", ((Join-Path $brand "Nexus_Emblem_Clean.png") + ";nexus-art"),
        "--add-data", ($icon + ";nexus-art"),
        "--add-data", ((Join-Path $brand "Nexus_Banner.png") + ";nexus-art"),
        "--add-data", ((Join-Path $repo "nexus_studio\data") + ";nexus_studio\data"),
        "--add-data", ($buildInfo + ";.")
    )
    foreach ($document in $applicationDocs) {
        $args += @("--add-data", ((Join-Path $repo $document) + ";."))
    }
    $args += (Join-Path $PSScriptRoot "entrypoint.py")
    Push-Location $repo
    try { & $pythonPath @args }
    finally { Pop-Location }
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed with exit code $LASTEXITCODE" }

    $app = Join-Path $stage "NexusStudio"
    # Under this name and in its own folder, Nexus can load it instead of the graphics driver (start_check.py).
    $softwareFolder = Join-Path $app "_internal\software-graphics"
    New-Item -ItemType Directory -Path $softwareFolder -Force | Out-Null
    Move-Item -LiteralPath (Join-Path $app "_internal\PySide6\opengl32sw.dll") -Destination (Join-Path $softwareFolder "opengl32.dll")

    $licenseDestination = Join-Path $app "licenses"
    & $pythonPath (Join-Path $PSScriptRoot "copy_runtime_licenses.py") $repo $licenseDestination
    if ($LASTEXITCODE -ne 0) { throw "Could not stage all required license notices." }

    New-Item -ItemType Directory -Path $output -Force | Out-Null
    $warningReport = Join-Path $work "work\NexusStudio\warn-NexusStudio.txt"
    if (Test-Path -LiteralPath $warningReport) {
        $diagnostics = Join-Path $output "build-diagnostics"
        New-Item -ItemType Directory -Path $diagnostics -Force | Out-Null
        Copy-Item -LiteralPath $warningReport -Destination $diagnostics
    }
    Move-Item -LiteralPath $app -Destination (Join-Path $output "NexusStudio")
    @"
Nexus Studio standalone test build

Run NexusStudio\NexusStudio.exe. This is an unpackaged development build, not an installer or release.
Runtime dependency notices are in NexusStudio\licenses.
"@ | Set-Content -LiteralPath (Join-Path $output "README.txt") -Encoding UTF8
    Write-Host "Standalone test build ready: $(Join-Path $output 'NexusStudio\NexusStudio.exe')"
    Write-Host "No Blender runtime is bundled or invoked by this standalone entry point."
}
finally {
    $tempRoot = [System.IO.Path]::GetFullPath([System.IO.Path]::GetTempPath()).TrimEnd('\') + '\'
    $workFull = [System.IO.Path]::GetFullPath($work)
    if ($workFull.StartsWith($tempRoot, [System.StringComparison]::OrdinalIgnoreCase) -and (Test-Path -LiteralPath $workFull)) {
        Remove-Item -LiteralPath $workFull -Recurse -Force
    }
}
