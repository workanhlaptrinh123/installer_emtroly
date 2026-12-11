[CmdletBinding()]
param([switch]$Start)
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Python = (Get-Command python.exe -ErrorAction SilentlyContinue).Source
if (-not $Python) { $Python = (Get-Command py.exe -ErrorAction SilentlyContinue).Source }
if (-not $Python) { throw 'Không tìm thấy Python 3.10+.' }
if (-not (Test-Path (Join-Path $Root '.env'))) {
  @('DRY_RUN=true','PAUSED=true','POLL_INTERVAL_SECONDS=300','GOOGLE_SHEET_TAB=Lịch đăng') | Set-Content -LiteralPath (Join-Path $Root '.env') -Encoding UTF8
}
& $Python (Join-Path $Root 'app\cli.py') init | Out-Host
$TaskName = 'EmTroLy Social Auto Publisher'
$Action = New-ScheduledTaskAction -Execute $Python -Argument ('"' + (Join-Path $Root 'app\cli.py') + '" run-loop') -WorkingDirectory $Root
$Trigger = New-ScheduledTaskTrigger -AtStartup
$Settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit (New-TimeSpan -Days 3650) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Settings $Settings -Description 'EmTroLy worker đọc Google Sheet và đăng Facebook, YouTube, TikTok' -Force | Out-Null
if ($Start) { Start-ScheduledTask -TaskName $TaskName }
Write-Output "Đã đăng ký Scheduled Task: $TaskName (mặc định PAUSED=true)."

