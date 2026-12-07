[CmdletBinding()]
param([string]$OpenClawRoot = (Join-Path $env:USERPROFILE '.openclaw'))
$ErrorActionPreference = 'Stop'
$base = Split-Path -Parent $PSScriptRoot
$catalog = Join-Path $OpenClawRoot 'module-catalog'
New-Item -ItemType Directory -Force -Path $OpenClawRoot, $catalog, (Join-Path $catalog 'skills') | Out-Null
Copy-Item -Force (Join-Path $PSScriptRoot 'module-manager.py') (Join-Path $OpenClawRoot 'module-manager.py')
if (Test-Path -LiteralPath (Join-Path $PSScriptRoot 'apply_skill_pack.py') -PathType Leaf) {
  Copy-Item -Force (Join-Path $PSScriptRoot 'apply_skill_pack.py') (Join-Path $OpenClawRoot 'apply_skill_pack.py')
}
Copy-Item -Force (Join-Path $PSScriptRoot 'module-manager.ps1') (Join-Path $OpenClawRoot 'module-manager.ps1')
Remove-Item -Recurse -Force -ErrorAction SilentlyContinue (Join-Path $catalog 'modules'), (Join-Path $catalog 'profiles')
Copy-Item -Recurse -Force (Join-Path $base 'modules') $catalog
Copy-Item -Recurse -Force (Join-Path $base 'profiles') $catalog
Copy-Item -Force (Join-Path $PSScriptRoot 'module-skills.json') $catalog
Copy-Item -Recurse -Force (Join-Path $PSScriptRoot 'skills\*') (Join-Path $catalog 'skills')
$zaloCatalogDir = Join-Path $catalog 'zalo'
if (Test-Path -LiteralPath (Join-Path $base 'zalo\run_zalo_addons.py') -PathType Leaf) {
  Remove-Item -Recurse -Force -ErrorAction SilentlyContinue $zaloCatalogDir
  New-Item -ItemType Directory -Force -Path $zaloCatalogDir | Out-Null
  Copy-Item -Force (Join-Path $base 'zalo\run_zalo_addons.py') (Join-Path $zaloCatalogDir 'run_zalo_addons.py')
  if (Test-Path -LiteralPath (Join-Path $base 'zalo\emtroly_zalo_suite') -PathType Container) {
    Copy-Item -Recurse -Force (Join-Path $base 'zalo\emtroly_zalo_suite') (Join-Path $zaloCatalogDir 'emtroly_zalo_suite')
  }
}
Write-Host "Native module manager installed at $OpenClawRoot"
