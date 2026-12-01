[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
$python = Get-Command py.exe -ErrorAction SilentlyContinue
if ($python) {
  & $python.Source -3.12 -X utf8 (Join-Path $PSScriptRoot 'install_mc_video.py') --open
} else {
  $python = Get-Command python.exe -ErrorAction SilentlyContinue
  if (-not $python) { throw 'Không tìm thấy Python 3.12 để cài MC Video.' }
  & $python.Source -X utf8 (Join-Path $PSScriptRoot 'install_mc_video.py') --open
}
exit $LASTEXITCODE
