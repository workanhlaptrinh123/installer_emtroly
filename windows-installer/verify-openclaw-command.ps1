$ErrorActionPreference = 'Stop'
$probeStage = 'path'
try {
  $root = [string]$env:EMTROLY_PROBE_ROOT
  $expectedVersion = [string]$env:EMTROLY_PROBE_VERSION
  $info = [IO.File]::ReadAllText((Join-Path $root 'windows-cli.json'), [Text.Encoding]::UTF8) | ConvertFrom-Json
  if (-not $info.default -or $info.command -ne 'openclaw') { exit 11 }
  $expectedPath = [IO.Path]::GetFullPath([string]$info.path)
  if (-not [string]::IsNullOrEmpty($env:TEST_MODE) -and -not [string]::IsNullOrWhiteSpace($env:EMTROLY_PROBE_TEST_PATH)) {
    $env:Path = [Environment]::ExpandEnvironmentVariables($env:EMTROLY_PROBE_TEST_PATH)
  } else {
    $machinePath = [Environment]::GetEnvironmentVariable('Path', 'Machine')
    $userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
    $env:Path = [Environment]::ExpandEnvironmentVariables(($machinePath + ';' + $userPath))
  }
  foreach ($name in @('OPENCLAW_STATE_DIR', 'OPENCLAW_CONFIG_PATH', 'OPENCLAW_WORKSPACE_DIR', 'OPENCLAW_PROFILE', 'OPENCLAW_HOME', 'OPENCLAW_GATEWAY_PORT')) {
    $value = [Environment]::GetEnvironmentVariable($name, 'User')
    if (-not $value) { $value = [Environment]::GetEnvironmentVariable($name, 'Machine') }
    [Environment]::SetEnvironmentVariable($name, $value, 'Process')
  }
  $command = Get-Command openclaw -ErrorAction Stop | Select-Object -First 1
  if ($command.CommandType -ne 'Application' -or
      -not [string]::Equals([IO.Path]::GetFullPath($command.Source), $expectedPath, [StringComparison]::OrdinalIgnoreCase)) { exit 12 }

  $probeStage = 'version'
  $prevEap = $ErrorActionPreference
  $version = ''
  $verExit = 1
  try {
    $ErrorActionPreference = 'Continue'
    $version = (& $command.Source --version 2>$null | Out-String).Trim()
    $verExit = $LASTEXITCODE
  } finally {
    $ErrorActionPreference = $prevEap
  }
  if ($verExit -ne 0 -or $version -notmatch [regex]::Escape($expectedVersion)) { exit 13 }

  $probeStage = 'status'
  $statusOk = $false
  for ($probeTry = 1; $probeTry -le 4; $probeTry++) {
    $prevStatusEap = $ErrorActionPreference
    $stExit = 1
    try {
      $ErrorActionPreference = 'Continue'
      & $command.Source status *> $null
      $stExit = $LASTEXITCODE
    } finally {
      $ErrorActionPreference = $prevStatusEap
    }
    if ($stExit -eq 0) { $statusOk = $true; break }
    if ($probeTry -lt 4) { Start-Sleep -Seconds 2 }
  }
  if (-not $statusOk) { exit 14 }
  exit 0
} catch {
  if ($probeStage -eq 'version') { exit 13 }
  if ($probeStage -eq 'status') { exit 14 }
  exit 12
}
