# SPDX-License-Identifier: GPL-2.0-or-later
[CmdletBinding()]
param(
    [string]$Python = "python",
    [string]$OutputRoot = (Join-Path $env:TEMP ("AuroraNexus-Standalone-Test-" + (Get-Date -Format "yyyyMMdd-HHmmss")))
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

$brand = Join-Path $repo "build_files\aurora\branding"
$applicationDocs = @(
    "README.md",
    "AURORA_STANDALONE_FOUNDATION.md",
    "licenses\AVATAR_SKELETON_ATTRIBUTION.md",
    "licenses\SL_AVATAR_SHAPE_ATTRIBUTION.md",
    "COPYING",
    "doc\license\GPL-license.txt",
    "release\license\license.md"
)
foreach ($document in $applicationDocs) {
    if (-not (Test-Path -LiteralPath (Join-Path $repo $document) -PathType Leaf)) {
        throw "Required in-app documentation or license notice is missing: $document"
    }
}
foreach ($name in @("AN_Emblem.png", "AN_Logo.png")) {
    if (-not (Test-Path -LiteralPath (Join-Path $brand $name) -PathType Leaf)) {
        throw "Required Aurora artwork is missing: $name"
    }
}

$work = Join-Path ([System.IO.Path]::GetTempPath()) ("AuroraNexus-PyInstaller-" + [guid]::NewGuid().ToString("N"))
$stage = Join-Path $work "stage"
$icon = Join-Path $work "AN_Emblem.ico"
$buildInfo = Join-Path $work "nexus-build-info.json"
New-Item -ItemType Directory -Path $stage -Force | Out-Null

try {
    $sourceRevision = "Not embedded"
    $revisionOutput = & git -C $repo rev-parse --verify HEAD 2>$null
    if ($LASTEXITCODE -eq 0 -and $revisionOutput) { $sourceRevision = $revisionOutput.Trim() }
    $buildMetadata = @{
        source_revision = $sourceRevision
        build_date = [DateTime]::UtcNow.ToString("o")
    } | ConvertTo-Json
    [System.IO.File]::WriteAllText(
        $buildInfo,
        $buildMetadata,
        [System.Text.UTF8Encoding]::new($false)
    )

    & $pythonPath -c "from PIL import Image; from pathlib import Path; im=Image.open(r'$($brand.Replace("'", "''"))\AN_Emblem.png').convert('RGBA'); im.save(r'$($icon.Replace("'", "''"))', format='ICO', sizes=[(16,16),(32,32),(48,48),(64,64),(128,128),(256,256)])"
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $icon)) { throw "Could not create the Windows executable icon." }

    $args = @(
        "-m", "PyInstaller", "--noconfirm", "--clean", "--onedir", "--windowed",
        "--name", "AuroraNexus", "--paths", $repo,
        "--distpath", $stage, "--workpath", (Join-Path $work "work"), "--specpath", $work,
        "--icon", $icon, "--collect-all", "mapbox_earcut", "--collect-all", "manifold3d",
        "--collect-all", "cryptography", "--hidden-import", "jwt",
        "--hidden-import", "zstandard",
        "--add-data", ((Join-Path $brand "AN_Emblem.png") + ";nexus-art"),
        "--add-data", ($icon + ";nexus-art"),
        "--add-data", ((Join-Path $brand "AN_Logo.png") + ";nexus-art"),
        "--add-data", ((Join-Path $repo "aurora_standalone\data\avatar_shape_parameters.json") + ";aurora_standalone\data"),
        "--add-data", ((Join-Path $repo "aurora_standalone\data\viewer_collision_baselines.json") + ";aurora_standalone\data"),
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

    $app = Join-Path $stage "AuroraNexus"
    $licenseDestination = Join-Path $app "licenses"
    & $pythonPath (Join-Path $PSScriptRoot "copy_runtime_licenses.py") $repo $licenseDestination
    if ($LASTEXITCODE -ne 0) { throw "Could not stage all required license notices." }

    New-Item -ItemType Directory -Path $output -Force | Out-Null
    $warningReport = Join-Path $work "work\AuroraNexus\warn-AuroraNexus.txt"
    if (Test-Path -LiteralPath $warningReport) {
        $diagnostics = Join-Path $output "build-diagnostics"
        New-Item -ItemType Directory -Path $diagnostics -Force | Out-Null
        Copy-Item -LiteralPath $warningReport -Destination $diagnostics
    }
    Move-Item -LiteralPath $app -Destination (Join-Path $output "AuroraNexus")
    @"
Aurora Nexus standalone test build

Run AuroraNexus\AuroraNexus.exe. This is an unpackaged development build, not an installer or release.
Runtime dependency notices are in AuroraNexus\licenses.
"@ | Set-Content -LiteralPath (Join-Path $output "README.txt") -Encoding UTF8
    Write-Host "Standalone test build ready: $(Join-Path $output 'AuroraNexus\AuroraNexus.exe')"
    Write-Host "No Blender runtime is bundled or invoked by this standalone entry point."
}
finally {
    $tempRoot = [System.IO.Path]::GetFullPath([System.IO.Path]::GetTempPath()).TrimEnd('\') + '\'
    $workFull = [System.IO.Path]::GetFullPath($work)
    if ($workFull.StartsWith($tempRoot, [System.StringComparison]::OrdinalIgnoreCase) -and (Test-Path -LiteralPath $workFull)) {
        Remove-Item -LiteralPath $workFull -Recurse -Force
    }
}
