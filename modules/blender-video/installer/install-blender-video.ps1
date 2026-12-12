$ErrorActionPreference = 'Stop'
$script = Join-Path $PSScriptRoot 'install_blender_video.py'
& python $script @args
if ($LASTEXITCODE -ne 0) { throw "Blender Video installation failed ($LASTEXITCODE)" }
