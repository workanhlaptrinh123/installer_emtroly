[CmdletBinding()]
param(
  [switch]$Update,
  [switch]$OpenOnly
)
$ErrorActionPreference = 'Stop'
$scriptFile = Join-Path $PSScriptRoot 'install_openmontage_video.py'
$pyArgs = @('-X', 'utf8', $scriptFile, '--open')
if ($Update) { $pyArgs += '--update' }
if ($OpenOnly) { $pyArgs += '--open-only' }

$pyLauncher = Get-Command py.exe -ErrorAction SilentlyContinue
if ($pyLauncher) {
  & $pyLauncher.Source -3 @pyArgs
} else {
  $python = Get-Command python.exe -ErrorAction SilentlyContinue
  if (-not $python) { throw 'Không tìm thấy Python 3.10+ để chạy OpenMontageInc Video.' }
  & $python.Source @pyArgs
}
exit $LASTEXITCODE
