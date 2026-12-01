# Builds installer\Output\AI Director Setup.exe with Inno Setup 6.
#
#   powershell -ExecutionPolicy Bypass -File installer\build.ps1                 # code from main
#   powershell -ExecutionPolicy Bypass -File installer\build.ps1 -NoApp          # programs only: the code downloads on install
#   powershell -ExecutionPolicy Bypass -File installer\build.ps1 -NoRuntime      # small Setup, nothing inside
#
# By default the Setup carries Python (with the app's packages), Node.js, ffmpeg and Git
# (installer\fetch-runtime.ps1 -> installer\runtime) and the app ready to run: code, built page and
# Remotion packages (installer\prepare-app.ps1 -> installer\app). Installing then needs no internet
# and opens no window. -NoRuntime implies -NoApp (the app is prepared with the bundled programs).
#
# The team voice clip (3-15 s of clean speech, .wav) goes into the Setup when it is at
# installer\voice\reference.wav (kept out of git: the repo is public) or given with -VoiceClip <path>.
# Teammates' Lab voice narration then clones that voice.
#
# Needs Inno Setup 6 (free): winget install --id JRSoftware.InnoSetup -e --scope user
param([string]$Branch = "main", [string]$VoiceClip = "", [switch]$NoRuntime, [switch]$RefreshRuntime, [switch]$NoApp)
$ErrorActionPreference = "Stop"

$iscc = @("$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe", "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
          "$env:ProgramFiles\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { throw "Inno Setup 6 is not installed: winget install --id JRSoftware.InnoSetup -e --scope user" }

if (-not $VoiceClip) { $VoiceClip = Join-Path $PSScriptRoot "voice\reference.wav" }
$defines = @("/DBranch=$Branch")
if (Test-Path $VoiceClip) {
  $defines += "/DVoiceClip=$((Resolve-Path $VoiceClip).Path)"
  Write-Host "Team voice clip: $VoiceClip"
} else {
  Write-Host "No team voice clip at ${VoiceClip}: the Setup won't include one." -ForegroundColor Yellow
}

if (-not $NoRuntime) {
  & (Join-Path $PSScriptRoot "fetch-runtime.ps1") -Refresh:$RefreshRuntime
  $defines += "/DRuntime=$(Join-Path $PSScriptRoot 'runtime')"
  if (-not $NoApp) {
    & (Join-Path $PSScriptRoot "prepare-app.ps1") -Branch $Branch
    $defines += "/DApp=$(Join-Path $PSScriptRoot 'app')"
  }
}

& $iscc @defines (Join-Path $PSScriptRoot "AIDirector.iss")
if ($LASTEXITCODE -ne 0) { throw "Inno Setup failed" }
Write-Host "`nBuilt: $(Join-Path $PSScriptRoot 'Output\AI Director Setup.exe')" -ForegroundColor Green
