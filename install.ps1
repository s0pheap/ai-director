# AI Director (the OpenMontage desktop app): install or update on this PC (Windows).
#
#   From a copy of the repo:   powershell -ExecutionPolicy Bypass -File install.ps1
#   Fresh PC:                  powershell -ExecutionPolicy Bypass -File install.ps1 -Dir "$HOME\OpenMontage"
#
# It: gets (or updates) the code, creates .venv, installs the Python packages (plus the window and
# tray packages), installs the Remotion packages when Node.js is there, and puts an "AI Director"
# shortcut on the desktop. Claude Code, Node.js, ffmpeg and the provider keys are handled in the
# app's Setup and Settings pages. Run it again to update.
param(
  [string]$Repo = "https://github.com/s0pheap/OpenMontage.git",
  [string]$Branch = "",
  [string]$Dir = ""
)
$ErrorActionPreference = "Stop"

function Step($text) { Write-Host "`n== $text" -ForegroundColor Cyan }
function Have($name) { [bool](Get-Command $name -ErrorAction SilentlyContinue) }

if (-not $Dir) {
  if (Test-Path (Join-Path $PSScriptRoot "desktop\__main__.py")) { $Dir = $PSScriptRoot } else { $Dir = Join-Path $HOME "OpenMontage" }
}

Step "Code in $Dir"
if (Test-Path (Join-Path $Dir ".git")) {
  if (Have git) {
    Push-Location $Dir
    $dirty = git status --porcelain --untracked-files=no
    if ($dirty) { Write-Host "Local changes found: not updating the code (commit or stash them first)." -ForegroundColor Yellow }
    else { git pull --ff-only; if ($LASTEXITCODE -ne 0) { Write-Host "Could not update (pull failed); keeping this version." -ForegroundColor Yellow } }
    Pop-Location
  }
} else {
  if (-not (Have git)) { throw "Git is needed to get the code: winget install --id Git.Git -e   (then run this again)" }
  $cloneArgs = @("clone", $Repo, $Dir)
  if ($Branch) { $cloneArgs = @("clone", "--branch", $Branch, $Repo, $Dir) }
  git @cloneArgs
  if ($LASTEXITCODE -ne 0) { throw "git clone failed" }
}
Set-Location $Dir

Step "Python environment"
$py = Join-Path $Dir ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) {
  if (Have py) { py -3 -m venv .venv } elseif (Have python) { python -m venv .venv } else {
    throw "Python 3.10+ is needed: winget install --id Python.Python.3.12 -e   (then run this again)" }
  if ($LASTEXITCODE -ne 0) { throw "creating .venv failed" }
}
& $py -m pip install --upgrade pip --quiet
& $py -m pip install -r requirements.txt -r requirements-desktop.txt
if ($LASTEXITCODE -ne 0) { throw "pip install failed (see above)" }

Step "Remotion packages"
if (Have npm) {
  Push-Location (Join-Path $Dir "remotion-composer"); npm install; Pop-Location
  if ($LASTEXITCODE -ne 0) { Write-Host "npm install failed: the app's Setup page can retry it." -ForegroundColor Yellow }
} else { Write-Host "Node.js not found: install it from the app's Setup page." -ForegroundColor Yellow }

Step "Desktop app page"
if (Have npm) {
  Push-Location (Join-Path $Dir "desktop\web"); npm ci --no-audit --no-fund; if ($LASTEXITCODE -eq 0) { npm run build }; Pop-Location
  if ($LASTEXITCODE -ne 0) { Write-Host "Building the app page failed: the app falls back to its simple page." -ForegroundColor Yellow }
} else { Write-Host "Node.js not found: the app uses its simple page until Node.js is installed and this runs again." -ForegroundColor Yellow }

Step "Lemo-Opuscar style library"
$opuscar = if ($env:LEMO_OPUSCAR_HOME) { $env:LEMO_OPUSCAR_HOME } else { Join-Path $HOME "lemo-opuscar" }
$sh = (Get-Command sh -ErrorAction SilentlyContinue).Source
if (-not $sh) { $sh = @("$env:ProgramFiles\Git\bin\sh.exe", "$env:LOCALAPPDATA\Programs\Git\bin\sh.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1 }
if (-not (Have git) -or -not (Have npm) -or -not $sh) {
  Write-Host "Lemo-Opuscar needs Git and Node.js: install them (the app's Setup page can), then run this again." -ForegroundColor Yellow
} else {
  if (Test-Path (Join-Path $opuscar ".git")) { git -C $opuscar pull --ff-only }
  else { git clone https://github.com/lemomo-ai/lemo-opuscar $opuscar }
  if ($LASTEXITCODE -ne 0) { Write-Host "Getting Lemo-Opuscar failed: the app's Setup page can retry it." -ForegroundColor Yellow }
  else {
    Push-Location $opuscar
    & $sh plugin/skills/lemo-opuscar/scripts/setup.sh deps
    if ($LASTEXITCODE -ne 0) { Write-Host "Lemo-Opuscar setup failed: the app's Setup page can retry it." -ForegroundColor Yellow }
    Pop-Location
  }
}

Step "Desktop shortcut"
$launcher = Join-Path $Dir "Start AI Director.cmd"
$shell = New-Object -ComObject WScript.Shell
$desk = [Environment]::GetFolderPath("Desktop")
$old = Join-Path $desk "OpenMontage.lnk"   # the shortcut from before the rename
if (Test-Path $old) { Remove-Item $old -Force }
$link = $shell.CreateShortcut((Join-Path $desk "AI Director.lnk"))
$link.TargetPath = "$env:WINDIR\System32\WindowsPowerShell\v1.0\powershell.exe"
$link.Arguments = "-NoProfile -WindowStyle Hidden -Command `"& '$py' -m desktop --window`""
$link.WorkingDirectory = $Dir
$link.IconLocation = "$env:WINDIR\System32\imageres.dll,18"
$link.Description = "AI Director"
$link.Save()

Write-Host "`nDone. Open 'AI Director' on your desktop (or run: $launcher)." -ForegroundColor Green
Write-Host "First time: the Setup page shows what is still missing; Settings takes your provider keys."
