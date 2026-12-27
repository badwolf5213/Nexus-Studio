# SPDX-License-Identifier: GPL-2.0-or-later
# Makes the Windows build: a zip to unpack and run, and a Setup when Inno Setup is on this computer. Jenkins runs this, and it also works on a developer PC.
# Works in Windows PowerShell 5.1.
[CmdletBinding()]
param(
    # A new or empty folder outside the source folder. Receives the zip and its checksum.
    [Parameter(Mandatory = $true)][string]$OutputRoot,
    [string]$BuildNumber = "local",
    # Leave empty to make a clean environment with Python 3.11, or 3.12 when 3.11 is missing.
    [string]$Python = "",
    # Diagnostic builds only: draw the 3D views without the graphics driver.
    [switch]$SoftwareGraphics,
    # Names the zip as a release instead of a test build.
    [switch]$Release,
    # The Inno Setup compiler. Leave empty to look in the usual places.
    [string]$InnoSetup = ""
)

$ErrorActionPreference = "Stop"
$repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$output = [System.IO.Path]::GetFullPath($OutputRoot)
if ((Test-Path -LiteralPath $output) -and (Get-ChildItem -LiteralPath $output -Force | Select-Object -First 1)) {
    throw "The output folder is not empty: $output"
}
New-Item -ItemType Directory -Path $output -Force | Out-Null

$work = Join-Path ([System.IO.Path]::GetTempPath()) ("Nexus-Portable-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $work | Out-Null
try {
    if (-not $Python) {
        $found = $null
        foreach ($candidate in @("3.11", "3.12")) {
            # Under "Stop", Windows PowerShell 5.1 turns redirected stderr into an error.
            $ErrorActionPreference = "Continue"
            & py "-$candidate" -c "import sys" 2>$null
            $code = $LASTEXITCODE
            $ErrorActionPreference = "Stop"
            if ($code -eq 0) { $found = $candidate; break }
        }
        if (-not $found) { throw "Python 3.11 or 3.12 (64-bit) with the py launcher is required." }
        Write-Host "Using Python $found"
        & py "-$found" -m venv (Join-Path $work "python")
        if ($LASTEXITCODE -ne 0) { throw "Could not create the Python environment." }
        $Python = Join-Path $work "python\Scripts\python.exe"
        & $Python -m pip install --disable-pip-version-check --only-binary=:all: `
            -r (Join-Path $repo "requirements-standalone-build.txt")
        if ($LASTEXITCODE -ne 0) { throw "Could not install the build dependencies." }
    }

    $built = Join-Path $work "built"
    & (Join-Path $PSScriptRoot "build-standalone.ps1") -Python $Python -OutputRoot $built -SoftwareGraphics:$SoftwareGraphics
    $info = Get-ChildItem -LiteralPath $built -Recurse -Filter "nexus-build-info.json" | Select-Object -First 1
    if (-not $info) { throw "The build information is missing from the finished app." }
    $version = & $Python -c "import sys; sys.path.insert(0, sys.argv[1]); from nexus_studio.build_version import full_version; print(full_version(sys.argv[2]))" $repo $info.DirectoryName
    if ($LASTEXITCODE -ne 0 -or -not $version) { throw "The Nexus version number was not found." }
    $name = "Nexus-Studio-$version-Test-Build-$BuildNumber"
    if ($Release) { $name = "Nexus-Studio-$version-Windows" }
    if ($SoftwareGraphics) { $name += "-Safe-Graphics" }
    $package = Join-Path $work $name
    Move-Item -LiteralPath (Join-Path $built "NexusStudio") -Destination $package
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot "portable-start-here.txt") -Destination (Join-Path $package "START HERE.txt")
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot "Install Nexus Studio.cmd") -Destination $package

    & $Python (Join-Path $PSScriptRoot "check_portable_start.py") (Join-Path $package "NexusStudio.exe")
    if ($LASTEXITCODE -ne 0) { throw "The finished app did not pass its start check." }

    $zip = Join-Path $output "$name.zip"
    & $Python -c "import shutil, sys; shutil.make_archive(sys.argv[1][:-4], 'zip', sys.argv[2], sys.argv[3])" $zip $work $name
    if ($LASTEXITCODE -ne 0) { throw "Could not zip the build." }
    $files = @($zip)

    if (-not $InnoSetup) {
        $command = Get-Command "ISCC.exe" -ErrorAction SilentlyContinue
        $places = @(if ($command) { $command.Source })
        foreach ($base in @(${env:ProgramFiles(x86)}, $env:ProgramFiles, "$env:LOCALAPPDATA\Programs")) {
            foreach ($number in @("7", "6")) { $places += "$base\Inno Setup $number\ISCC.exe" }
        }
        $InnoSetup = $places | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1
    }
    if ($InnoSetup) {
        $numbers = ($version -split "\.")[0..2] -join "."
        & $InnoSetup /Qp "/DPackage=$package" "/DVersion=$version" "/DNumbers=$numbers.0" "/DOutputFolder=$output" `
            "/DOutputName=$name-Setup" "/DArt=$(Join-Path $repo 'build_files\nexus_studio\branding')" `
            (Join-Path $PSScriptRoot "nexus-setup.iss")
        if ($LASTEXITCODE -ne 0) { throw "Could not make the Setup." }
        $files += Join-Path $output "$name-Setup.exe"
    }
    else {
        Write-Warning "NO SETUP WAS MADE: Inno Setup is not on this computer. Only the zip is ready."
    }
    $sums = foreach ($file in $files) {
        (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash.ToLowerInvariant() + "  " + (Split-Path -Leaf $file) + "`n"
    }
    [System.IO.File]::WriteAllText((Join-Path $output "SHA256SUMS.txt"), ($sums -join ""))
    foreach ($file in $files) { Write-Host "Ready: $file" }
}
finally {
    Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue
}
