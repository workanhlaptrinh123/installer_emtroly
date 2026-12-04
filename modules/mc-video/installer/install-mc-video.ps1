[CmdletBinding()]
param(
  [switch]$Update
)
$ErrorActionPreference = 'Stop'

function Resolve-EmTroLyPythonForMcVideo {
  $candidates = @()
  if ($env:LOCALAPPDATA) {
    $depBase = Join-Path $env:LOCALAPPDATA 'MemberInstaller\dependencies'
    $candidates += (Join-Path $depBase 'python312\python.exe')
    $candidates += @(Get-ChildItem (Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\python.exe') -ErrorAction SilentlyContinue | Select-Object -ExpandProperty FullName)
    $candidates += (Join-Path $depBase 'python313\python.exe')
    $candidates += @(Get-ChildItem (Join-Path $env:LOCALAPPDATA 'Programs\Python\Python3*\python.exe') -ErrorAction SilentlyContinue | Sort-Object FullName -Descending | Select-Object -ExpandProperty FullName)
  }
  if ($env:ProgramFiles) {
    $candidates += (Join-Path $env:ProgramFiles 'Python312\python.exe')
    $candidates += @(Get-ChildItem (Join-Path $env:ProgramFiles 'Python3*\python.exe') -ErrorAction SilentlyContinue | Sort-Object FullName -Descending | Select-Object -ExpandProperty FullName)
  }
  foreach ($cmd in @(Get-Command python.exe -All -CommandType Application -ErrorAction SilentlyContinue)) {
    if ($cmd.Source -and $cmd.Source -notlike '*\WindowsApps\*') { $candidates += $cmd.Source }
  }
  foreach ($exe in @($candidates | Where-Object { $_ } | Select-Object -Unique)) {
    if ($exe -notlike '*\WindowsApps\*' -and (Test-Path -LiteralPath $exe -PathType Leaf)) {
      $prev = $ErrorActionPreference
      try {
        $ErrorActionPreference = 'Continue'
        & $exe -c 'import sqlite3,sys; sys.exit(0 if sys.version_info >= (3,11) else 1)' *> $null
        if ($LASTEXITCODE -eq 0) { return [pscustomobject]@{ Exe = $exe; Prefix = @() } }
      } catch { } finally {
        $ErrorActionPreference = $prev
      }
    }
  }
  $pyLauncher = Get-Command py.exe -CommandType Application -ErrorAction SilentlyContinue
  if ($pyLauncher -and $pyLauncher.Source) {
    foreach ($verFlag in @('-3.12', '-3')) {
      $prev = $ErrorActionPreference
      try {
        $ErrorActionPreference = 'Continue'
        & $pyLauncher.Source $verFlag -c 'import sys; sys.exit(0 if sys.version_info >= (3,11) else 1)' *> $null
        if ($LASTEXITCODE -eq 0) { return [pscustomobject]@{ Exe = $pyLauncher.Source; Prefix = @($verFlag) } }
      } catch { } finally {
        $ErrorActionPreference = $prev
      }
    }
  }
  throw 'Không tìm thấy môi trường Python 3.11+ trên máy để cài MC Video.'
}

$pyInfo = Resolve-EmTroLyPythonForMcVideo
$pythonArgs = @($pyInfo.Prefix) + @('-X', 'utf8', (Join-Path $PSScriptRoot 'install_mc_video.py'), '--open')
if ($Update) { $pythonArgs += '--update' }
$prevEap = $ErrorActionPreference
try {
  $ErrorActionPreference = 'Continue'
  & $pyInfo.Exe @pythonArgs
  $ec = $LASTEXITCODE
} finally {
  $ErrorActionPreference = $prevEap
}
exit $ec
