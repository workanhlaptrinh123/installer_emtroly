[CmdletBinding()]
param([Parameter(Mandatory=$true)][string]$OutFile)

$ErrorActionPreference = 'Stop'
$csc = Join-Path $env:SystemRoot 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
$icon = Join-Path $PSScriptRoot 'alt.ico'
$source = Join-Path $PSScriptRoot 'EmTroLyHost.cs'
$sma = [PSObject].Assembly.Location
& $csc /nologo /codepage:65001 /target:winexe /utf8output "/win32icon:$icon" "/r:$sma" /r:System.dll /r:System.Windows.Forms.dll /r:System.Drawing.dll "/out:$OutFile" $source
if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $OutFile -PathType Leaf)) {
  throw "Unable to build the Em Tro Ly Windows host (exit code $LASTEXITCODE)."
}
