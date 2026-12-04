[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$userProfileRoot = if ($env:EMTROLY_TEST_USERPROFILE) { $env:EMTROLY_TEST_USERPROFILE } elseif ($env:USERPROFILE) { $env:USERPROFILE } else { [Environment]::GetFolderPath('UserProfile') }
$base = Join-Path $env:LOCALAPPDATA 'EmTroLy'
$programsRoot = Join-Path $env:LOCALAPPDATA 'Programs'
$pending = Join-Path $userProfileRoot 'openclaw\installer-codex-pending.json'
$desktopFolder = if ($env:EMTROLY_TEST_DESKTOP_DIR) { $env:EMTROLY_TEST_DESKTOP_DIR } else { ([Environment]::GetFolderPath('Desktop')) }
$shortcutPath = Join-Path $desktopFolder 'Antigravity IDE.lnk'
$legacyIsolatedShortcut = Join-Path $desktopFolder 'EmTroLy - Antigravity.lnk'
$legacyVnShortcut = Join-Path $desktopFolder 'Em Trợ Lý - Antigravity.lnk'
$programsFolder = if ($env:EMTROLY_TEST_PROGRAMS_DIR) { $env:EMTROLY_TEST_PROGRAMS_DIR } else { [Environment]::GetFolderPath('Programs') }
$startMenuShortcutPath = if ($programsFolder) { Join-Path $programsFolder 'Antigravity IDE.lnk' } else { '' }
$legacyStartMenuShortcut = if ($programsFolder) { Join-Path $programsFolder 'EmTroLy - Antigravity.lnk' } else { '' }

function Resolve-EditorBundle([string]$Root) {
  if ([string]::IsNullOrWhiteSpace($Root) -or -not (Test-Path -LiteralPath $Root -PathType Container)) { return $null }
  $productPath = Join-Path $Root 'resources\app\product.json'
  if (-not (Test-Path -LiteralPath $productPath -PathType Leaf)) { return $null }
  foreach ($pair in @(
    @{ Exe = 'Antigravity IDE.exe'; Cli = 'bin\antigravity-ide.cmd' },
    @{ Exe = 'Antigravity.exe'; Cli = 'bin\antigravity.cmd' }
  )) {
    $editor = Join-Path $Root $pair.Exe
    $cli = Join-Path $Root $pair.Cli
    if ((Test-Path -LiteralPath $editor -PathType Leaf) -and (Test-Path -LiteralPath $cli -PathType Leaf)) {
      try {
        $product = Get-Content -LiteralPath $productPath -Raw | ConvertFrom-Json
        if ($product.applicationName -notin @('antigravity-ide', 'antigravity')) { return $null }
        if ([string]::IsNullOrWhiteSpace([string]$product.version)) { return $null }
        $dataFolder = if ($product.PSObject.Properties['dataFolderName'] -and -not [string]::IsNullOrWhiteSpace([string]$product.dataFolderName)) {
          ([string]$product.dataFolderName).Trim()
        } else {
          '.antigravity-ide'
        }
        return [pscustomobject]@{ AppDir = $Root; Editor = $editor; DataFolderName = $dataFolder }
      } catch {
        return $null
      }
    }
  }
  return $null
}

if (Test-Path -LiteralPath $pending -PathType Leaf) { exit 2 }
if (-not (Test-Path -LiteralPath (Split-Path -Parent $shortcutPath) -PathType Container)) {
  if ($startMenuShortcutPath -and (Test-Path -LiteralPath (Split-Path -Parent $startMenuShortcutPath) -PathType Container)) {
    $shortcutPath = $startMenuShortcutPath
  } else {
    exit 2
  }
}

$bundle = $null
foreach ($progDir in @($programsRoot, $env:ProgramFiles, ${env:ProgramFiles(x86)})) {
  if (-not $progDir) { continue }
  foreach ($subName in @('Antigravity IDE', 'Antigravity')) {
    $b = Resolve-EditorBundle -Root (Join-Path $progDir $subName)
    if ($b) { $bundle = $b; break }
  }
  if ($bundle) { break }
}
if (-not $bundle -and (Test-Path -LiteralPath (Join-Path $base 'editor-app-path.txt') -PathType Leaf)) {
  $recordedDir = ([IO.File]::ReadAllText((Join-Path $base 'editor-app-path.txt'))).Trim()
  $bundle = Resolve-EditorBundle -Root $recordedDir
}
if (-not $bundle) { exit 2 }

$extRoot = Join-Path $userProfileRoot ($bundle.DataFolderName + '\extensions')
$polyfillBanner = '/*__emtroly_disposable_polyfill__*/'
$polyfillCode = $polyfillBanner + ';(function(g){if(!Symbol.dispose)Symbol.dispose=Symbol.for("nodejs.dispose");if(!Symbol.asyncDispose)Symbol.asyncDispose=Symbol.for("nodejs.asyncDispose");if(typeof g.SuppressedError==="undefined"){g.SuppressedError=class SuppressedError extends Error{constructor(e,s,m){super(m);this.name="SuppressedError";this.error=e;this.suppressed=s}}}if(typeof g.DisposableStack==="undefined"){g.DisposableStack=class DisposableStack{constructor(){this._s=[];this._d=false}get disposed(){return this._d}use(v){if(this._d)throw new ReferenceError("DisposableStack is disposed");if(v!=null){const f=v[Symbol.dispose];if(typeof f!=="function")throw new TypeError("Object is not disposable");this._s.push(()=>f.call(v))}return v}adopt(v,f){if(this._d)throw new ReferenceError("DisposableStack is disposed");if(typeof f!=="function")throw new TypeError("onDispose is not a function");this._s.push(()=>f(v));return v}defer(f){if(this._d)throw new ReferenceError("DisposableStack is disposed");if(typeof f!=="function")throw new TypeError("onDispose is not a function");this._s.push(()=>f())}move(){if(this._d)throw new ReferenceError("DisposableStack is disposed");const n=new g.DisposableStack();n._s=this._s;this._s=[];this._d=true;return n}dispose(){if(this._d)return;this._d=true;let e,h=false;while(this._s.length){const fn=this._s.pop();try{fn()}catch(err){e=h?new g.SuppressedError(err,e,"An error was suppressed during disposal"):err;h=true}}if(h)throw e}[Symbol.dispose](){this.dispose()}}}if(typeof g.AsyncDisposableStack==="undefined"){g.AsyncDisposableStack=class AsyncDisposableStack{constructor(){this._s=[];this._d=false}get disposed(){return this._d}use(v){if(this._d)throw new ReferenceError("AsyncDisposableStack is disposed");if(v!=null){const a=v[Symbol.asyncDispose],s=v[Symbol.dispose];if(typeof a==="function")this._s.push(()=>a.call(v));else if(typeof s==="function")this._s.push(()=>s.call(v));else throw new TypeError("Object is not async disposable")}return v}adopt(v,f){if(this._d)throw new ReferenceError("AsyncDisposableStack is disposed");if(typeof f!=="function")throw new TypeError("onDispose is not a function");this._s.push(()=>f(v));return v}defer(f){if(this._d)throw new ReferenceError("AsyncDisposableStack is disposed");if(typeof f!=="function")throw new TypeError("onDispose is not a function");this._s.push(()=>f())}move(){if(this._d)throw new ReferenceError("AsyncDisposableStack is disposed");const n=new g.AsyncDisposableStack();n._s=this._s;this._s=[];this._d=true;return n}async disposeAsync(){if(this._d)return;this._d=true;let e,h=false;while(this._s.length){const fn=this._s.pop();try{await fn()}catch(err){e=h?new g.SuppressedError(err,e,"An error was suppressed during disposal"):err;h=true}}if(h)throw e}[Symbol.asyncDispose](){return this.disposeAsync()}}}})(globalThis);'
if (Test-Path -LiteralPath $extRoot -PathType Container) {
  $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
  foreach ($ed in @(Get-ChildItem -LiteralPath $extRoot -Directory -Filter 'openai.chatgpt-*' -ErrorAction SilentlyContinue)) {
    $extJs = Join-Path $ed.FullName 'out\extension.js'
    if (Test-Path -LiteralPath $extJs -PathType Leaf) {
      try {
        $raw = [IO.File]::ReadAllText($extJs, [System.Text.Encoding]::UTF8)
        $patched = $raw
        if ($patched.Contains('if(i&&l===o){using p=n(u)}}')) {
          $patched = $patched.Replace('if(i&&l===o){using p=n(u)}}', 'if(i&&l===o){let p=n(u);p?.[Symbol.dispose]?.()}}')
        }
        if (-not $patched.StartsWith($polyfillBanner) -and ($patched.Contains('DisposableStack') -or $patched.Contains('Symbol.dispose'))) {
          $patched = $polyfillCode + $patched
        }
        if ($patched -cne $raw) {
          [IO.File]::WriteAllText($extJs, $patched, $utf8NoBom)
        }
      } catch { }
    }
  }
}

$appRoot = $bundle.AppDir
$editor = $bundle.Editor
$shell = New-Object -ComObject WScript.Shell
$temporaryShortcut = Join-Path $env:TEMP ('emtroly-repair-' + [guid]::NewGuid().ToString('N') + '.lnk')
$shortcut = $shell.CreateShortcut($temporaryShortcut)
$shortcut.TargetPath = $editor
$shortcut.Arguments = ''
$shortcut.WorkingDirectory = $appRoot
$shortcut.IconLocation = $editor + ',0'
$shortcut.Description = 'Antigravity IDE'
$shortcut.Save()

$repairedMoved = $false
for ($scTry = 1; $scTry -le 3; $scTry++) {
  try {
    if (Test-Path -LiteralPath $shortcutPath) { Remove-Item -LiteralPath $shortcutPath -Force }
    [IO.File]::Move($temporaryShortcut, $shortcutPath)
    $repairedMoved = $true
    break
  } catch {
    if ($scTry -lt 3) { Start-Sleep -Milliseconds (400 * $scTry) }
  }
}
if (-not $repairedMoved -and $startMenuShortcutPath -and ($shortcutPath -ine $startMenuShortcutPath) -and (Test-Path -LiteralPath (Split-Path -Parent $startMenuShortcutPath) -PathType Container)) {
  try {
    if (Test-Path -LiteralPath $startMenuShortcutPath) { Remove-Item -LiteralPath $startMenuShortcutPath -Force }
    [IO.File]::Move($temporaryShortcut, $startMenuShortcutPath)
    $shortcutPath = $startMenuShortcutPath
    $repairedMoved = $true
  } catch { }
}
if (-not $repairedMoved) { throw 'shortcut-verification-failed' }
$saved = $shell.CreateShortcut($shortcutPath)
$savedTargetNorm = if ($saved.TargetPath -and (Test-Path -LiteralPath $saved.TargetPath)) { (Get-Item -LiteralPath $saved.TargetPath).FullName } else { [string]$saved.TargetPath }
$editorNorm = (Get-Item -LiteralPath $editor).FullName
$savedWorkNorm = if ($saved.WorkingDirectory -and (Test-Path -LiteralPath $saved.WorkingDirectory)) { (Get-Item -LiteralPath $saved.WorkingDirectory).FullName.TrimEnd('\') } else { ([string]$saved.WorkingDirectory).TrimEnd('\') }
$appRootNorm = (Get-Item -LiteralPath $appRoot).FullName.TrimEnd('\')
if ($savedTargetNorm -ine $editorNorm -or $savedWorkNorm -ine $appRootNorm) { throw 'shortcut-verification-failed' }

foreach ($oldSc in @($legacyIsolatedShortcut, $legacyVnShortcut, $legacyStartMenuShortcut, (Join-Path $base 'launch-antigravity.vbs'))) {
  if ($oldSc -and (Test-Path -LiteralPath $oldSc -PathType Leaf)) {
    Remove-Item -LiteralPath $oldSc -Force -ErrorAction SilentlyContinue
  }
}
exit 0
