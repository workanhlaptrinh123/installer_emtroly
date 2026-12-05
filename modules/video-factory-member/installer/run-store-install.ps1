param(
  [Parameter(Mandatory=$true)][string]$ConfigPath,
  [Parameter(Mandatory=$true)][string]$StateDir,
  [string]$PayloadRoot = '',
  [string]$LogFile = ''
)
$ErrorActionPreference = 'Stop'
try {
  $utf8 = New-Object System.Text.UTF8Encoding($false)
  [Console]::OutputEncoding = $utf8
  $OutputEncoding = $utf8
} catch { }

function Write-JsonEvent([hashtable]$Obj) {
  Write-Output ($Obj | ConvertTo-Json -Compress)
}

$installerDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$cliPath = Join-Path $installerDir 'install_cli.py'
if (-not $PayloadRoot) {
  $PayloadRoot = Split-Path -Parent (Split-Path -Parent (Split-Path -Parent $installerDir))
}

function Find-WorkingPython {
  $depRoot = if ($env:LOCALAPPDATA) { Join-Path $env:LOCALAPPDATA 'MemberInstaller\dependencies' } else { '' }
  $cands = @(
    $(if ($depRoot) { Join-Path $depRoot 'python312\python.exe' } else { '' }),
    $(if ($depRoot) { Join-Path $depRoot 'python313\python.exe' } else { '' }),
    $(if ($env:LOCALAPPDATA) { Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\python.exe' } else { '' }),
    $(if ($env:LOCALAPPDATA) { Join-Path $env:LOCALAPPDATA 'Programs\Python\Python313\python.exe' } else { '' }),
    $(if ($env:LOCALAPPDATA) { Join-Path $env:LOCALAPPDATA 'Programs\Python\Python311\python.exe' } else { '' }),
    $(if (${env:ProgramFiles}) { Join-Path ${env:ProgramFiles} 'Python312\python.exe' } else { '' })
  )
  foreach ($cmd in @(Get-Command python.exe -All -CommandType Application -ErrorAction SilentlyContinue)) {
    if ($cmd.Source -and $cmd.Source -notlike '*\WindowsApps\*') { $cands += $cmd.Source }
  }
  foreach ($exe in @($cands | Where-Object { $_ } | Select-Object -Unique)) {
    if ($exe -like '*\WindowsApps\*' -or -not (Test-Path -LiteralPath $exe -PathType Leaf)) { continue }
    try {
      & $exe -c 'import sqlite3,sys; sys.exit(0 if sys.version_info >= (3,11) else 1)' *> $null
      if ($LASTEXITCODE -eq 0) { return $exe }
    } catch { }
  }
  return ''
}

try {
  $pyExe = Find-WorkingPython
  if (-not $pyExe) {
    Write-JsonEvent @{ type = 'step'; index = 0; state = 'running'; message = 'Đang tự động cài đặt Python 3.12, Node.js & FFmpeg cho máy mới...' }
    $userDeps = Join-Path $PayloadRoot 'native\user-dependencies.ps1'
    if (Test-Path -LiteralPath $userDeps -PathType Leaf) {
      . $userDeps
      Initialize-UserDependencies *> $null
      $pyExe = Find-WorkingPython
    }
    if (-not $pyExe) {
      $winget = Get-Command winget -ErrorAction SilentlyContinue
      if ($winget) {
        & $winget.Source install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements *> $null
        $pyExe = Find-WorkingPython
      }
    }
  }
  if (-not $pyExe) {
    Write-JsonEvent @{ type = 'result'; ok = $false; error = 'Không thể tự động tải Python 3.12 trên máy này. Hãy kiểm tra kết nối mạng rồi thử lại.' }
    exit 1
  }
  $cliArgs = @('-X', 'utf8', $cliPath, '--config', $ConfigPath, '--state-dir', $StateDir)
  if (-not [string]::IsNullOrWhiteSpace($LogFile)) {
    $cliArgs += @('--log-file', $LogFile)
  }
  & $pyExe @cliArgs
  exit $LASTEXITCODE
} catch {
  Write-JsonEvent @{ type = 'result'; ok = $false; error = $_.Exception.Message }
  exit 1
}
