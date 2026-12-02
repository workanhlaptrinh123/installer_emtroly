[CmdletBinding()]
param(
  [switch]$Update
)
$ErrorActionPreference = 'Stop'
$python = Get-Command py.exe -ErrorAction SilentlyContinue
if ($python) {
  $pythonArgs = @('-3.12', '-X', 'utf8', (Join-Path $PSScriptRoot 'install_mc_video.py'), '--open')
  if ($Update) { $pythonArgs += '--update' }
  & $python.Source @pythonArgs
} else {
  $python = Get-Command python.exe -ErrorAction SilentlyContinue
  if (-not $python) { throw 'Không tìm thấy Python 3.12 để cài MC Video.' }
  $pythonArgs = @('-X', 'utf8', (Join-Path $PSScriptRoot 'install_mc_video.py'), '--open')
  if ($Update) { $pythonArgs += '--update' }
  & $python.Source @pythonArgs
}
exit $LASTEXITCODE
