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
  [string]$Repo = "https://github.com/s0pheap/ai-director.git",
  [string]$Branch = "",
  [string]$Dir = "",
  [int]$WaitPid = 0,         # update: wait for the running app to close first
  [switch]$Relaunch,         # update: open the app again when done
  [string]$Runtime = "",     # programs bundled in the Setup; default: <Dir>\..\runtime when it exists
  [switch]$NoShortcut,       # the Setup.exe makes its own shortcuts
  [switch]$PauseOnError      # the Setup.exe: keep the window open so the error can be read
)
$ErrorActionPreference = "Stop"

$logDir = Join-Path $env:LOCALAPPDATA "OpenMontageDesktop"
New-Item -ItemType Directory -Force $logDir | Out-Null
try { Start-Transcript -Path (Join-Path $logDir "install.log") -Force | Out-Null } catch {}

function Step($text) { Write-Host "`n== $text" -ForegroundColor Cyan }
function Warn($text) { Write-Host $text -ForegroundColor Yellow }
# Windows ships python.exe/python3.exe stubs in WindowsApps that only open the Microsoft Store:
# they are not Python.
function Find-Command($name) {
  Get-Command $name -All -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandType -eq "Application" -and
                   -not ($name -like "python*" -and $_.Source -like "*\WindowsApps\*") } |
    Select-Object -First 1
}
function Have($name) { [bool](Find-Command $name) }
# Programs that came inside AI Director Setup (<install folder>\runtime): always first on PATH.
$RuntimePaths = @()
function Use-Runtime($root) {
  if (-not (Test-Path $root)) { return }
  $script:RuntimePaths = @("python", "node", "ffmpeg\bin", "git\cmd", "git\bin") |
    ForEach-Object { Join-Path $root $_ } | Where-Object { Test-Path $_ }
  Update-SessionPath
  if ($script:RuntimePaths) { Write-Host "Using the programs that came with AI Director: $root" }
}
function Update-SessionPath {
  $machine = [Environment]::GetEnvironmentVariable("Path", "Machine")
  $user = [Environment]::GetEnvironmentVariable("Path", "User")
  $env:Path = (@($script:RuntimePaths) + "$machine;$user") -join ";"
}
function Add-UserPath($folder) {
  $user = [Environment]::GetEnvironmentVariable("Path", "User")
  if (($user -split ";") -notcontains $folder) {
    [Environment]::SetEnvironmentVariable("Path", (($user.TrimEnd(";") + ";" + $folder).TrimStart(";")), "User")
  }
  Update-SessionPath
}
function Get-File($url, $name) {
  $out = Join-Path $env:TEMP "aidirector-$name"
  Write-Host "  downloading $url"
  Invoke-WebRequest -Uri $url -OutFile $out -UseBasicParsing
  return $out
}
function Expand-To($zip, $dest) {
  $tmp = Join-Path $env:TEMP ("aidirector-unzip-" + [guid]::NewGuid())
  Expand-Archive -Path $zip -DestinationPath $tmp -Force
  $inner = Get-ChildItem $tmp
  $src = if ($inner.Count -eq 1 -and $inner[0].PSIsContainer) { $inner[0].FullName } else { $tmp }
  if (Test-Path $dest) { Remove-Item $dest -Recurse -Force }
  New-Item -ItemType Directory -Force (Split-Path $dest) | Out-Null
  Move-Item $src $dest
  Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue
}
function Test-PythonOk {
  $exe = Find-Command python
  if (-not $exe) { return $false }
  $v = & $exe.Source -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
  return ($v -and [version]$v -ge [version]"3.10")
}

# Direct downloads, used when winget is missing or fails. All per-user: no administrator rights.
$Fallback = @{
  "Git" = {
    $rel = Invoke-RestMethod "https://api.github.com/repos/git-for-windows/git/releases/latest" -UseBasicParsing
    $asset = @($rel.assets) | Where-Object { $_.name -match '^Git-[\d.]+-64-bit\.exe$' } | Select-Object -First 1
    $exe = Get-File $asset.browser_download_url "git.exe"
    Start-Process $exe -ArgumentList "/VERYSILENT", "/NORESTART", "/NOCANCEL", "/SP-", "/CURRENTUSER" -Wait
    Add-UserPath "$env:LOCALAPPDATA\Programs\Git\cmd"
  }
  "Python" = {
    $exe = Get-File "https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe" "python.exe"
    Start-Process $exe -ArgumentList "/quiet", "InstallAllUsers=0", "PrependPath=1", "Include_launcher=1",
      "InstallLauncherAllUsers=0", "Include_test=0" -Wait
    Add-UserPath "$env:LOCALAPPDATA\Programs\Python\Python312"
    Add-UserPath "$env:LOCALAPPDATA\Programs\Python\Python312\Scripts"
  }
  "Node.js" = {
    $lts = ((Invoke-RestMethod "https://nodejs.org/dist/index.json" -UseBasicParsing) | Where-Object { $_.lts } |
            Select-Object -First 1).version
    $zip = Get-File "https://nodejs.org/dist/$lts/node-$lts-win-x64.zip" "node.zip"
    Expand-To $zip "$env:LOCALAPPDATA\Programs\nodejs"
    Add-UserPath "$env:LOCALAPPDATA\Programs\nodejs"
  }
  "ffmpeg" = {
    $zip = Get-File "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip" "ffmpeg.zip"
    Expand-To $zip "$env:LOCALAPPDATA\Programs\ffmpeg"
    Add-UserPath "$env:LOCALAPPDATA\Programs\ffmpeg\bin"
  }
}
$Manual = @{
  "Git"     = "https://git-scm.com/download/win"
  "Python"  = "https://www.python.org/downloads/  (3.12; tick 'Add python.exe to PATH')"
  "Node.js" = "https://nodejs.org/  (the LTS version)"
  "ffmpeg"  = "https://www.gyan.dev/ffmpeg/builds/  (unzip, add its bin folder to PATH)"
}
$Report = [System.Collections.ArrayList]@()
function Note($name, $state, $detail) { [void]$Report.Add([pscustomobject]@{ Name = $name; State = $state; Detail = $detail }) }

# $check: scriptblock that is true when the program works. Tries winget, then the direct download.
function Install-Missing($label, $check, $wingetId, $needFor, $command) {
  if (& $check) {
    $src = (Find-Command $command).Source
    $bundled = $Runtime -and $src -and $src.StartsWith($Runtime, [StringComparison]::OrdinalIgnoreCase)
    Note $label "ok" $(if ($bundled) { "included with AI Director" } else { "already installed ($src)" })
    return $true
  }
  Write-Host "$label is not installed: installing it..." -ForegroundColor Yellow
  $why = @()
  if (Have winget) {
    winget install --id $wingetId -e --silent --accept-source-agreements --accept-package-agreements | Out-Host
    Update-SessionPath
    if (& $check) { Note $label "new" "installed now (winget)"; return $true }
    $why += "winget could not install it (exit code $LASTEXITCODE)"
  } else { $why += "winget is not available on this PC" }
  try {
    Write-Host "  trying the direct download instead..."
    $old = $ProgressPreference; $ProgressPreference = "SilentlyContinue"
    & $Fallback[$label]
    $ProgressPreference = $old
    if (& $check) { Note $label "new" "installed now (direct download)"; return $true }
    $why += "the direct download finished but $label still does not run"
  } catch { $why += "the direct download failed: $($_.Exception.Message)" }
  Note $label "missing" ("NOT INSTALLED - " + ($why -join "; ") + ". Needed for: $needFor. " +
    "Install it yourself from $($Manual[$label]), then run AI Director Setup again.")
  return $false
}
function Show-Report {
  Write-Host "`n================ What this PC has ================" -ForegroundColor Cyan
  foreach ($r in $Report) {
    switch ($r.State) {
      "ok"      { Write-Host ("  [OK]      {0,-8} {1}" -f $r.Name, $r.Detail) -ForegroundColor Green }
      "new"     { Write-Host ("  [ADDED]   {0,-8} {1}" -f $r.Name, $r.Detail) -ForegroundColor Green }
      "warn"    { Write-Host ("  [WARNING] {0,-8} {1}" -f $r.Name, $r.Detail) -ForegroundColor Yellow }
      "missing" { Write-Host ("  [MISSING] {0,-8} {1}" -f $r.Name, $r.Detail) -ForegroundColor Red }
    }
  }
  Write-Host "==================================================" -ForegroundColor Cyan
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
  if (-not $Runtime) { $Runtime = Join-Path (Split-Path $Dir) "runtime" }
  Use-Runtime $Runtime

  [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
  Step "Internet"
  try { Invoke-WebRequest "https://github.com" -UseBasicParsing -Method Head -TimeoutSec 20 | Out-Null; Note "Internet" "ok" "github.com reachable" }
  catch {
    Note "Internet" "missing" "cannot reach github.com ($($_.Exception.Message)). Connect to the internet (or ask IT to allow github.com), then run AI Director Setup again."
    throw "No internet connection to github.com: the code and the programs below are downloaded from the internet."
  }

  Step "Programs this app needs"
  $git = Install-Missing "Git" { Have git } "Git.Git" "downloading the code" git
  $pyOk = Install-Missing "Python" { Test-PythonOk } "Python.Python.3.12" "running the app (it is a Python app)" python
  $node = Install-Missing "Node.js" { (Have node) -and (Have npm) } "OpenJS.NodeJS.LTS" "the app page and rendering videos (Remotion)" node
  $null = Install-Missing "ffmpeg" { Have ffmpeg } "Gyan.FFmpeg" "making videos (audio/video processing)" ffmpeg
  if (-not $git) { throw "Git is not installed, so the code cannot be downloaded. See the MISSING line below." }
  if (-not $pyOk) { throw "Python 3.10+ is not installed, so the app cannot run. See the MISSING line below." }

  Step "Code in $Dir"
  if (Test-Path (Join-Path $Dir ".git")) {
    if ($git) {
      Push-Location $Dir
      # npm rewrites these lock files on install; they are not the person's changes
      # (git reports on stderr; Windows PowerShell 5.1 would treat that as a stopping error here)
      $ErrorActionPreference = "Continue"
      git checkout -- remotion-composer/package-lock.json desktop/web/package-lock.json 2>$null
      # the repo was renamed (OpenMontage -> ai-director): GitHub redirects, but point the copy at the new name
      $origin = (git remote get-url origin 2>$null | Out-String).Trim()
      if ($origin -match '^https://github\.com/s0pheap/OpenMontage(\.git)?/?$') {
        git remote set-url origin $Repo
        Write-Host "The code now comes from $Repo (the repository was renamed)."
      }
      $ErrorActionPreference = "Stop"
      $dirty = git status --porcelain --untracked-files=no
      if ($dirty) { Warn "Local changes found: not updating the code (commit or stash them first)." }
      else { git pull --ff-only; if ($LASTEXITCODE -ne 0) { Warn "Could not update (pull failed); keeping this version." } }
      Pop-Location
    }
  } else {
    $cloneArgs = @("clone", $Repo, $Dir)
    if ($Branch) { $cloneArgs = @("clone", "--branch", $Branch, $Repo, $Dir) }
    git @cloneArgs
    if ($LASTEXITCODE -ne 0) { throw "Downloading the code from $Repo failed (git clone, see the lines above). Check the internet connection and run AI Director Setup again." }
    Note "Code" "new" "downloaded to $Dir"
  }
  Set-Location $Dir

  Step "Python environment"
  $py = Join-Path $Dir ".venv\Scripts\python.exe"
  if (-not (Test-Path $py)) {
    $known = @("$env:LOCALAPPDATA\Programs\Python\Python312\python.exe", "$env:ProgramFiles\Python312\python.exe") |
      Where-Object { Test-Path $_ } | Select-Object -First 1
    $bundled = Join-Path $Runtime "python\python.exe"
    # the bundled Python already has the app's packages: the venv sees them, pip only adds what is new
    if (Test-Path $bundled) { & $bundled -m venv --system-site-packages .venv }
    elseif (Test-PythonOk) { & (Find-Command python).Source -m venv .venv }
    elseif ($known) { & $known -m venv .venv }
    elseif (Have py) { & (Find-Command py).Source -3 -m venv .venv }
    else { throw "Python 3.10+ is not installed. Install it from $($Manual['Python']), then run AI Director Setup again." }
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $py)) {
      if (Test-Path ".venv") { Remove-Item ".venv" -Recurse -Force -ErrorAction SilentlyContinue }
      throw "Python is installed but could not create the app's Python environment (.venv, see the lines above). Reinstall Python from $($Manual['Python']), then run AI Director Setup again."
    }
  }
  & $py -m pip install --upgrade pip --quiet
  & $py -m pip install -r requirements.txt -r requirements-desktop.txt
  if ($LASTEXITCODE -ne 0) { throw "Installing the app's Python packages failed (pip, see the red lines above). Usually the internet dropped: run AI Director Setup again. If it keeps failing, send the log to the team." }
  Note "Packages" "ok" "Python packages installed"

  Step "App page"
  if ($node) {
    Push-Location (Join-Path $Dir "desktop\web"); npm ci --no-audit --no-fund; if ($LASTEXITCODE -eq 0) { npm run build }; Pop-Location
    if ($LASTEXITCODE -ne 0) { Warn "Building the app page failed: the app falls back to its simple page."; Note "App page" "warn" "build failed (npm): the app uses its simple page. Run AI Director Setup again." }
    else { Note "App page" "ok" "built" }
  } else { Note "App page" "warn" "not built because Node.js is missing: the app uses its simple page." }

  Step "Remotion packages"
  if ($node) {
    Push-Location (Join-Path $Dir "remotion-composer"); npm install --no-audit --no-fund; Pop-Location
    if ($LASTEXITCODE -ne 0) { Note "Remotion" "warn" "npm install failed: rendering videos will not work until the app's Setup page retries it." }
    else { Note "Remotion" "ok" "packages installed" }
  } else { Note "Remotion" "warn" "not installed because Node.js is missing: rendering videos will not work." }

  Step "Lemo-Opuscar style library"
  $opuscar = if ($env:LEMO_OPUSCAR_HOME) { $env:LEMO_OPUSCAR_HOME } else { Join-Path $HOME "lemo-opuscar" }
  $sh = (Get-Command sh -ErrorAction SilentlyContinue).Source
  if (-not $sh) { $sh = @("$env:ProgramFiles\Git\bin\sh.exe", "$env:LOCALAPPDATA\Programs\Git\bin\sh.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1 }
  if (-not $git -or -not $node -or -not $sh) {
    Note "Opuscar" "warn" "skipped: it needs Git and Node.js. The app's Setup page can install it once they are there."
  } else {
    if (Test-Path (Join-Path $opuscar ".git")) { git -C $opuscar pull --ff-only }
    else { git clone https://github.com/lemomo-ai/lemo-opuscar $opuscar }
    if ($LASTEXITCODE -ne 0) { Note "Opuscar" "warn" "download failed: the app's Setup page can retry it." }
    else {
      Push-Location $opuscar
      & $sh plugin/skills/lemo-opuscar/scripts/setup.sh deps
      if ($LASTEXITCODE -ne 0) { Note "Opuscar" "warn" "setup failed: the app's Setup page can retry it." } else { Note "Opuscar" "ok" "installed" }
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

  Show-Report
  Write-Host "`nDone: AI Director is installed." -ForegroundColor Green
  if ($Relaunch) {
    Start-Process -FilePath $pyw -ArgumentList "-m", "desktop", "--window" -WorkingDirectory $Dir
    Write-Host "Opening AI Director again..."
    Start-Sleep -Seconds 3
  } else {
    Write-Host "Open 'AI Director' from the desktop or the Start menu."
    Write-Host "First time: the Setup page shows what is still missing; Settings takes your provider keys."
  }
  $problems = @($Report | Where-Object { $_.State -in "warn", "missing" })
  if ($problems) { Write-Host "It works, but the [WARNING]/[MISSING] lines above limit what it can do." -ForegroundColor Yellow }
  try { Stop-Transcript | Out-Null } catch {}
  if ($PauseOnError -and $problems) { Read-Host "`nPress Enter to close this window" | Out-Null }
} catch {
  Show-Report
  Write-Host "`nWHAT WENT WRONG:" -ForegroundColor Red
  Write-Host "  $($_.Exception.Message)" -ForegroundColor Red
  $missing = @($Report | Where-Object { $_.State -eq "missing" -and $Manual[$_.Name] })
  if ($missing) {
    Write-Host "`nWHAT TO INSTALL:" -ForegroundColor Yellow
    foreach ($m in $missing) { Write-Host "  - $($m.Name): $($Manual[$m.Name])" -ForegroundColor Yellow }
    Write-Host "  Then run AI Director Setup again: it continues where it stopped." -ForegroundColor Yellow
  }
  if ($Relaunch) {
    Read-Host "The update did not finish. Press Enter to open AI Director anyway"
    $pyw = Join-Path $Dir ".venv\Scripts\pythonw.exe"
    if (Test-Path $pyw) { Start-Process -FilePath $pyw -ArgumentList "-m", "desktop", "--window" -WorkingDirectory $Dir }
  }
  Write-Host "The log is in $(Join-Path $logDir 'install.log')"
  try { Stop-Transcript | Out-Null } catch {}
  if ($PauseOnError) { Read-Host "`nAI Director did not install. Press Enter to close this window" | Out-Null }
  exit 1
}
