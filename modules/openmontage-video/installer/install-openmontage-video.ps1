[CmdletBinding()]
param(
  [switch]$Update,
  [switch]$OpenOnly,
  [switch]$ConfigureOnly,
  [switch]$NoOpen,
  [string]$TelegramConfig = '',
  [string]$TelegramMode = '',
  [string]$BotToken = '',
  [string]$OwnerIds = '',
  [string]$GroupIds = ''
)
$ErrorActionPreference = 'Stop'

function Resolve-EmTroLyPythonForOpenMontage {
  $candidates = @()
  if ($env:LOCALAPPDATA) {
    $depBase = Join-Path $env:LOCALAPPDATA 'MemberInstaller\dependencies'
    $candidates += (Join-Path $depBase 'python312\python.exe')
    $candidates += (Join-Path $depBase 'python313\python.exe')
    $candidates += @(Get-ChildItem (Join-Path $env:LOCALAPPDATA 'Programs\Python\Python3*\python.exe') -ErrorAction SilentlyContinue | Sort-Object FullName -Descending | Select-Object -ExpandProperty FullName)
  }
  if ($env:ProgramFiles) {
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
        & $exe -c 'import sqlite3,sys; sys.exit(0 if sys.version_info >= (3,10) else 1)' *> $null
        if ($LASTEXITCODE -eq 0) { return [pscustomobject]@{ Exe = $exe; Prefix = @() } }
      } catch { } finally {
        $ErrorActionPreference = $prev
      }
    }
  }
  $pyLauncher = Get-Command py.exe -CommandType Application -ErrorAction SilentlyContinue
  if ($pyLauncher -and $pyLauncher.Source) {
    return [pscustomobject]@{ Exe = $pyLauncher.Source; Prefix = @('-3') }
  }
  throw 'Không tìm thấy Python 3.10+ để chạy OpenMontageInc Video.'
}

$pyInfo = Resolve-EmTroLyPythonForOpenMontage
$scriptFile = Join-Path $PSScriptRoot 'install_openmontage_video.py'
$pyArgs = @($pyInfo.Prefix) + @('-X', 'utf8', $scriptFile)
if ($NoOpen -or $ConfigureOnly) { $pyArgs += '--no-open' } else { $pyArgs += '--open' }
if ($Update) { $pyArgs += '--update' }
if ($OpenOnly) { $pyArgs += '--open-only' }
if ($ConfigureOnly) { $pyArgs += '--configure-only' }
if (-not [string]::IsNullOrWhiteSpace($TelegramConfig)) { $pyArgs += @('--telegram-config', $TelegramConfig) }
if (-not [string]::IsNullOrWhiteSpace($TelegramMode)) { $pyArgs += @('--telegram-mode', $TelegramMode) }
if (-not [string]::IsNullOrWhiteSpace($BotToken)) { $pyArgs += @('--bot-token', $BotToken) }
if (-not [string]::IsNullOrWhiteSpace($OwnerIds)) { $pyArgs += @('--owner-ids', $OwnerIds) }
if (-not [string]::IsNullOrWhiteSpace($GroupIds)) { $pyArgs += @('--group-ids', $GroupIds) }

$prevEap = $ErrorActionPreference
try {
  $ErrorActionPreference = 'Continue'
  & $pyInfo.Exe @pyArgs
  $ec = $LASTEXITCODE
} finally {
  $ErrorActionPreference = $prevEap
}
exit $ec
