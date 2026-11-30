@echo off
rem AI Director (OpenMontage desktop app): its own window and tray icon. Run install.ps1 first.
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
  start "AI Director" /min ".venv\Scripts\python.exe" -m desktop --window
) else (
  echo No .venv yet. Run:  powershell -ExecutionPolicy Bypass -File install.ps1
  pause
)
