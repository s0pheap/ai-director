# Prepares the app folder the Setup carries, so installing needs no internet and no terminal:
#
#   powershell -ExecutionPolicy Bypass -File installer\prepare-app.ps1 [-Branch main] [-Refresh]
#
# installer\app (gitignored) gets
#   - the code, cloned from GitHub with its history (the in-app Update pulls from there)
#   - the app page, already built (desktop\ui\dist); the page's build tools are removed again
#   - the Remotion packages (npm ci) and the browser Remotion renders with
# using the programs in installer\runtime (run fetch-runtime.ps1 first; build.ps1 does both).
# Not inside: .venv (it records its own path, so the Setup creates it on the PC in a few seconds)
# and Lemo-Opuscar (the app installs it in the background on first start).
param(
  [string]$Repo = "https://github.com/s0pheap/ai-director.git",
  [string]$Branch = "main",
  [switch]$Refresh
)
$ErrorActionPreference = "Stop"
$here = $PSScriptRoot
$out = Join-Path $here "app"
$runtime = Join-Path $here "runtime"

foreach ($part in "node", "git\cmd", "python") {
  if (-not (Test-Path (Join-Path $runtime $part))) { throw "installer\runtime\$part is missing: run installer\fetch-runtime.ps1 first." }
}
# the bundled programs first, as on a teammate's PC
$env:PATH = ((@("python", "python\Scripts", "node", "ffmpeg\bin", "git\cmd", "git\bin") |
  ForEach-Object { Join-Path $runtime $_ }) -join ";") + ";" + $env:PATH

function Invoke-Checked([string]$what, [scriptblock]$run) {
  Write-Host "== $what" -ForegroundColor Cyan
  & $run
  if ($LASTEXITCODE -ne 0) { throw "$what failed (exit $LASTEXITCODE)" }
}

if ($Refresh -and (Test-Path $out)) { Remove-Item $out -Recurse -Force }
if (Test-Path (Join-Path $out ".git")) {
  Push-Location $out
  try {
    Invoke-Checked "Code: fetch $Branch" { git fetch --quiet origin $Branch }
    Invoke-Checked "Code: reset to origin/$Branch" { git checkout --quiet -B $Branch "origin/$Branch" }
    Invoke-Checked "Code: clean" { git reset --quiet --hard "origin/$Branch" }
    git branch --quiet --set-upstream-to "origin/$Branch" | Out-Null
  } finally { Pop-Location }
} else {
  Invoke-Checked "Code: clone $Repo ($Branch)" { git clone --quiet --branch $Branch $Repo $out }
}
$commit = (git -C $out log -1 --format="%h %s" | Out-String).Trim()
Write-Host "   $commit"

Push-Location (Join-Path $out "desktop\web")
try {
  Invoke-Checked "App page: packages" { npm ci --no-audit --no-fund --loglevel=error }
  Invoke-Checked "App page: build" { npm run build }
} finally { Pop-Location }
if (-not (Test-Path (Join-Path $out "desktop\ui\dist\index.html"))) { throw "The app page did not build (desktop\ui\dist\index.html missing)." }
# the page's build tools are only needed to build it again: an update that changes the page runs npm ci
Remove-Item (Join-Path $out "desktop\web\node_modules") -Recurse -Force

Push-Location (Join-Path $out "remotion-composer")
try {
  Invoke-Checked "Remotion: packages" { npm ci --no-audit --no-fund --loglevel=error }
  Invoke-Checked "Remotion: browser" { npx remotion browser ensure }
} finally { Pop-Location }

# npm may touch the lock files: leave the copy exactly at the commit, so the in-app Update sees no changes
git -C $out checkout --quiet -- remotion-composer/package-lock.json desktop/web/package-lock.json
$dirty = (git -C $out status --porcelain --untracked-files=no | Out-String).Trim()
if ($dirty) { throw "The prepared code has changes git can see; the in-app Update would refuse:`n$dirty" }

# git clone marks .git Hidden, and Inno Setup leaves hidden files out of the Setup: without .git the
# installed app could not update itself. Nothing here needs to be hidden.
Get-ChildItem $out -Recurse -Force -Attributes Hidden | ForEach-Object { $_.Attributes = $_.Attributes -band -bnot [IO.FileAttributes]::Hidden }
$hidden = @(Get-ChildItem $out -Recurse -Force -Attributes Hidden).Count
if ($hidden) { throw "$hidden files in $out are still hidden and would be left out of the Setup." }

$mb = [math]::Round(((Get-ChildItem $out -Recurse -File -Force | Measure-Object Length -Sum).Sum / 1MB))
Write-Host "`nApp folder ready: $out ($mb MB, $commit)" -ForegroundColor Green
