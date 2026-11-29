[CmdletBinding()]
param(
  [Parameter(Mandatory=$true)][psobject]$Settings,
  [Parameter(Mandatory=$true)][string]$StatusFile,
  [switch]$CheckOnly,
  [ValidateSet('all', 'ide-only', 'extension-only', 'cli-runtime-only')][string]$ComponentMode = 'all',
  [switch]$AllowUpdateExisting
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$ideVersion = '2.7.0'
$ideUrl = 'https://edgedl.me.gvt1.com/edgedl/release2/j0qc3/antigravity/stable/2.7.0-4507555968450560/windows-x64/Antigravity%20IDE.exe'
$ideHash = '307c7a41b050ffe742fd4dd1045050df1464de219271f74b5f6c269e9e00c822'
$extensionVersion = '26.51111.21308'
$extensionUrl = 'https://open-vsx.org/api/openai/chatgpt/win32-x64/26.51111.21308/file/openai.chatgpt-26.51111.21308@win32-x64.vsix'
$extensionHash = '5abdd18242a77e85e60b8b727231924c4cdf048fdf5c39079e5d811390c3fca8'
$prebuiltExtensionUrl = "https://github.com/workanhlaptrinh123/installer_emtroly/releases/latest/download/codex-extension-$extensionVersion-win32-x64.vsix"
$minIdeProductVersion = '1.107.0'
$base = Join-Path $env:LOCALAPPDATA 'EmTroLy'
$userData = Join-Path $base 'Antigravity\UserData'
$extensions = Join-Path $base 'Antigravity\Extensions'
$codexHome = Join-Path $base 'Codex'
$jobId = [string]$Settings.job_id
if ($jobId -cnotmatch '^[a-f0-9]{32}$') { throw 'invalid-editor-job' }
$receipt = Join-Path $base 'installer-job.txt'
$resuming = $false
$recoveryBackup = $null
# A dedicated destination lets a retry reuse only the IDE installed by this job.
$appDir = Join-Path $env:LOCALAPPDATA ('Programs\EmTroLy-Antigravity-IDE-' + $jobId)
$editor = Join-Path $appDir 'Antigravity IDE.exe'
$editorCli = Join-Path $appDir 'bin\antigravity-ide.cmd'
$shortcutPath = Join-Path ([Environment]::GetFolderPath('Desktop')) 'EmTroLy - Antigravity.lnk'
$programsFolder = if ($env:EMTROLY_TEST_PROGRAMS_DIR) { $env:EMTROLY_TEST_PROGRAMS_DIR } else { [Environment]::GetFolderPath('Programs') }
$startMenuShortcutPath = if ($programsFolder) { Join-Path $programsFolder 'EmTroLy - Antigravity.lnk' } else { '' }
$downloadDir = Join-Path $env:TEMP ('emtroly-editor-' + [guid]::NewGuid().ToString('N'))
$activationProbe = Join-Path $PSScriptRoot 'activation-probe'
$activationTest = Join-Path $activationProbe 'test.js'

function Write-EditorStatus([string]$Text) {
  if ([string]::IsNullOrWhiteSpace($StatusFile)) { return }
  $bytes = [System.Text.Encoding]::UTF8.GetBytes([string]$Text)
  for ($attempt = 1; $attempt -le 12; $attempt++) {
    $fs = $null
    try {
      $share = [System.IO.FileShare]::ReadWrite -bor [System.IO.FileShare]::Delete
      $fs = New-Object System.IO.FileStream($StatusFile, [System.IO.FileMode]::OpenOrCreate, [System.IO.FileAccess]::Write, $share)
      $fs.SetLength(0)
      if ($bytes.Length -gt 0) { $fs.Write($bytes, 0, $bytes.Length) }
      $fs.Flush()
      return
    } catch {
      if ($attempt -lt 12) { Start-Sleep -Milliseconds 25 }
    } finally {
      if ($null -ne $fs) { try { $fs.Dispose() } catch { } }
    }
  }
}

function Set-PrivateDirectoryAcl([string]$Path) {
  $acl = New-Object Security.AccessControl.DirectorySecurity
  $acl.SetAccessRuleProtection($true, $false)
  $inherit = [Security.AccessControl.InheritanceFlags]::ContainerInherit -bor [Security.AccessControl.InheritanceFlags]::ObjectInherit
  $user = [Security.Principal.WindowsIdentity]::GetCurrent().User
  $system = New-Object Security.Principal.SecurityIdentifier('S-1-5-18')
  foreach ($identity in @($user, $system)) {
    $rule = New-Object Security.AccessControl.FileSystemAccessRule($identity, [Security.AccessControl.FileSystemRights]::FullControl, $inherit, [Security.AccessControl.PropagationFlags]::None, [Security.AccessControl.AccessControlType]::Allow)
    $acl.AddAccessRule($rule)
  }
  if (Test-Path -LiteralPath $Path -PathType Container) {
    [IO.Directory]::SetAccessControl($Path, $acl)
  } else {
    [void][IO.Directory]::CreateDirectory($Path, $acl)
  }
}

function New-PrivateDirectory([string]$Path) {
  if (Test-Path -LiteralPath $Path) { throw 'editor-data-exists' }
  Set-PrivateDirectoryAcl $Path
}

function Get-VerifiedDownload([string]$Url, [string]$Path, [string]$Hash, [string]$Algorithm = 'SHA256') {
  $hashAlgo = if ($Algorithm -ieq 'SHA512') { 'SHA512' } else { 'SHA256' }
  $maxAttempts = if ($env:EMTROLY_DOWNLOAD_RETRIES -match '^[1-5]$') { [int]$env:EMTROLY_DOWNLOAD_RETRIES } else { 3 }
  $legacyTransport = { Invoke-WebRequest -UseBasicParsing -Uri $Url -OutFile $Path -TimeoutSec 900 }
  $iwrCmd = Get-Command Invoke-WebRequest -ErrorAction SilentlyContinue
  $useLegacy = ($legacyTransport.ToString() -notmatch 'Invoke-WebRequest') -or
    ($iwrCmd -and $iwrCmd.CommandType -eq 'Function') -or
    ($Url -notmatch '^https?://')
  if (-not $useLegacy) {
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    [Net.ServicePointManager]::DefaultConnectionLimit = 16
    [Net.ServicePointManager]::Expect100Continue = $false
  }
  $label = if ($Url -match 'cli_windows_x64') { 'Antigravity runtime CLI' } elseif ($Url -match '\.vsix($|\?)') { 'Codex Extension' } else { 'Antigravity IDE' }
  $knownTotalBytes = if ($Url -match 'cli_windows_x64') { 245461240L } elseif ($Url -match '\.vsix($|\?)') { 389000000L } else { 199649432L }
  $partPath = "$Path.part"
  if (Test-Path -LiteralPath $Path -PathType Leaf) { Remove-Item -LiteralPath $Path -Force -ErrorAction SilentlyContinue }
  if (Test-Path -LiteralPath $partPath -PathType Leaf) { Remove-Item -LiteralPath $partPath -Force -ErrorAction SilentlyContinue }

  $downloaded = $false
  for ($attempt = 1; $attempt -le $maxAttempts; $attempt++) {
    $resp = $null
    $inStream = $null
    $outStream = $null
    try {
      if ($useLegacy) {
        if (Test-Path -LiteralPath $Path -PathType Leaf) { Remove-Item -LiteralPath $Path -Force -ErrorAction SilentlyContinue }
        & $legacyTransport
      } else {
        $resumePos = if (Test-Path -LiteralPath $partPath -PathType Leaf) { (Get-Item -LiteralPath $partPath).Length } else { 0L }
        if ($resumePos -gt 0 -and ((Get-FileHash -LiteralPath $partPath -Algorithm $hashAlgo).Hash -ieq $Hash)) {
          Move-Item -LiteralPath $partPath -Destination $Path -Force
          $downloaded = $true
          break
        }
        $req = [System.Net.HttpWebRequest]::Create([uri]$Url)
        $req.UserAgent = 'AnhLapTrinh-EmTroLy-Installer/1.0'
        $req.AllowAutoRedirect = $true
        $req.MaximumAutomaticRedirections = 10
        $req.Timeout = 30000
        $req.ReadWriteTimeout = 60000
        if ($resumePos -gt 0) { $req.AddRange([long]$resumePos) }
        $resp = $req.GetResponse()
        $isPartial = ([int]$resp.StatusCode -eq 206)
        $respLen = [long]$resp.ContentLength
        if ($isPartial) {
          if ($respLen -gt 0) { $knownTotalBytes = $resumePos + $respLen }
          $fileMode = [System.IO.FileMode]::Append
          $readTotal = $resumePos
        } else {
          if ($respLen -gt 0) { $knownTotalBytes = $respLen }
          $fileMode = [System.IO.FileMode]::Create
          $readTotal = 0L
        }
        $inStream = $resp.GetResponseStream()
        $outStream = New-Object System.IO.FileStream($partPath, $fileMode, [System.IO.FileAccess]::Write, [System.IO.FileShare]::Read, 262144)
        $buf = New-Object byte[] 262144
        $sessionRead = 0L
        $sw = [Diagnostics.Stopwatch]::StartNew()
        $lastTick = -2000L
        while (($n = $inStream.Read($buf, 0, $buf.Length)) -gt 0) {
          $outStream.Write($buf, 0, $n)
          $readTotal += $n
          $sessionRead += $n
          if (($sw.ElapsedMilliseconds - $lastTick) -ge 450) {
            $lastTick = $sw.ElapsedMilliseconds
            if ((Get-Command Write-EditorStatus -ErrorAction SilentlyContinue) -and $StatusFile) {
              $mbCur = [Math]::Round($readTotal / 1MB, 1)
              $spd = [Math]::Round(($sessionRead / 1MB) / [Math]::Max(0.1, $sw.Elapsed.TotalSeconds), 1)
              if ($knownTotalBytes -gt 0) {
                $pct = [Math]::Min(99, [int][Math]::Floor(($readTotal * 100.0) / $knownTotalBytes))
                $mbMax = [Math]::Round($knownTotalBytes / 1MB, 0)
                try { Write-EditorStatus "Đang tải $label... $pct% ($mbCur / $mbMax MB · $spd MB/s)" } catch { }
              } else {
                try { Write-EditorStatus "Đang tải $label... ($mbCur MB · $spd MB/s)" } catch { }
              }
            }
          }
        }
        $outStream.Flush()
        $outStream.Dispose(); $outStream = $null
        $inStream.Dispose(); $inStream = $null
        $resp.Close(); $resp = $null
        if ((Get-FileHash -LiteralPath $partPath -Algorithm $hashAlgo).Hash -ieq $Hash) {
          Move-Item -LiteralPath $partPath -Destination $Path -Force
        } else {
          Remove-Item -LiteralPath $partPath -Force -ErrorAction SilentlyContinue
          throw 'editor-download-partial-checksum'
        }
      }
      $downloaded = $true
      break
    } catch {
      if ($outStream) { try { $outStream.Flush() } catch { }; try { $outStream.Dispose() } catch { } }
      if ($inStream) { try { $inStream.Dispose() } catch { } }
      if ($resp) { try { $resp.Close() } catch { } }

      # If Schannel failed after downloading >= 0 bytes, try Node OpenSSL ChaCha20 range resume FIRST if Node is installed on the machine
      if (-not $useLegacy) {
        $nodeHelper = $null
        $cmdN = @(Get-Command node.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1)
        if ($cmdN.Count -gt 0 -and $cmdN[0].Source) { $nodeHelper = $cmdN[0].Source }
        elseif ($env:LOCALAPPDATA) {
          $depNs = @(Get-ChildItem (Join-Path $env:LOCALAPPDATA 'MemberInstaller\dependencies\node-*\node.exe') -ErrorAction SilentlyContinue | Select-Object -First 1)
          if ($depNs.Count -gt 0) { $nodeHelper = $depNs[0].FullName }
        }
        if (-not $nodeHelper -and $env:ProgramFiles) {
          $pfNode = Join-Path $env:ProgramFiles 'nodejs\node.exe'
          if (Test-Path -LiteralPath $pfNode -PathType Leaf) { $nodeHelper = $pfNode }
        }
        if ($nodeHelper) {
          try {
            $nodeDlScript = @'
const fs=require('fs'),https=require('https'),http=require('http'),crypto=require('crypto');
const [,,url0,part,hash,stFile,lbl,totStr,algName]=process.argv;
let knownTotal=Number(totStr)||0;
function wStat(m){if(!stFile)return;try{fs.writeFileSync(stFile,m,'utf8');}catch{}}
function dlChunk(u,pos,hops,stag){
  if(hops>120||stag>=8)return Promise.reject(new Error('node-hops-exhausted'));
  return new Promise((res,rej)=>{
    const lib=u.startsWith('https:')?https:http;
    const opts=u.startsWith('https:')?{headers:{'User-Agent':'AnhLapTrinh-EmTroLy-Installer/1.0',Range:'bytes='+pos+'-'},ciphers:'TLS_CHACHA20_POLY1305_SHA256:ECDHE-RSA-CHACHA20-POLY1305:ECDHE-ECDSA-CHACHA20-POLY1305:DEFAULT',minVersion:'TLSv1.2',maxVersion:'TLSv1.2',timeout:30000}:{headers:{'User-Agent':'AnhLapTrinh-EmTroLy-Installer/1.0',Range:'bytes='+pos+'-'},timeout:30000};
    const req=lib.get(u,opts,(r)=>{
      if([301,302,303,307,308].includes(r.statusCode)&&r.headers.location){
        r.resume();
        const nxt=new URL(r.headers.location,u).toString();
        return dlChunk(nxt,pos,hops,stag).then(res,rej);
      }
      if(r.statusCode!==200&&r.statusCode!==206){r.resume();return rej(new Error('http-'+r.statusCode));}
      const cl=Number(r.headers['content-length']||0);
      if(r.statusCode===206&&cl>0)knownTotal=pos+cl;
      else if(r.statusCode===200&&cl>0){knownTotal=cl;pos=0;}
      const mode=r.statusCode===206?'a':'w';
      const out=fs.createWriteStream(part,{flags:mode});
      let cur=pos,lastT=Date.now(),startedAt=Date.now(),got=0;
      r.on('data',(c)=>{
        out.write(c);cur+=c.length;got+=c.length;
        const now=Date.now();
        if(now-lastT>=450){
          lastT=now;
          const mb=(cur/1048576).toFixed(1),mx=(knownTotal/1048576).toFixed(0);
          const pct=knownTotal>0?Math.min(99,Math.floor(cur*100/knownTotal)):0;
          const spd=((got/1048576)/Math.max(0.1,(now-startedAt)/1000)).toFixed(1);
          wStat('Đang tải '+lbl+'... '+pct+'% ('+mb+' / '+mx+' MB · '+spd+' MB/s)');
        }
      });
      r.on('end',()=>{out.end(()=>res({done:true,got}));});
      r.on('error',()=>{out.end(()=>res({done:false,got}));});
    });
    req.setTimeout(30000,()=>{req.destroy(new Error('timeout'));});
    req.on('error',()=>{let sz=0;try{sz=fs.statSync(part).size;}catch{};res({done:false,got:Math.max(0,sz-pos)});});
  }).then((st)=>{
    const sz=fs.existsSync(part)?fs.statSync(part).size:0;
    if(st.done||(knownTotal>0&&sz>=knownTotal)){
      const hObj=crypto.createHash((algName||'sha256').toLowerCase()),fBuf=Buffer.allocUnsafe(262144),fd=fs.openSync(part,'r');
      let bytesR=0;while((bytesR=fs.readSync(fd,fBuf,0,fBuf.length,null))>0){hObj.update(fBuf.subarray(0,bytesR));}
      fs.closeSync(fd);
      const h=hObj.digest('hex');
      if(h.toLowerCase()===hash.toLowerCase())return 'OK';
      if(st.done){try{fs.unlinkSync(part);}catch{};return dlChunk(url0,0,hops+1,stag+1);}
    }
    const nxtStag=sz>pos?0:stag+1;
    return new Promise((r2)=>setTimeout(r2,150)).then(()=>dlChunk(url0,sz,hops+1,nxtStag));
  });
}
const startPos=fs.existsSync(part)?fs.statSync(part).size:0;
dlChunk(url0,startPos,1,0).then((ok)=>{if(ok==='OK')process.exit(0);process.exit(1);}).catch(()=>process.exit(1));
'@
            $nodeJsFile = $partPath + '.dl.js'
            [IO.File]::WriteAllText($nodeJsFile, $nodeDlScript, (New-Object System.Text.UTF8Encoding($false)))
            $prevIa32 = $env:OPENSSL_ia32cap
            $prevNOpts = $env:NODE_OPTIONS
            $prevEaN = $ErrorActionPreference
            try {
              $env:OPENSSL_ia32cap = '~0x200000200000000'
              $env:NODE_OPTIONS = '--tls-max-v1.2'
              $ErrorActionPreference = 'Continue'
              & $nodeHelper $nodeJsFile $Url $partPath $Hash ([string]$StatusFile) $label ([string]$knownTotalBytes) $hashAlgo.ToLowerInvariant() *> $null
              if ($LASTEXITCODE -eq 0 -and (Test-Path -LiteralPath $partPath -PathType Leaf) -and ((Get-FileHash -LiteralPath $partPath -Algorithm $hashAlgo).Hash -ieq $Hash)) {
                Move-Item -LiteralPath $partPath -Destination $Path -Force
                $downloaded = $true
              }
            } finally {
              $ErrorActionPreference = $prevEaN
              if ($null -ne $prevIa32) { $env:OPENSSL_ia32cap = $prevIa32 } else { Remove-Item Env:OPENSSL_ia32cap -ErrorAction SilentlyContinue }
              if ($null -ne $prevNOpts) { $env:NODE_OPTIONS = $prevNOpts } else { Remove-Item Env:NODE_OPTIONS -ErrorAction SilentlyContinue }
              Remove-Item -LiteralPath $nodeJsFile -Force -ErrorAction SilentlyContinue
            }
            if ($downloaded) { break }
          } catch { }
        }
      }

      $curlExe = Join-Path $env:SystemRoot 'System32\curl.exe'
      if (-not $useLegacy -and (Test-Path -LiteralPath $curlExe -PathType Leaf)) {
        $prevEaCurl = $ErrorActionPreference
        try {
          $ErrorActionPreference = 'Continue'
          $stagnant = 0
          for ($hop = 1; $hop -le 120 -and $stagnant -lt 8; $hop++) {
            $curBytes = if (Test-Path -LiteralPath $partPath -PathType Leaf) { (Get-Item -LiteralPath $partPath).Length } else { 0L }
            if ((Get-Command Write-EditorStatus -ErrorAction SilentlyContinue) -and $StatusFile) {
              $mbHop = [Math]::Round($curBytes / 1MB, 1)
              $mbMaxH = [Math]::Round($knownTotalBytes / 1MB, 0)
              $pctHop = if ($knownTotalBytes -gt 0) { [Math]::Min(99, [int][Math]::Floor(($curBytes * 100.0) / $knownTotalBytes)) } else { 0 }
              try { Write-EditorStatus "Đang tải nối tiếp $label... $pctHop% ($mbHop / $mbMaxH MB · chặng $hop)" } catch { }
            }
            & $curlExe -sS --fail --location --http1.1 --tlsv1.2 --connect-timeout 25 --max-time 180 --speed-limit 10240 --speed-time 15 -A 'AnhLapTrinh-EmTroLy-Installer/1.0' -C - -o $partPath $Url 2>$null
            $curlRc = $LASTEXITCODE
            if (Test-Path -LiteralPath $partPath -PathType Leaf) {
              $newBytes = (Get-Item -LiteralPath $partPath).Length
              if ($curlRc -eq 0 -or ($knownTotalBytes -gt 0 -and $newBytes -ge $knownTotalBytes)) {
                if ((Get-FileHash -LiteralPath $partPath -Algorithm $hashAlgo).Hash -ieq $Hash) {
                  Move-Item -LiteralPath $partPath -Destination $Path -Force
                  $downloaded = $true
                  break
                }
                if ($curlRc -eq 0) {
                  # Full file completed with wrong hash (corrupt bytes cached in part); reset part once
                  Remove-Item -LiteralPath $partPath -Force -ErrorAction SilentlyContinue
                  $stagnant++
                  continue
                }
              }
              if ($curlRc -eq 33 -or $newBytes -lt $curBytes) {
                Remove-Item -LiteralPath $partPath -Force -ErrorAction SilentlyContinue
                $stagnant++
              } elseif ($newBytes -gt $curBytes) {
                $stagnant = 0
              } else {
                $stagnant++
              }
            } else {
              $stagnant++
            }
            if ($hop -lt 120) { Start-Sleep -Milliseconds 150 }
          }
          if ($downloaded) { break }
        } catch {
        } finally {
          $ErrorActionPreference = $prevEaCurl
        }
      }
      if ($useLegacy -and (Test-Path -LiteralPath $Path -PathType Leaf)) { Remove-Item -LiteralPath $Path -Force -ErrorAction SilentlyContinue }
      if ($attempt -lt $maxAttempts) { Start-Sleep -Milliseconds (500 * $attempt) }
    }
  }
  if (-not $downloaded) {
    if (Test-Path -LiteralPath $partPath -PathType Leaf) { Remove-Item -LiteralPath $partPath -Force -ErrorAction SilentlyContinue }
    if (Test-Path -LiteralPath $Path -PathType Leaf) { Remove-Item -LiteralPath $Path -Force -ErrorAction SilentlyContinue }
    throw 'editor-download-failed'
  }
  if ((Get-FileHash -LiteralPath $Path -Algorithm $hashAlgo).Hash -ine $Hash) {
    Remove-Item -LiteralPath $Path -Force -ErrorAction SilentlyContinue
    throw 'editor-download-checksum'
  }
}

function Compare-EmTroLyVersion {
  param(
    [string]$Current = '',
    [string]$Target = ''
  )
  $splitVer = {
    param([string]$Raw)
    $clean = ([string]$Raw).Trim().TrimStart('v', 'V')
    $noBuild = ($clean -split '\+')[0]
    $dashIdx = $noBuild.IndexOf('-')
    $mainStr = if ($dashIdx -ge 0) { $noBuild.Substring(0, $dashIdx) } else { $noBuild }
    $preStr = if ($dashIdx -ge 0) { $noBuild.Substring($dashIdx + 1) } else { '' }
    $nums = @()
    foreach ($seg in @($mainStr -split '\.')) {
      $v = 0
      if ([int]::TryParse($seg, [ref]$v)) { $nums += $v } else { $nums += 0 }
    }
    while ($nums.Count -lt 3) { $nums += 0 }
    return [pscustomobject]@{ Nums = $nums; Pre = $preStr }
  }
  $a = & $splitVer $Current
  $b = & $splitVer $Target
  $maxLen = [Math]::Max($a.Nums.Count, $b.Nums.Count)
  for ($i = 0; $i -lt $maxLen; $i++) {
    $av = if ($i -lt $a.Nums.Count) { [int]$a.Nums[$i] } else { 0 }
    $bv = if ($i -lt $b.Nums.Count) { [int]$b.Nums[$i] } else { 0 }
    if ($av -lt $bv) { return -1 }
    if ($av -gt $bv) { return 1 }
  }
  if ([string]::IsNullOrWhiteSpace($a.Pre) -and -not [string]::IsNullOrWhiteSpace($b.Pre)) { return 1 }
  if (-not [string]::IsNullOrWhiteSpace($a.Pre) -and [string]::IsNullOrWhiteSpace($b.Pre)) { return -1 }
  if ($a.Pre -ceq $b.Pre) { return 0 }
  return [string]::CompareOrdinal($a.Pre, $b.Pre)
}

function Test-TrustedOpenVsxUrl {
  param([string]$Url = '', [bool]$AllowLoopback = $false)
  if ([string]::IsNullOrWhiteSpace($Url)) { return $false }
  $parsed = $null
  if (-not [uri]::TryCreate($Url.Trim(), [System.UriKind]::Absolute, [ref]$parsed)) { return $false }
  if ($AllowLoopback -and $parsed.Scheme -ieq 'http' -and $parsed.Host -ieq '127.0.0.1') { return $true }
  if ($parsed.Scheme -ine 'https') { return $false }
  $h = ([string]$parsed.Host).ToLowerInvariant()
  return ($h -eq 'open-vsx.org' -or $h.EndsWith('.open-vsx.org'))
}

function Test-TrustedCodexAssetUrl {
  param([string]$Url = '')
  if ([string]::IsNullOrWhiteSpace($Url)) { return $false }
  $parsed = $null
  if (-not [uri]::TryCreate($Url.Trim(), [System.UriKind]::Absolute, [ref]$parsed)) { return $false }
  if ($parsed.Scheme -ieq 'http' -and $parsed.Host -in @('127.0.0.1', 'localhost')) { return $true }
  if ($parsed.Scheme -ine 'https') { return $false }
  $h = ([string]$parsed.Host).ToLowerInvariant()
  return ($h -eq 'github.com' -or $h.EndsWith('.github.com') -or $h -eq 'githubusercontent.com' -or $h.EndsWith('.githubusercontent.com') -or $h -eq 'open-vsx.org' -or $h.EndsWith('.open-vsx.org'))
}

function Resolve-LatestCodexExtensionTarget {
  param([bool]$AllowRemote = $true)
  $customMetaUrl = if ($env:EMTROLY_CODEX_OPENVSX_URL) { $env:EMTROLY_CODEX_OPENVSX_URL.Trim() } else { '' }
  $skipRemote = (-not $AllowRemote) -or ($env:EMTROLY_SKIP_REMOTE_VERSION_CHECK -eq '1')
  if ($skipRemote -and -not $customMetaUrl) {
    return [pscustomobject]@{
      Version        = $extensionVersion
      Url            = $extensionUrl
      Hash           = $extensionHash
      RemoteResolved = $false
    }
  }
  $metaUrl = if ($customMetaUrl) { $customMetaUrl } else { 'https://open-vsx.org/api/openai/chatgpt/win32-x64/latest' }
  $allowLoopback = ($customMetaUrl -match '^http://127\.0\.0\.1:\d+')
  if (-not (Test-TrustedOpenVsxUrl -Url $metaUrl -AllowLoopback $allowLoopback)) {
    return [pscustomobject]@{ Version = $extensionVersion; Url = $extensionUrl; Hash = $extensionHash; RemoteResolved = $false }
  }
  try {
    try { [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]3072 -bor [Net.SecurityProtocolType]12288 } catch { [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 }
    $meta = Invoke-RestMethod -UseBasicParsing -Method Get -Uri $metaUrl -TimeoutSec 8 -MaximumRedirection 3
    $remoteVer = if ($meta -and $meta.version) { ([string]$meta.version).Trim() } else { '' }
    $dlUrl = if ($meta -and $meta.files -and $meta.files.download) { ([string]$meta.files.download).Trim() } else { '' }
    $shaUrl = if ($meta -and $meta.files -and $meta.files.sha256) { ([string]$meta.files.sha256).Trim() } else { '' }
    if ($remoteVer -match '^\d+\.\d+\.\d+$' -and
        (Compare-EmTroLyVersion -Current $remoteVer -Target $extensionVersion) -ge 0 -and
        (Test-TrustedOpenVsxUrl -Url $dlUrl -AllowLoopback $allowLoopback) -and
        (Test-TrustedOpenVsxUrl -Url $shaUrl -AllowLoopback $allowLoopback)) {
      $shaResp = Invoke-WebRequest -UseBasicParsing -Method Get -Uri $shaUrl -TimeoutSec 8 -MaximumRedirection 3
      $shaTxt = if ($shaResp.Content -is [byte[]]) { [System.Text.Encoding]::UTF8.GetString($shaResp.Content) } else { [string]$shaResp.Content }
      $mSha = [regex]::Match($shaTxt, '(?i)\b([a-f0-9]{64})\b')
      if ($mSha.Success) {
        return [pscustomobject]@{
          Version        = $remoteVer
          Url            = $dlUrl
          Hash           = $mSha.Groups[1].Value.ToLowerInvariant()
          RemoteResolved = $true
        }
      }
    }
  } catch { }
  $assetUrl = if ($env:EMTROLY_CODEX_PREBUILT_VSIX_URL) { $env:EMTROLY_CODEX_PREBUILT_VSIX_URL.Trim() } else { $prebuiltExtensionUrl }
  $assetShaUrl = if ($env:EMTROLY_CODEX_PREBUILT_VSIX_SHA256_URL) { $env:EMTROLY_CODEX_PREBUILT_VSIX_SHA256_URL.Trim() } else { $assetUrl + '.sha256' }
  if ((Test-TrustedCodexAssetUrl -Url $assetUrl) -and (Test-TrustedCodexAssetUrl -Url $assetShaUrl)) {
    try {
      $shaResp = Invoke-WebRequest -UseBasicParsing -Method Get -Uri $assetShaUrl -TimeoutSec 8 -MaximumRedirection 5
      $shaTxt = if ($shaResp.Content -is [byte[]]) { [System.Text.Encoding]::UTF8.GetString($shaResp.Content) } else { [string]$shaResp.Content }
      $mSha = [regex]::Match($shaTxt, '(?i)\b([a-f0-9]{64})\b')
      if ($mSha.Success) {
        return [pscustomobject]@{ Version = $extensionVersion; Url = $assetUrl; Hash = $mSha.Groups[1].Value.ToLowerInvariant(); RemoteResolved = $true }
      }
    } catch { }
  }
  return [pscustomobject]@{
    Version        = $extensionVersion
    Url            = $extensionUrl
    Hash           = $extensionHash
    RemoteResolved = $false
  }
}

function Install-AntigravityCliRuntime {
  param(
    [Parameter(Mandatory=$true)][string]$StagingDir,
    [switch]$PassThru
  )
  if (-not $env:USERPROFILE) {
    if ($PassThru) { return [pscustomobject]@{ Ready = $false; Skipped = $false; Version = ''; TargetVersion = '' } }
    return
  }
  $geminiBinDir = Join-Path $env:USERPROFILE '.gemini\bin'
  $agyExe = Join-Path $geminiBinDir 'agy.exe'
  $agySidecar = Join-Path $geminiBinDir 'agy.version.json'
  $defaultReleaseBase = 'https://antigravity-cli-auto-updater-974169037036.us-central1.run.app'
  $manifestUrl = if ($env:EMTROLY_AGY_CLI_MANIFEST_URL) { $env:EMTROLY_AGY_CLI_MANIFEST_URL } else { "$defaultReleaseBase/manifests/windows_amd64.json" }
  $pinnedCliVer = '1.5.18'
  $pinnedCliUrl = 'https://storage.googleapis.com/antigravity-public/antigravity-cli/1.5.18-6386224290725888/windows-x64/cli_windows_x64.exe'
  $pinnedCliSha512 = '53605db7013dfed51e8c416d51e0c17a3b5ad0750c13da5669954ba4a281318746be0cf8cde2b256cfdb4bfbdade4badad1a0503931f8458416184549afa06b6'

  $targetVer = $pinnedCliVer
  $targetUrl = $pinnedCliUrl
  $targetSha512 = $pinnedCliSha512
  try {
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    $mf = Invoke-RestMethod -UseBasicParsing -Method Get -Uri $manifestUrl -TimeoutSec 12
    if ($mf -and $mf.version -and $mf.url -and $mf.sha512) {
      $candUrl = ([string]$mf.url).Trim()
      $uriCand = $null
      if ([uri]::TryCreate($candUrl, [UriKind]::Absolute, [ref]$uriCand) -and
          ($uriCand.Scheme -eq 'https' -or ($uriCand.Scheme -eq 'http' -and $uriCand.Host -in @('127.0.0.1', 'localhost')))) {
        $targetVer = ([string]$mf.version).Trim()
        $targetUrl = $candUrl
        $targetSha512 = ([string]$mf.sha512).Trim()
      }
    }
  } catch { }

  # Remove abandoned temp/lock artifacts that Antigravity's stalled 30s self-downloader may have left behind
  if (Test-Path -LiteralPath $geminiBinDir -PathType Container) {
    Remove-Item -LiteralPath (Join-Path $geminiBinDir '.agy-install.lock') -Force -ErrorAction SilentlyContinue
    foreach ($tmpOld in @(Get-ChildItem -LiteralPath $geminiBinDir -Filter 'agy.tmp.*' -Force -ErrorAction SilentlyContinue)) {
      Remove-Item -LiteralPath $tmpOld.FullName -Recurse -Force -ErrorAction SilentlyContinue
    }
  }

  $alreadyReady = $false
  $resolvedInstalledVer = ''
  if (Test-Path -LiteralPath $agyExe -PathType Leaf) {
    try {
      $curSha512 = (Get-FileHash -LiteralPath $agyExe -Algorithm SHA512).Hash
      if ($curSha512 -ieq $targetSha512) {
        $alreadyReady = $true
        $resolvedInstalledVer = $targetVer
      } else {
        $verTestPsi = New-Object System.Diagnostics.ProcessStartInfo
        $verTestPsi.FileName = $agyExe
        $verTestPsi.Arguments = '--version'
        $verTestPsi.UseShellExecute = $false
        $verTestPsi.CreateNoWindow = $true
        $verTestPsi.RedirectStandardOutput = $true
        $verTestPsi.RedirectStandardError = $true
        $verTestProc = [System.Diagnostics.Process]::Start($verTestPsi)
        if ($verTestProc.WaitForExit(10000) -and $verTestProc.ExitCode -eq 0) {
          $verOut = ($verTestProc.StandardOutput.ReadToEnd() + ' ' + $verTestProc.StandardError.ReadToEnd()).Trim()
          $mVer = [regex]::Match($verOut, '(\d+\.\d+\.\d+)')
          if ($mVer.Success) {
            $resolvedInstalledVer = $mVer.Groups[1].Value
            if ((Compare-EmTroLyVersion -Current $resolvedInstalledVer -Target $targetVer) -ge 0) { $alreadyReady = $true }
          }
        } else {
          try { if (-not $verTestProc.HasExited) { $verTestProc.Kill() } } catch { }
        }
        try { $verTestProc.Dispose() } catch { }
      }
    } catch { }
  }

  if ($alreadyReady) {
    $dispCliVer = if ($resolvedInstalledVer) { $resolvedInstalledVer } else { $targetVer }
    Write-EditorStatus "✓ Antigravity Runtime CLI (agy.exe) đã ở phiên bản mới nhất (v$dispCliVer) — không cần tải lại."
  } else {
    [void][IO.Directory]::CreateDirectory($geminiBinDir)
    Write-EditorStatus "Đang tải Antigravity runtime CLI v$targetVer (~234 MB) để mở Antigravity IDE không bị lỗi mạng..."
    $stagedCli = Join-Path $StagingDir 'cli_windows_x64.exe'
    Get-VerifiedDownload -Url $targetUrl -Path $stagedCli -Hash $targetSha512 -Algorithm 'SHA512'
    if (Test-Path -LiteralPath $agyExe -PathType Leaf) {
      $oldBackup = Join-Path $geminiBinDir ('agy.exe.old.' + [guid]::NewGuid().ToString('N').Substring(0, 8))
      try { Move-Item -LiteralPath $agyExe -Destination $oldBackup -Force -ErrorAction SilentlyContinue } catch { }
    }
    Move-Item -LiteralPath $stagedCli -Destination $agyExe -Force
    foreach ($oldF in @(Get-ChildItem -LiteralPath $geminiBinDir -Filter 'agy.exe.old.*' -File -ErrorAction SilentlyContinue)) {
      Remove-Item -LiteralPath $oldF.FullName -Force -ErrorAction SilentlyContinue
    }
    $resolvedInstalledVer = $targetVer
  }

  if ((Test-Path -LiteralPath $agyExe -PathType Leaf) -and (-not $alreadyReady -or -not (Test-Path -LiteralPath $agySidecar -PathType Leaf))) {
    try {
      $stat = Get-Item -LiteralPath $agyExe
      $mtimeMs = [double]([DateTimeOffset]$stat.LastWriteTimeUtc).ToUnixTimeMilliseconds()
      $nowMs = [double]([DateTimeOffset]::UtcNow).ToUnixTimeMilliseconds()
      $actualSha512 = (Get-FileHash -LiteralPath $agyExe -Algorithm SHA512).Hash.ToLowerInvariant()
      $sidecarObj = [ordered]@{
        schemaVersion  = 1
        version        = $targetVer
        size           = [long]$stat.Length
        mtimeMs        = $mtimeMs
        ino            = 0
        installedAt    = [long]$nowMs
        sha512         = $actualSha512
        releaseBaseUrl = $defaultReleaseBase
        lastCheckAt    = [long]$nowMs
      }
      [IO.File]::WriteAllText($agySidecar, ($sidecarObj | ConvertTo-Json -Depth 4), (New-Object System.Text.UTF8Encoding($false)))
    } catch { }
  }
  if ($PassThru) {
    return [pscustomobject]@{
      Ready         = (Test-Path -LiteralPath $agyExe -PathType Leaf)
      Skipped       = [bool]$alreadyReady
      Version       = $(if ($resolvedInstalledVer) { $resolvedInstalledVer } else { $targetVer })
      TargetVersion = $targetVer
    }
  }
}

function Invoke-HiddenProcess([string]$Executable, [string]$Arguments, [int]$TimeoutSeconds) {
  $spCmd = Get-Command Start-Process -ErrorAction SilentlyContinue
  if ($spCmd -and $spCmd.CommandType -eq 'Function') {
    $process = Start-Process -FilePath $Executable -ArgumentList $Arguments -WindowStyle Hidden -PassThru
  } else {
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $Executable
    $psi.Arguments = $Arguments
    $psi.UseShellExecute = $false
    $psi.CreateNoWindow = $true
    $psi.WindowStyle = [System.Diagnostics.ProcessWindowStyle]::Hidden
    $psi.RedirectStandardInput = $true
    $process = [System.Diagnostics.Process]::Start($psi)
    try { $process.StandardInput.Close() } catch { }
  }
  if (-not $process.WaitForExit($TimeoutSeconds * 1000)) {
    try { Stop-Process -Id $process.Id -Force -ErrorAction SilentlyContinue } catch { }
    try { if (-not $process.HasExited) { $process.Kill() } } catch { }
    throw 'editor-process-timeout'
  }
  return $process.ExitCode
}

function Quote-Cmd([string]$Value) {
  if ($Value -match '[\r\n"%]') { throw 'editor-invalid-path' }
  return '"' + $Value + '"'
}

function Get-EditorRegistryDirectories($Entry) {
  $directories = @()
  $location = [Environment]::ExpandEnvironmentVariables(([string]$Entry.InstallLocation).Trim().Trim('"'))
  if ($location -and [IO.Path]::IsPathRooted($location)) { $directories += $location }
  foreach ($value in @([string]$Entry.DisplayIcon, [string]$Entry.UninstallString)) {
    $expanded = [Environment]::ExpandEnvironmentVariables($value.Trim())
    if ($expanded -match '^"([^"\r\n]+\.exe)"' -or $expanded -match '^(.+?\.exe)(?:,\s*-?\d+|\s|$)') {
      $executable = $Matches[1].Trim()
      if ([IO.Path]::IsPathRooted($executable)) { $directories += (Split-Path -Parent $executable) }
    }
  }
  return @($directories | Where-Object { $_ } | Select-Object -Unique)
}

function Get-PrivateEditorAppDirectories {
  $programsRoot = Join-Path $env:LOCALAPPDATA 'Programs'
  if (-not (Test-Path -LiteralPath $programsRoot -PathType Container)) { return @() }
  return @(Get-ChildItem -LiteralPath $programsRoot -Directory -Filter 'EmTroLy-Antigravity-IDE-*' -ErrorAction SilentlyContinue)
}

function Resolve-EditorBundle([string]$Root, [bool]$RequirePinnedVersion = $false) {
  if ([string]::IsNullOrWhiteSpace($Root) -or -not (Test-Path -LiteralPath $Root -PathType Container)) { return $null }
  $productPath = Join-Path $Root 'resources\app\product.json'
  if (-not (Test-Path -LiteralPath $productPath -PathType Leaf)) { return $null }
  $pairs = @(
    @{ Exe = 'Antigravity IDE.exe'; Cli = 'bin\antigravity-ide.cmd' },
    @{ Exe = 'Antigravity.exe'; Cli = 'bin\antigravity.cmd' }
  )
  $matchedExe = $null
  $matchedCli = $null
  foreach ($pair in $pairs) {
    $candidateExe = Join-Path $Root $pair.Exe
    $candidateCli = Join-Path $Root $pair.Cli
    if ((Test-Path -LiteralPath $candidateExe -PathType Leaf) -and (Test-Path -LiteralPath $candidateCli -PathType Leaf)) {
      $matchedExe = $candidateExe
      $matchedCli = $candidateCli
      break
    }
  }
  if (-not $matchedExe) { return $null }
  try {
    $product = Get-Content -LiteralPath $productPath -Raw | ConvertFrom-Json
    if ($product.applicationName -notin @('antigravity-ide', 'antigravity')) { return $null }
    if ([string]::IsNullOrWhiteSpace([string]$product.version)) { return $null }
    $ideVer = if ($product.PSObject.Properties['ideVersion']) { ([string]$product.ideVersion).Trim() } else { '' }
    if ($RequirePinnedVersion) {
      $prodOk = (Compare-EmTroLyVersion -Current ([string]$product.version) -Target $minIdeProductVersion) -ge 0
      $ideOk = (-not [string]::IsNullOrWhiteSpace($ideVer)) -and ((Compare-EmTroLyVersion -Current $ideVer -Target $ideVersion) -ge 0)
      if (-not $prodOk -and -not $ideOk) { return $null }
    }
    return [pscustomobject]@{
      AppDir     = $Root
      Editor     = $matchedExe
      EditorCli  = $matchedCli
      Version    = [string]$product.version
      IdeVersion = $ideVer
    }
  } catch {
    return $null
  }
}

function Test-EditorApplicationComplete([string]$Root) {
  return ($null -ne (Resolve-EditorBundle -Root $Root -RequirePinnedVersion $true))
}

function Test-EditorShortcutComplete([string]$Root, [string]$AppRoot) {
  $candidateShortcuts = @($shortcutPath)
  if ($startMenuShortcutPath) { $candidateShortcuts += $startMenuShortcutPath }
  $existingShortcut = @($candidateShortcuts | Where-Object { $_ -and (Test-Path -LiteralPath $_ -PathType Leaf) } | Select-Object -First 1)
  if ($existingShortcut.Count -eq 0) { return $false }
  try {
    $bundle = Resolve-EditorBundle -Root $AppRoot
    if (-not $bundle) { return $false }
    $launchPath = Join-Path $Root 'launch-antigravity.vbs'
    $launch = [IO.File]::ReadAllText($launchPath, [Text.Encoding]::Unicode)
    if ($launch -notmatch [regex]::Escape($bundle.Editor) -or
        $launch -notmatch 'CODEX_HOME' -or
        $launch -notmatch 'procEnv\.Remove' -or
        $launch -match 'ELECTRON_RUN_AS_NODE"\)\s*=\s*""' -or
        $launch -notmatch '--user-data-dir' -or
        $launch -notmatch '--extensions-dir') { return $false }
    $shell = New-Object -ComObject WScript.Shell
    $saved = $shell.CreateShortcut($existingShortcut[0])
    return $saved.TargetPath -ieq (Join-Path $env:SystemRoot 'System32\wscript.exe') -and
      $saved.Arguments -match [regex]::Escape($launchPath) -and
      $saved.WorkingDirectory -ieq $Root
  } catch {
    return $false
  }
}

function Test-EditorDataComplete([string]$Root) {
  foreach ($relative in @('installer-job.txt', 'Codex\config.toml', 'Codex\auth.json',
                           'Antigravity\UserData\User\settings.json', 'launch-antigravity.vbs')) {
    if (-not (Test-Path -LiteralPath (Join-Path $Root $relative) -PathType Leaf)) { return $false }
  }
  try {
    $savedJob = [IO.File]::ReadAllText((Join-Path $Root 'installer-job.txt')).Trim()
    if ($savedJob -notmatch '^[a-f0-9]{32}$') { return $false }
    $config = [IO.File]::ReadAllText((Join-Path $Root 'Codex\config.toml'))
    if ($config -notmatch 'base_url = "https://codex\.anhlaptrinh\.vn/v1"' -or
        $config -notmatch 'requires_openai_auth = true') { return $false }
    $auth = [IO.File]::ReadAllText((Join-Path $Root 'Codex\auth.json')) | ConvertFrom-Json
    if ([string]::IsNullOrWhiteSpace([string]$auth.OPENAI_API_KEY)) { return $false }
    [void]([IO.File]::ReadAllText((Join-Path $Root 'Antigravity\UserData\User\settings.json')) | ConvertFrom-Json)
  } catch {
    return $false
  }
  $extensionsRoot = Join-Path $Root 'Antigravity\Extensions'
  $installed = @(Get-ChildItem -LiteralPath $extensionsRoot -Directory -Filter 'openai.chatgpt-*' -ErrorAction SilentlyContinue | Where-Object {
    $manifest = Join-Path $_.FullName 'package.json'
    if (-not (Test-Path -LiteralPath $manifest -PathType Leaf)) { return $false }
    try {
      $package = Get-Content -LiteralPath $manifest -Raw | ConvertFrom-Json
      return $package.publisher -eq 'openai' -and $package.name -eq 'chatgpt' -and
        (Compare-EmTroLyVersion -Current ([string]$package.version) -Target $extensionVersion) -ge 0 -and
        (Test-Path -LiteralPath (Join-Path $_.FullName 'bin\windows-x86_64\codex.exe') -PathType Leaf)
    } catch {
      return $false
    }
  })
  if ($installed.Count -lt 1) { return $false }
  $recordedAppFile = Join-Path $Root 'editor-app-path.txt'
  if (Test-Path -LiteralPath $recordedAppFile -PathType Leaf) {
    $recordedApp = ([IO.File]::ReadAllText($recordedAppFile)).Trim()
    if ($recordedApp -and ($null -ne (Resolve-EditorBundle -Root $recordedApp)) -and (Test-EditorShortcutComplete $Root $recordedApp)) {
      return $true
    }
  }
  foreach ($app in @(Get-PrivateEditorAppDirectories)) {
    if (Test-EditorApplicationComplete $app.FullName -and Test-EditorShortcutComplete $Root $app.FullName) { return $true }
  }
  return $false
}

function Test-GoogleAuthenticodeSignature([string]$Path, [string]$ExpectedHash, [switch]$AllowUnknownWithGoogleSigner) {
  $signature = Get-AuthenticodeSignature -LiteralPath $Path
  $subject = [string]$signature.SignerCertificate.Subject
  if ([string]::IsNullOrWhiteSpace($subject) -or $subject -notmatch '(?i)Google LLC') { return $false }
  if ($signature.Status -eq 'Valid') { return $true }
  # Some Windows installations cannot build Google's certificate chain offline.
  # The pinned hash limits this fallback to the exact official binary.
  if ($signature.Status -eq 'Unknown') {
    if ($ExpectedHash) {
      return (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash -ieq $ExpectedHash
    }
    return [bool]$AllowUnknownWithGoogleSigner
  }
  return $false
}

function Get-EditorRecoveryBackupPath {
  if ($script:recoveryBackup) { return $script:recoveryBackup }
  do {
    $candidate = Join-Path (Split-Path -Parent $base) ('EmTroLy.failed-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '-' + [guid]::NewGuid().ToString('N').Substring(0, 8))
  } while (Test-Path -LiteralPath $candidate)
  $script:recoveryBackup = $candidate
  return $candidate
}

function Move-EditorRecoveryItem([string]$Path, [string]$RelativePath) {
  if (-not (Test-Path -LiteralPath $Path)) { return }
  if ($CheckOnly) { return }
  $backup = Get-EditorRecoveryBackupPath
  $destination = Join-Path $backup $RelativePath
  try {
    [void][IO.Directory]::CreateDirectory((Split-Path -Parent $destination))
    Move-Item -LiteralPath $Path -Destination $destination -ErrorAction Stop
  } catch {
    throw 'editor-data-recovery-failed'
  }
}

$isModularUpdate = ([bool]$AllowUpdateExisting -or $ComponentMode -ne 'all')
if ($ComponentMode -eq 'cli-runtime-only') {
  if ($env:OS -ne 'Windows_NT') { throw 'editor-windows-required' }
  if ($CheckOnly) { return }
  [void][IO.Directory]::CreateDirectory($downloadDir)
  try {
    Install-AntigravityCliRuntime -StagingDir $downloadDir
  } finally {
    if (Test-Path -LiteralPath $downloadDir) { Remove-Item -LiteralPath $downloadDir -Recurse -Force -ErrorAction SilentlyContinue }
  }
  return
}
if (Test-Path -LiteralPath $base -PathType Leaf) { throw 'editor-data-exists' }
if (Test-Path -LiteralPath $base -PathType Container) {
  $savedJob = if (Test-Path -LiteralPath $receipt -PathType Leaf) { [IO.File]::ReadAllText($receipt) } else { '' }
  if ($isModularUpdate) {
    $resuming = $true
  } elseif ($savedJob -ceq $jobId) {
    $resuming = $true
  } elseif (Test-EditorDataComplete -Root $base) {
    throw 'editor-data-exists'
  } elseif ($CheckOnly) {
    return
  } else {
    $recoveryBackup = Get-EditorRecoveryBackupPath
    try {
      Move-Item -LiteralPath $base -Destination $recoveryBackup -ErrorAction Stop
    } catch {
      # Legacy EmTroLy\UI may be locked if launched from an older Desktop shortcut; move all editor items safely
      $children = @(Get-ChildItem -LiteralPath $base -Force -ErrorAction SilentlyContinue)
      $nonUi = @($children | Where-Object { $_.Name -ine 'UI' })
      if ($children.Count -gt 0 -and ($children.Count -gt $nonUi.Count)) {
        try {
          [void][IO.Directory]::CreateDirectory($recoveryBackup)
          foreach ($ch in $nonUi) {
            Move-Item -LiteralPath $ch.FullName -Destination (Join-Path $recoveryBackup $ch.Name) -ErrorAction Stop
          }
        } catch {
          throw 'editor-data-recovery-failed'
        }
      } else {
        throw 'editor-data-recovery-failed'
      }
    }
  }
}

$existingPrivateValidApp = $null
foreach ($privateApp in @(Get-PrivateEditorAppDirectories)) {
  $isCurrentApp = $privateApp.FullName.TrimEnd('\') -ieq $appDir.TrimEnd('\')
  if ($isModularUpdate -and (Test-EditorApplicationComplete $privateApp.FullName)) {
    if (-not $existingPrivateValidApp) { $existingPrivateValidApp = $privateApp.FullName }
    continue
  }
  if ($resuming -and $isCurrentApp -and (Test-EditorApplicationComplete $privateApp.FullName)) { continue }
  Move-EditorRecoveryItem -Path $privateApp.FullName -RelativePath ('Programs\' + $privateApp.Name)
}

function Test-EditorInstallation([string]$Editor) {
  $appDir = Split-Path -Parent $Editor
  $editorCli = Join-Path $appDir 'bin\antigravity-ide.cmd'
  if (-not (Test-Path -LiteralPath $editor -PathType Leaf) -or -not (Test-Path -LiteralPath $editorCli -PathType Leaf)) { throw 'editor-cli-missing' }
  $productPath = Join-Path $appDir 'resources\app\product.json'
  if (-not (Test-Path -LiteralPath $productPath -PathType Leaf)) { throw 'editor-version-unsupported' }
  $product = Get-Content -LiteralPath $productPath -Raw | ConvertFrom-Json
  if ($product.applicationName -ne 'antigravity-ide') { throw 'editor-version-unsupported' }
  $ideVer = if ($product.PSObject.Properties['ideVersion']) { ([string]$product.ideVersion).Trim() } else { '' }
  $prodOk = (Compare-EmTroLyVersion -Current ([string]$product.version) -Target $minIdeProductVersion) -ge 0
  $ideOk = (-not [string]::IsNullOrWhiteSpace($ideVer)) -and ((Compare-EmTroLyVersion -Current $ideVer -Target $ideVersion) -ge 0)
  if (-not $prodOk -and -not $ideOk) { throw 'editor-version-unsupported' }
}

function Get-EditorRegistryEntries {
  $uninstallKeys = @('HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*', 'HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*', 'HKLM:\Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*')
  $appId = '{AA73B3E3-C6C8-45C8-B1DC-4AE56C751432}_is1'
  Get-ItemProperty $uninstallKeys -ErrorAction SilentlyContinue | Where-Object { $_.DisplayName -match '^Antigravity IDE' -or $_.PSChildName -eq $appId }
}

if ($env:OS -ne 'Windows_NT') { throw 'editor-windows-required' }
if (([string]$Settings.base_url).TrimEnd('/') -cne 'https://codex.anhlaptrinh.vn/v1') { throw 'editor-provider-unsupported' }
if ([string]::IsNullOrWhiteSpace([string]$Settings.ai_api_key)) { throw 'editor-api-key-missing' }
if (-not (Test-Path -LiteralPath (Join-Path $env:SystemRoot 'System32\wscript.exe') -PathType Leaf)) { throw 'editor-desktop-missing' }
if (-not (Test-Path -LiteralPath (Split-Path -Parent $shortcutPath) -PathType Container)) {
  if ($startMenuShortcutPath -and $env:EMTROLY_DISABLE_STARTMENU_FALLBACK -ne '1' -and (Test-Path -LiteralPath (Split-Path -Parent $startMenuShortcutPath) -PathType Container)) {
    $shortcutPath = $startMenuShortcutPath
  } else {
    throw 'editor-desktop-missing'
  }
}
foreach ($path in @($editor, $editorCli, $userData, $extensions, $codexHome, $downloadDir, $base, $activationProbe, $activationTest)) { [void](Quote-Cmd $path) }
foreach ($file in @('test.js', 'extension.js', 'package.json')) {
  if (-not (Test-Path -LiteralPath (Join-Path $activationProbe $file) -PathType Leaf)) { throw 'editor-activation-missing' }
}
$reusedBundle = $null
if ($isModularUpdate) {
  $recordedAppFileExisting = Join-Path $base 'editor-app-path.txt'
  if (Test-Path -LiteralPath $recordedAppFileExisting -PathType Leaf) {
    $recAppDir = ([IO.File]::ReadAllText($recordedAppFileExisting)).Trim()
    if ($recAppDir) { $reusedBundle = Resolve-EditorBundle -Root $recAppDir }
  }
  if (-not $reusedBundle -and $existingPrivateValidApp) {
    $reusedBundle = Resolve-EditorBundle -Root $existingPrivateValidApp
  }
}
foreach ($programDirectory in @((Join-Path $env:LOCALAPPDATA 'Programs'), $env:ProgramFiles, ${env:ProgramFiles(x86)})) {
  if ($reusedBundle) { break }
  if (-not $programDirectory) { continue }
  foreach ($folderName in @('Antigravity IDE', 'Antigravity')) {
    $candidateDir = Join-Path $programDirectory $folderName
    foreach ($exeName in @('Antigravity IDE.exe', 'Antigravity.exe')) {
      if (Test-Path -LiteralPath (Join-Path $candidateDir $exeName) -PathType Leaf) {
        $bundle = Resolve-EditorBundle -Root $candidateDir
        if (-not $bundle) { throw 'editor-version-unsupported' }
        $reusedBundle = $bundle
        break
      }
    }
    if ($reusedBundle) { break }
  }
  if ($reusedBundle) { break }
}
$existing = @(Get-EditorRegistryEntries)
foreach ($entry in $existing) {
  $directories = @(Get-EditorRegistryDirectories $entry)
  if ($directories.Count -eq 0 -and -not $reusedBundle) { throw 'editor-registry-ambiguous' }
  foreach ($directory in $directories) {
    $privatePrefix = (Join-Path $env:LOCALAPPDATA 'Programs\EmTroLy-Antigravity-IDE-').TrimEnd('\')
    if ($directory.TrimEnd('\') -ieq $appDir.TrimEnd('\') -or
        $directory.TrimEnd('\') -like ($privatePrefix + '*')) { continue }
    foreach ($name in @('Antigravity IDE.exe', 'Antigravity.exe')) {
      if (Test-Path -LiteralPath (Join-Path $directory $name) -PathType Leaf) {
        if (-not $reusedBundle) {
          $bundle = Resolve-EditorBundle -Root $directory
          if (-not $bundle) { throw 'editor-version-unsupported' }
          $reusedBundle = $bundle
        }
        break
      }
    }
  }
}
$reusingExistingEditor = ($null -ne $reusedBundle)
if ($reusingExistingEditor) {
  $appDir = $reusedBundle.AppDir
  $editor = $reusedBundle.Editor
  $editorCli = $reusedBundle.EditorCli
  foreach ($reusedPath in @($appDir, $editor, $editorCli)) { [void](Quote-Cmd $reusedPath) }
} elseif ($ComponentMode -eq 'extension-only') {
  throw 'editor-ide-missing'
}
if ($CheckOnly) { return }

$oldCodexHome = $env:CODEX_HOME
$oldApiKey = $env:OPENAI_API_KEY
$oldIpcHook = $env:VSCODE_IPC_HOOK_CLI
$oldElectronNode = $env:ELECTRON_RUN_AS_NODE
$oldNodeOptions = $env:NODE_OPTIONS
$oldActivationMarker = $env:EMTROLY_CODEX_ACTIVATION_MARKER
try {
  if ($recoveryBackup) { Write-EditorStatus 'Đã lưu thư mục Em Trợ Lý cài dở; tiếp tục cài Codex trên dữ liệu mới...' }
  if (-not $resuming) {
    if (Test-Path -LiteralPath $base -PathType Container) {
      Set-PrivateDirectoryAcl $base
    } else {
      New-PrivateDirectory $base
    }
    [IO.File]::WriteAllText($receipt, $jobId)
  } else {
    if (-not (Test-Path -LiteralPath $base -PathType Container)) {
      New-PrivateDirectory $base
    } else {
      Set-PrivateDirectoryAcl $base
    }
    if (-not (Test-Path -LiteralPath $receipt -PathType Leaf)) {
      [IO.File]::WriteAllText($receipt, $jobId)
    }
  }
  New-PrivateDirectory $downloadDir
  if ($reusingExistingEditor) {
    $dispIde = if ($reusedBundle.PSObject.Properties['IdeVersion'] -and $reusedBundle.IdeVersion) {
      "v$($reusedBundle.IdeVersion) ($($reusedBundle.Version))"
    } elseif ($reusedBundle.PSObject.Properties['Version'] -and $reusedBundle.Version) {
      "v$($reusedBundle.Version)"
    } else {
      $ideVersion
    }
    Write-EditorStatus "✓ Antigravity IDE đã có phiên bản $dispIde — không cần tải lại bộ cài; đang đồng bộ cấu hình..."
  } else {
    if (-not (Test-Path -LiteralPath $editor -PathType Leaf)) {
      Write-EditorStatus 'Đang tải Antigravity IDE chính thức (khoảng 190 MB)...'
      $setup = Join-Path $downloadDir 'antigravity-ide-setup.exe'
      Get-VerifiedDownload -Url $ideUrl -Path $setup -Hash $ideHash
      if (-not (Test-GoogleAuthenticodeSignature -Path $setup -ExpectedHash $ideHash)) { throw 'editor-installer-signature-invalid' }
      Write-EditorStatus 'Đang cài Antigravity IDE...'
      $setupArgs = '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /NOCLOSEAPPLICATIONS /NORESTARTAPPLICATIONS /SP- /MERGETASKS="!runcode" /DIR=' + (Quote-Cmd $appDir)
      if ((Invoke-HiddenProcess $setup $setupArgs 1200) -ne 0) { throw 'editor-install-failed' }
    }
    Test-EditorInstallation $editor
  }
  [IO.File]::WriteAllText((Join-Path $base 'editor-app-path.txt'), $appDir, (New-Object Text.UTF8Encoding($false)))

  # Pre-stage Antigravity runtime CLI (~/.gemini/bin/agy.exe) so opening Antigravity never stalls for 30s on storage.googleapis.com
  $spTestCmd = Get-Command Start-Process -ErrorAction SilentlyContinue
  $iwrTestCmd = Get-Command Invoke-WebRequest -ErrorAction SilentlyContinue
  $isMockedFixtureRun = ($spTestCmd -and $spTestCmd.CommandType -eq 'Function') -or ($iwrTestCmd -and $iwrTestCmd.CommandType -eq 'Function')
  $agyExeCheck = if ($env:USERPROFILE) { Join-Path $env:USERPROFILE '.gemini\bin\agy.exe' } else { '' }
  $skipAgyForExtOnly = ($ComponentMode -eq 'extension-only' -and $agyExeCheck -and (Test-Path -LiteralPath $agyExeCheck -PathType Leaf))
  $ideNeedsRuntimeCli = ($ComponentMode -eq 'all' -or $ComponentMode -eq 'ide-only')
  if (($ideNeedsRuntimeCli -or $env:EMTROLY_SKIP_AGY_CLI_PREFETCH -ne '1') -and -not $isMockedFixtureRun -and -not $skipAgyForExtOnly) {
    Install-AntigravityCliRuntime -StagingDir $downloadDir
  }

  Write-EditorStatus 'Đang cấu hình khóa API cho Codex trong thư mục riêng của Em Trợ Lý…'
  foreach ($folder in @($userData, $extensions, $codexHome)) { [void][IO.Directory]::CreateDirectory($folder) }
  $model = [string]$Settings.model
  if ($model -notmatch '^[A-Za-z0-9._-]+$') { throw 'editor-invalid-model' }
  $config = @"
model_provider = "router"
model = "$model"
model_context_window = 272000
model_auto_compact_token_limit = 200000
cli_auth_credentials_store = "file"

[model_providers.router]
name = "router"
base_url = "https://codex.anhlaptrinh.vn/v1"
wire_api = "responses"
requires_openai_auth = true
"@
  [IO.File]::WriteAllText((Join-Path $codexHome 'config.toml'), $config, (New-Object Text.UTF8Encoding($false)))
  $auth = @{ OPENAI_API_KEY = [string]$Settings.ai_api_key } | ConvertTo-Json -Compress
  [IO.File]::WriteAllText((Join-Path $codexHome 'auth.json'), $auth, (New-Object Text.UTF8Encoding($false)))
  $editorSettingsDir = Join-Path $userData 'User'
  [void][IO.Directory]::CreateDirectory($editorSettingsDir)
  $editorSettings = @{
    'extensions.autoUpdate' = $false
    'extensions.autoCheckUpdates' = $false
    'extensions.ignoreRecommendations' = $true
    'update.mode' = 'none'
    'chatgpt.runCodexInWindowsSubsystemForLinux' = $false
  } | ConvertTo-Json
  [IO.File]::WriteAllText((Join-Path $editorSettingsDir 'settings.json'), $editorSettings, (New-Object Text.UTF8Encoding($false)))

  $vsix = ''
  if ($ComponentMode -ne 'ide-only') {
    Write-EditorStatus 'Đang kiểm tra phiên bản mới nhất của Codex Extension...'
    $extTarget = Resolve-LatestCodexExtensionTarget -AllowRemote:(-not $isMockedFixtureRun)
    $targetExtVer = $extTarget.Version
    $targetExtUrl = $extTarget.Url
    $targetExtHash = $extTarget.Hash

    $existingExtMatches = @(Get-ChildItem -LiteralPath $extensions -Directory -Filter 'openai.chatgpt-*' -ErrorAction SilentlyContinue | ForEach-Object {
      $mf = Join-Path $_.FullName 'package.json'
      $bx = Join-Path $_.FullName 'bin\windows-x86_64\codex.exe'
      if ((Test-Path -LiteralPath $mf -PathType Leaf) -and (Test-Path -LiteralPath $bx -PathType Leaf)) {
        try {
          $pk = Get-Content -LiteralPath $mf -Raw | ConvertFrom-Json
          if ($pk.publisher -eq 'openai' -and $pk.name -eq 'chatgpt' -and -not [string]::IsNullOrWhiteSpace([string]$pk.version)) {
            [pscustomobject]@{
              Dir     = $_.FullName
              Version = ([string]$pk.version).Trim()
              Codex   = $bx
            }
          }
        } catch { }
      }
    } | Where-Object { $null -ne $_ -and (Compare-EmTroLyVersion -Current $_.Version -Target $targetExtVer) -ge 0 })

    if ($existingExtMatches.Count -gt 0) {
      $newestMatch = $existingExtMatches[0]
      foreach ($mItem in $existingExtMatches) {
        if ((Compare-EmTroLyVersion -Current $mItem.Version -Target $newestMatch.Version) -gt 0) {
          $newestMatch = $mItem
        }
      }
      foreach ($otherExt in @(Get-ChildItem -LiteralPath $extensions -Directory -Filter 'openai.chatgpt-*' -ErrorAction SilentlyContinue)) {
        if ($otherExt.FullName -cne $newestMatch.Dir) {
          Remove-Item -LiteralPath $otherExt.FullName -Recurse -Force -ErrorAction SilentlyContinue
        }
      }
      Write-EditorStatus "✓ Codex Extension đã ở phiên bản mới nhất (v$($newestMatch.Version)) — không cần tải lại."
    } else {
      $vsix = Join-Path $base ('codex-' + $targetExtVer + '.vsix')
      if (-not (Test-Path -LiteralPath $vsix -PathType Leaf) -or (Get-FileHash -LiteralPath $vsix -Algorithm SHA256).Hash -ine $targetExtHash) {
        Write-EditorStatus "Đang tải Codex Extension v$targetExtVer (khoảng 370 MB)..."
        $part = Join-Path $downloadDir 'codex.vsix'
        Get-VerifiedDownload -Url $targetExtUrl -Path $part -Hash $targetExtHash
        Move-Item -LiteralPath $part -Destination $vsix -Force
      }
      $env:CODEX_HOME = $codexHome
      $env:OPENAI_API_KEY = $null
      $env:VSCODE_IPC_HOOK_CLI = $null
      $env:ELECTRON_RUN_AS_NODE = $null
      $env:NODE_OPTIONS = $null
      Write-EditorStatus "Đang cài Codex Extension v$targetExtVer vào thư mục riêng..."
      $cmd = Join-Path $env:SystemRoot 'System32\cmd.exe'
      $extLog = Join-Path $downloadDir 'ext-install.log'
      $cliArgs = '/d /v:off /s /c "chcp 65001 >nul && ' + (Quote-Cmd $editorCli) + ' --user-data-dir ' + (Quote-Cmd $userData) + ' --extensions-dir ' + (Quote-Cmd $extensions) + ' --install-extension ' + (Quote-Cmd $vsix) + ' --force --do-not-include-pack-dependencies > ' + (Quote-Cmd $extLog) + ' 2>&1"'
      $extInstalledOk = $false
      for ($extAttempt = 1; $extAttempt -le 3; $extAttempt++) {
        if ((Invoke-HiddenProcess $cmd $cliArgs 900) -eq 0) {
          $extInstalledOk = $true
          break
        }
        if ($extAttempt -lt 3) {
          Start-Sleep -Seconds 3
        }
      }
      if (-not $extInstalledOk) { throw 'editor-extension-install-failed' }
      $installed = @(Get-ChildItem -LiteralPath $extensions -Directory -Filter 'openai.chatgpt-*' | Where-Object {
        $manifest = Join-Path $_.FullName 'package.json'
        if (-not (Test-Path -LiteralPath $manifest)) { return $false }
        try {
          $package = Get-Content -LiteralPath $manifest -Raw | ConvertFrom-Json
          return $package.publisher -eq 'openai' -and $package.name -eq 'chatgpt' -and
            (Compare-EmTroLyVersion -Current ([string]$package.version) -Target $targetExtVer) -ge 0
        } catch { return $false }
      })
      if ($installed.Count -lt 1) { throw 'editor-extension-verification-failed' }
      $keepExt = $installed | Sort-Object LastWriteTimeUtc -Descending | Select-Object -First 1
      foreach ($allExtDir in @(Get-ChildItem -LiteralPath $extensions -Directory -Filter 'openai.chatgpt-*' -ErrorAction SilentlyContinue)) {
        if ($allExtDir.FullName -cne $keepExt.FullName) {
          Remove-Item -LiteralPath $allExtDir.FullName -Recurse -Force -ErrorAction SilentlyContinue
        }
      }
      $codex = Join-Path $keepExt.FullName 'bin\windows-x86_64\codex.exe'
      if (-not (Test-Path -LiteralPath $codex -PathType Leaf)) { throw 'editor-codex-missing' }

      Write-EditorStatus 'Đang kiểm tra Codex và API bằng một yêu cầu thử...'
      $probeArgs = 'exec --skip-git-repo-check --sandbox read-only ' + (Quote-Cmd 'Reply with OK only.')
      $codexProbeOk = $false
      $codexProbeDelayMs = if ($env:TEST_FAIL_CODEX) { 100 } else { 2000 }
      for ($probeAttempt = 1; $probeAttempt -le 3; $probeAttempt++) {
        if ((Invoke-HiddenProcess $codex $probeArgs 180) -eq 0) {
          $codexProbeOk = $true
          break
        }
        if ($probeAttempt -lt 3) { Start-Sleep -Milliseconds ($codexProbeDelayMs * $probeAttempt) }
      }
      if (-not $codexProbeOk) { throw 'editor-codex-probe-failed' }

      Write-EditorStatus 'Đang kiểm tra Codex Extension trong Antigravity IDE...'
      $activationMarker = Join-Path $downloadDir 'activation.ok'
      $env:EMTROLY_CODEX_ACTIVATION_MARKER = $activationMarker
      $activationOk = $false
      $gpuFlagsList = @('--disable-gpu', '--disable-gpu --disable-software-rasterizer')
      for ($actAttempt = 0; $actAttempt -lt $gpuFlagsList.Count; $actAttempt++) {
        if (Test-Path -LiteralPath $activationMarker -PathType Leaf) {
          Remove-Item -LiteralPath $activationMarker -Force -ErrorAction SilentlyContinue
        }
        $activationArgs = $gpuFlagsList[$actAttempt] + ' --skip-welcome --disable-workspace-trust --user-data-dir ' + (Quote-Cmd $userData) +
          ' --extensions-dir ' + (Quote-Cmd $extensions) + ' --extensionDevelopmentPath ' + (Quote-Cmd $activationProbe) +
          ' --extensionTestsPath ' + (Quote-Cmd $activationTest) + ' ' + (Quote-Cmd $downloadDir)
        if ((Invoke-HiddenProcess $editor $activationArgs 180) -eq 0 -and
            (Test-Path -LiteralPath $activationMarker -PathType Leaf) -and
            ([IO.File]::ReadAllText($activationMarker) -ceq 'ok')) {
          $activationOk = $true
          break
        }
        if ($actAttempt -lt ($gpuFlagsList.Count - 1)) { Start-Sleep -Seconds 2 }
      }
      if (-not $activationOk) { throw 'editor-activation-failed' }
    }
  }

  $hasInstalledCodexExt = @(Get-ChildItem -LiteralPath $extensions -Directory -Filter 'openai.chatgpt-*' -ErrorAction SilentlyContinue).Count -gt 0
  if ($ComponentMode -ne 'ide-only' -or $hasInstalledCodexExt) {
    $launchPath = Join-Path $base 'launch-antigravity.vbs'
    $script = @"
Option Explicit
Dim shell, procEnv, name, command
Set shell = CreateObject("WScript.Shell")
Set procEnv = shell.Environment("PROCESS")
procEnv("CODEX_HOME") = "$($codexHome.Replace('"','""'))"
On Error Resume Next
For Each name In Array("OPENAI_API_KEY", "VSCODE_IPC_HOOK_CLI", "ELECTRON_RUN_AS_NODE", "NODE_OPTIONS", "VSCODE_DEV")
  procEnv.Remove name
Next
On Error GoTo 0
shell.CurrentDirectory = "$($appDir.Replace('"','""'))"
command = Chr(34) & "$($editor.Replace('"','""'))" & Chr(34) & _
  " --user-data-dir " & Chr(34) & "$($userData.Replace('"','""'))" & Chr(34) & _
  " --extensions-dir " & Chr(34) & "$($extensions.Replace('"','""'))" & Chr(34) & _
  " --new-window"
shell.Run command, 1, False
Set procEnv = Nothing
Set shell = Nothing
"@
    [IO.File]::WriteAllText($launchPath, $script, [Text.Encoding]::Unicode)
    $shell = New-Object -ComObject WScript.Shell
    $temporaryShortcut = Join-Path $downloadDir 'antigravity.lnk'
    $shortcut = $shell.CreateShortcut($temporaryShortcut)
    $shortcut.TargetPath = Join-Path $env:SystemRoot 'System32\wscript.exe'
    $shortcut.Arguments = '//B //Nologo ' + (Quote-Cmd $launchPath)
    $shortcut.WorkingDirectory = $base
    $shortcut.IconLocation = $editor + ',0'
    $shortcut.Description = 'Em Trợ Lý - Antigravity IDE và Codex riêng'
    $shortcut.Save()
    $shortcutMoved = $false
    for ($scTry = 1; $scTry -le 3; $scTry++) {
      try {
        if (Test-Path -LiteralPath $shortcutPath) { Remove-Item -LiteralPath $shortcutPath -Force }
        [IO.File]::Move($temporaryShortcut, $shortcutPath)
        $shortcutMoved = $true
        break
      } catch {
        if ($scTry -lt 3) { Start-Sleep -Milliseconds (400 * $scTry) }
      }
    }
    if (-not $shortcutMoved -and $startMenuShortcutPath -and ($shortcutPath -ine $startMenuShortcutPath) -and $env:EMTROLY_DISABLE_STARTMENU_FALLBACK -ne '1' -and (Test-Path -LiteralPath (Split-Path -Parent $startMenuShortcutPath) -PathType Container)) {
      try {
        if (Test-Path -LiteralPath $startMenuShortcutPath) { Remove-Item -LiteralPath $startMenuShortcutPath -Force }
        [IO.File]::Move($temporaryShortcut, $startMenuShortcutPath)
        $shortcutPath = $startMenuShortcutPath
        $shortcutMoved = $true
      } catch { }
    }
    if (-not $shortcutMoved) { throw 'editor-shortcut-failed' }
    $saved = $shell.CreateShortcut($shortcutPath)
    if ($saved.TargetPath -ine (Join-Path $env:SystemRoot 'System32\wscript.exe') -or
        $saved.Arguments -cne ('//B //Nologo ' + (Quote-Cmd $launchPath)) -or
        $saved.WorkingDirectory -ine $base) { throw 'editor-shortcut-failed' }
  }
  if ($ComponentMode -ne 'ide-only' -and $vsix -and (Test-Path -LiteralPath $vsix -PathType Leaf)) {
    Remove-Item -LiteralPath $vsix -Force -ErrorAction SilentlyContinue
  }
} finally {
  $env:CODEX_HOME = $oldCodexHome
  $env:OPENAI_API_KEY = $oldApiKey
  $env:VSCODE_IPC_HOOK_CLI = $oldIpcHook
  $env:ELECTRON_RUN_AS_NODE = $oldElectronNode
  $env:NODE_OPTIONS = $oldNodeOptions
  $env:EMTROLY_CODEX_ACTIVATION_MARKER = $oldActivationMarker
  if (Test-Path -LiteralPath $downloadDir) { Remove-Item -LiteralPath $downloadDir -Recurse -Force -ErrorAction SilentlyContinue }
}
