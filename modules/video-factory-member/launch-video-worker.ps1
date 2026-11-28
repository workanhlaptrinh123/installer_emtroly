# Start the Video Factory worker in the background for the current OpenClaw member.
$ErrorActionPreference = 'Stop'

$stateDir = if ($env:OPENCLAW_STATE_DIR) { $env:OPENCLAW_STATE_DIR } else { Join-Path $env:USERPROFILE '.openclaw' }
$runtimeDir = Join-Path $stateDir 'video-factory'
$worker = Join-Path $runtimeDir 'worker.py'
$python = Join-Path $runtimeDir '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
  $cmd = Get-Command python -ErrorAction SilentlyContinue
  if ($cmd) { $python = $cmd.Source }
}
if (-not $python -or -not (Test-Path -LiteralPath $worker -PathType Leaf)) {
  throw "Video Factory worker is not installed under $runtimeDir"
}

$env:OPENCLAW_STATE_DIR = $stateDir
Start-Process -FilePath $python -ArgumentList @('-X', 'utf8', $worker) -WorkingDirectory $runtimeDir -WindowStyle Hidden | Out-Null
