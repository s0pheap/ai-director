# Builds installer\Output\AI Director Setup.exe with Inno Setup 6.
#
#   powershell -ExecutionPolicy Bypass -File installer\build.ps1                 # code from feat/desktop-runner
#   powershell -ExecutionPolicy Bypass -File installer\build.ps1 -Branch main    # once the app is on main
#
# Needs Inno Setup 6 (free): winget install --id JRSoftware.InnoSetup -e --scope user
param([string]$Branch = "feat/desktop-runner")
$ErrorActionPreference = "Stop"

$iscc = @("$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe", "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
          "$env:ProgramFiles\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { throw "Inno Setup 6 is not installed: winget install --id JRSoftware.InnoSetup -e --scope user" }

& $iscc "/DBranch=$Branch" (Join-Path $PSScriptRoot "AIDirector.iss")
if ($LASTEXITCODE -ne 0) { throw "Inno Setup failed" }
Write-Host "`nBuilt: $(Join-Path $PSScriptRoot 'Output\AI Director Setup.exe')" -ForegroundColor Green
