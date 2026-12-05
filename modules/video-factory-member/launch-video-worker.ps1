# Start the Video Factory worker in the background for the current OpenClaw member (idempotent).
$ErrorActionPreference = 'Stop'

$standaloneDir = if ($env:LOCALAPPDATA) { Join-Path $env:LOCALAPPDATA 'EmTroLy\Apps\video-factory-ai' } else { '' }
$stateDir = if ($env:OPENCLAW_STATE_DIR) {
  $env:OPENCLAW_STATE_DIR
} elseif ($env:OPENCLAW_ROOT) {
  $env:OPENCLAW_ROOT
} elseif (Test-Path -LiteralPath (Join-Path $env:USERPROFILE 'openclaw\video-factory\worker.py') -PathType Leaf) {
  Join-Path $env:USERPROFILE 'openclaw'
} elseif ($standaloneDir -and (Test-Path -LiteralPath (Join-Path $standaloneDir 'video-factory\worker.py') -PathType Leaf)) {
  $standaloneDir
} elseif (Test-Path -LiteralPath (Join-Path $env:USERPROFILE 'openclaw\openclaw.json') -PathType Leaf) {
  Join-Path $env:USERPROFILE 'openclaw'
} else {
  Join-Path $env:USERPROFILE '.openclaw'
}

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

$existing = Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe'" -ErrorAction SilentlyContinue |
  Where-Object { $_.CommandLine -and $_.CommandLine.Contains($worker) }
if ($existing) {
  exit 0
}

$env:OPENCLAW_STATE_DIR = $stateDir
Start-Process -FilePath $python -ArgumentList @('-X', 'utf8', $worker, '--state-dir', $stateDir) -WorkingDirectory $runtimeDir -WindowStyle Hidden | Out-Null
