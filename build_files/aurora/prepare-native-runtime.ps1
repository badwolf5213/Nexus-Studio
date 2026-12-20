param(
  [Parameter(Mandatory = $true)][string]$RuntimeRoot,
  [Parameter(Mandatory = $true)][string]$ArtworkRoot
)
$ErrorActionPreference = 'Stop'
$runtime = (Resolve-Path -LiteralPath $RuntimeRoot).Path
$artwork = (Resolve-Path -LiteralPath $ArtworkRoot).Path
if (!(Test-Path -LiteralPath (Join-Path $runtime 'blender.exe'))) {
  throw "Native runtime stage has no blender.exe: $runtime"
}
$ui = Get-ChildItem -LiteralPath $runtime -Directory -Filter 'scripts' -Recurse |
  ForEach-Object { Join-Path $_.FullName 'startup/bl_ui' } |
  Where-Object { Test-Path -LiteralPath (Join-Path $_ '__init__.py') }
if (@($ui).Count -ne 1) { throw "Expected one installed startup/bl_ui directory; found $(@($ui).Count)." }
$requiredArtwork = @('NS_Emblem_Clean.ico', 'logo-256.png', 'splash.png', 'wordmark.png', 'alice.png', 'AN_Emblem_Clean.png', 'Nexus_Banner.png')
foreach ($file in $requiredArtwork) {
  if (!(Test-Path -LiteralPath (Join-Path $artwork $file))) {
  throw "Rendered Nexus Studio artwork is incomplete; missing $file"
  }
}
$required = @(
  'space_aurora_modeling.py', 'space_aurora_ai.py', 'space_aurora_studio.py',
  'space_aurora_nexus.py', 'aurora_nexus_identity.py', 'io_aurora_opensim.py'
)
foreach ($file in $required) {
  if (!(Test-Path -LiteralPath (Join-Path $ui[0] $file))) {
    throw "Native runtime is missing Aurora startup module $file"
  }
}
$addons = Join-Path (Split-Path -Parent (Split-Path -Parent $ui[0])) 'addons_core'
foreach ($name in @('io_scene_max', 'io_scene_3ds', 'io_scene_maya_ascii')) {
  if (!(Test-Path -LiteralPath (Join-Path $addons "$name/__init__.py"))) {
    throw "Native runtime is missing bundled importer $name"
  }
}
$artTarget = Join-Path $runtime 'nexus-art'
New-Item -ItemType Directory -Force -Path $artTarget | Out-Null
Get-ChildItem -LiteralPath $artwork | Copy-Item -Destination $artTarget -Recurse -Force
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'branding/first-run.py') -Destination $artTarget -Force
Copy-Item -LiteralPath (Join-Path $PSScriptRoot '../../scripts/presets/interface_theme/Aurora_Midnight.xml') -Destination $artTarget -Force
Write-Output "Prepared native runtime stage at $runtime with $($required.Count) verified Nexus Studio modules and bundled importers."
