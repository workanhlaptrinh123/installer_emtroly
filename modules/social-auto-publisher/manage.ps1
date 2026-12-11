param([Parameter(Mandatory=$true,Position=0)][string]$Command,[Parameter(ValueFromRemainingArguments=$true)][string[]]$Args)
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Python = (Get-Command python.exe -ErrorAction SilentlyContinue).Source
if (-not $Python) { $Python = (Get-Command py.exe -ErrorAction Stop).Source }
& $Python (Join-Path $Root 'app\cli.py') $Command @Args
exit $LASTEXITCODE

