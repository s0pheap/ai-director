# The programs that go inside AI Director Setup, so a teammate's PC needs nothing installed first:
#
#   installer\runtime\python   CPython 3.12 (python-build-standalone, relocatable) with the app's packages
#   installer\runtime\node     Node.js LTS (portable zip)
#   installer\runtime\ffmpeg   ffmpeg + ffprobe (gyan.dev release essentials, GPL; README/LICENSE kept)
#   installer\runtime\git      Git for Windows, portable (has sh.exe for Lemo-Opuscar's setup)
#
#   powershell -ExecutionPolicy Bypass -File installer\fetch-runtime.ps1            # keeps what is there
#   powershell -ExecutionPolicy Bypass -File installer\fetch-runtime.ps1 -Refresh   # downloads it all again
#
# build.ps1 runs this. The Setup copies the folder to <install folder>\runtime; install.ps1 and the app
# put it first on PATH. The code itself still comes from GitHub, so updates stay small.
param([string]$Out = (Join-Path $PSScriptRoot "runtime"), [switch]$Refresh)
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$repo = Split-Path $PSScriptRoot

$headers = @{ "User-Agent" = "ai-director-build" }
if ($env:GH_TOKEN) { $headers["Authorization"] = "Bearer $env:GH_TOKEN" }   # GitHub Actions: no rate limit
function Get-LatestAsset($ghRepo, $pattern) {
  $rel = Invoke-RestMethod "https://api.github.com/repos/$ghRepo/releases/latest" -Headers $headers -UseBasicParsing
  $asset = @($rel.assets) | Where-Object { $_.name -match $pattern } | Select-Object -First 1
  if (-not $asset) { throw "No release file matching $pattern in $ghRepo" }
  return $asset
}
$tmp = Join-Path $env:TEMP "aidirector-runtime"
New-Item -ItemType Directory -Force $tmp, $Out | Out-Null
function Get-File($url, $name) {
  $file = Join-Path $tmp $name
  Write-Host "  $url"
  Invoke-WebRequest $url -OutFile $file -UseBasicParsing -Headers @{ "User-Agent" = "ai-director-build" }
  return $file
}
function Expand-Into($zip, $dest) {   # the archive's single top folder becomes $dest
  $x = Join-Path $tmp ("x-" + [guid]::NewGuid())
  Expand-Archive $zip $x -Force
  $inner = @(Get-ChildItem $x)
  $src = if ($inner.Count -eq 1 -and $inner[0].PSIsContainer) { $inner[0].FullName } else { $x }
  Move-Item $src $dest
  Remove-Item $x -Recurse -Force -ErrorAction SilentlyContinue
}
function Need($name) {
  $dir = Join-Path $Out $name
  if ((Test-Path $dir) -and -not $Refresh) { Write-Host "$name : already there"; return $false }
  if (Test-Path $dir) { Remove-Item $dir -Recurse -Force }
  Write-Host "$name :" -ForegroundColor Cyan
  return $true
}

if (Need "python") {
  $a = Get-LatestAsset "astral-sh/python-build-standalone" '^cpython-3\.12\.\d+\+\d+-x86_64-pc-windows-msvc-install_only\.tar\.gz$'
  $file = Get-File $a.browser_download_url "python.tar.gz"
  tar -xzf $file -C $Out          # the archive holds python\
  if ($LASTEXITCODE -ne 0) { throw "unpacking Python failed" }
}
$py = Join-Path $Out "python\python.exe"
Write-Host "python packages :" -ForegroundColor Cyan
& $py -m pip install --upgrade pip --quiet --no-warn-script-location
& $py -m pip install -r (Join-Path $repo "requirements.txt") -r (Join-Path $repo "requirements-desktop.txt") --quiet --no-warn-script-location
if ($LASTEXITCODE -ne 0) { throw "installing the app's Python packages into the bundled Python failed" }

if (Need "node") {
  $lts = ((Invoke-RestMethod "https://nodejs.org/dist/index.json" -UseBasicParsing) | Where-Object { $_.lts } | Select-Object -First 1).version
  Expand-Into (Get-File "https://nodejs.org/dist/$lts/node-$lts-win-x64.zip" "node.zip") (Join-Path $Out "node")
}

if (Need "ffmpeg") {
  $dest = Join-Path $Out "ffmpeg"
  Expand-Into (Get-File "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip" "ffmpeg.zip") $dest
  Remove-Item (Join-Path $dest "bin\ffplay.exe"), (Join-Path $dest "doc"), (Join-Path $dest "presets") -Recurse -Force -ErrorAction SilentlyContinue
}

if (Need "git") {
  $a = Get-LatestAsset "git-for-windows/git" '^PortableGit-[\d.]+-64-bit\.7z\.exe$'
  $sfx = Get-File $a.browser_download_url "PortableGit.7z.exe"
  $p = Start-Process $sfx -ArgumentList "-y", "-o`"$(Join-Path $Out 'git')`"" -Wait -PassThru
  if ($p.ExitCode -ne 0) { throw "unpacking Git failed" }
}

foreach ($exe in "python\python.exe", "node\node.exe", "node\npm.cmd", "ffmpeg\bin\ffmpeg.exe", "git\cmd\git.exe", "git\bin\sh.exe") {
  if (-not (Test-Path (Join-Path $Out $exe))) { throw "runtime is incomplete: $exe is missing" }
}
$mb = [math]::Round(((Get-ChildItem $Out -Recurse -File | Measure-Object Length -Sum).Sum / 1MB))
Write-Host "`nRuntime ready in $Out ($mb MB before compression)" -ForegroundColor Green
