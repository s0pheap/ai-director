# AI Director (the OpenMontage desktop app): install or update on this PC (Windows).
#
#   From a copy of the repo:   powershell -ExecutionPolicy Bypass -File install.ps1
#   Fresh PC:                  powershell -ExecutionPolicy Bypass -File install.ps1 -Dir "$HOME\OpenMontage"
#   (AI Director Setup.exe runs this for you.)
#
# It installs what is missing (Git, Python, Node.js, ffmpeg) with winget, gets or updates the code,
# creates .venv and installs the Python packages, builds the app page, installs the Remotion packages
# and the Lemo-Opuscar style library, and puts "AI Director" on the desktop and in the Start menu.
# Claude Code (and signing in) and the provider keys are handled in the app's Setup and Settings.
# Run it again to update: the app's Settings > Updates does exactly that.
param(
  [string]$Repo = "https://github.com/s0pheap/OpenMontage.git",
  [string]$Branch = "",
  [string]$Dir = "",
  [int]$WaitPid = 0,         # update: wait for the running app to close first
  [switch]$Relaunch,         # update: open the app again when done
  [switch]$NoShortcut        # the Setup.exe makes its own shortcuts
)
$ErrorActionPreference = "Stop"

function Step($text) { Write-Host "`n== $text" -ForegroundColor Cyan }
function Warn($text) { Write-Host $text -ForegroundColor Yellow }
function Have($name) { [bool](Get-Command $name -ErrorAction SilentlyContinue) }
function Update-SessionPath {
  $machine = [Environment]::GetEnvironmentVariable("Path", "Machine")
  $user = [Environment]::GetEnvironmentVariable("Path", "User")
  $env:Path = "$machine;$user"
}
function Install-Missing($command, $wingetId, $label) {
  if (Have $command) { return $true }
  if (-not (Have winget)) { Warn "$label is missing and winget is not available: install $label, then run this again."; return $false }
  Write-Host "Installing $label..."
  winget install --id $wingetId -e --silent --accept-source-agreements --accept-package-agreements | Out-Host
  Update-SessionPath
  if (Have $command) { return $true }
  Warn "$label did not install (see above). The app's Setup page can retry it."
  return $false
}

try {
  if ($WaitPid -gt 0) {
    Step "Waiting for AI Director to close"
    $proc = Get-Process -Id $WaitPid -ErrorAction SilentlyContinue
    if ($proc) { $proc.WaitForExit(60000) | Out-Null }
  }
  if (-not $Dir) {
    if (Test-Path (Join-Path $PSScriptRoot "desktop\__main__.py")) { $Dir = $PSScriptRoot } else { $Dir = Join-Path $HOME "OpenMontage" }
  }

  Step "Programs this app needs"
  $git = Install-Missing git "Git.Git" "Git"
  $null = Install-Missing python "Python.Python.3.12" "Python 3.12"
  $node = Install-Missing npm "OpenJS.NodeJS.LTS" "Node.js"
  $null = Install-Missing ffmpeg "Gyan.FFmpeg" "ffmpeg"

  Step "Code in $Dir"
  if (Test-Path (Join-Path $Dir ".git")) {
    if ($git) {
      Push-Location $Dir
      # npm rewrites these lock files on install; they are not the person's changes
      # (git reports on stderr; Windows PowerShell 5.1 would treat that as a stopping error here)
      $ErrorActionPreference = "Continue"
      git checkout -- remotion-composer/package-lock.json desktop/web/package-lock.json 2>$null
      $ErrorActionPreference = "Stop"
      $dirty = git status --porcelain --untracked-files=no
      if ($dirty) { Warn "Local changes found: not updating the code (commit or stash them first)." }
      else { git pull --ff-only; if ($LASTEXITCODE -ne 0) { Warn "Could not update (pull failed); keeping this version." } }
      Pop-Location
    }
  } else {
    if (-not $git) { throw "Git is needed to get the code. Install it (winget install --id Git.Git -e), then run this again." }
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

  Step "App page"
  if ($node) {
    Push-Location (Join-Path $Dir "desktop\web"); npm ci --no-audit --no-fund; if ($LASTEXITCODE -eq 0) { npm run build }; Pop-Location
    if ($LASTEXITCODE -ne 0) { Warn "Building the app page failed: the app falls back to its simple page." }
  } else { Warn "Node.js not found: the app uses its simple page until Node.js is installed and this runs again." }

  Step "Remotion packages"
  if ($node) {
    Push-Location (Join-Path $Dir "remotion-composer"); npm install --no-audit --no-fund; Pop-Location
    if ($LASTEXITCODE -ne 0) { Warn "npm install failed: the app's Setup page can retry it." }
  }

  Step "Lemo-Opuscar style library"
  $opuscar = if ($env:LEMO_OPUSCAR_HOME) { $env:LEMO_OPUSCAR_HOME } else { Join-Path $HOME "lemo-opuscar" }
  $sh = (Get-Command sh -ErrorAction SilentlyContinue).Source
  if (-not $sh) { $sh = @("$env:ProgramFiles\Git\bin\sh.exe", "$env:LOCALAPPDATA\Programs\Git\bin\sh.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1 }
  if (-not $git -or -not $node -or -not $sh) {
    Warn "Lemo-Opuscar needs Git and Node.js: the app's Setup page can install it once they are there."
  } else {
    if (Test-Path (Join-Path $opuscar ".git")) { git -C $opuscar pull --ff-only }
    else { git clone https://github.com/lemomo-ai/lemo-opuscar $opuscar }
    if ($LASTEXITCODE -ne 0) { Warn "Getting Lemo-Opuscar failed: the app's Setup page can retry it." }
    else {
      Push-Location $opuscar
      & $sh plugin/skills/lemo-opuscar/scripts/setup.sh deps
      if ($LASTEXITCODE -ne 0) { Warn "Lemo-Opuscar setup failed: the app's Setup page can retry it." }
      Pop-Location
    }
  }

  $pyw = Join-Path $Dir ".venv\Scripts\pythonw.exe"
  if (-not $NoShortcut) {
    Step "Shortcuts"
    $shell = New-Object -ComObject WScript.Shell
    $desk = [Environment]::GetFolderPath("Desktop")
    $menu = Join-Path ([Environment]::GetFolderPath("Programs")) "AI Director.lnk"
    $old = Join-Path $desk "OpenMontage.lnk"   # the shortcut from before the rename
    if (Test-Path $old) { Remove-Item $old -Force }
    foreach ($path in @((Join-Path $desk "AI Director.lnk"), $menu)) {
      $link = $shell.CreateShortcut($path)
      $link.TargetPath = $pyw
      $link.Arguments = "-m desktop --window"
      $link.WorkingDirectory = $Dir
      $link.IconLocation = (Join-Path $Dir "desktop\assets\icon.ico") + ",0"
      $link.Description = "AI Director"
      $link.Save()
    }
  }

  Write-Host "`nDone." -ForegroundColor Green
  if ($Relaunch) {
    Start-Process -FilePath $pyw -ArgumentList "-m", "desktop", "--window" -WorkingDirectory $Dir
    Write-Host "Opening AI Director again..."
    Start-Sleep -Seconds 3
  } else {
    Write-Host "Open 'AI Director' from the desktop or the Start menu."
    Write-Host "First time: the Setup page shows what is still missing; Settings takes your provider keys."
  }
} catch {
  Write-Host "`n$($_.Exception.Message)" -ForegroundColor Red
  if ($Relaunch) {
    Read-Host "The update did not finish. Press Enter to open AI Director anyway"
    $pyw = Join-Path $Dir ".venv\Scripts\pythonw.exe"
    if (Test-Path $pyw) { Start-Process -FilePath $pyw -ArgumentList "-m", "desktop", "--window" -WorkingDirectory $Dir }
  }
  exit 1
}
