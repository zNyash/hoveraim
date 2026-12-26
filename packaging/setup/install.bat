@echo off
rem HoverAim installer for Windows: runs hoveraim-setup.ps1 next to it, for this one run without the
rem PowerShell execution policy. Double-click it, or run it with options, e.g.:  hoveraim-setup.bat -Uninstall tool
setlocal
set "HOVERAIM_FROM_BAT=%~f0"
(
  powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0hoveraim-setup.ps1" %*
  if errorlevel 1 (
    if not defined HOVERAIM_NO_PAUSE pause
    exit /b 1
  )
  if not defined HOVERAIM_NO_PAUSE pause
  if not exist "%~dp0hoveraim-setup.ps1" ((goto) 2>nul & del "%~f0" & cd /d "%TEMP%" & rd "%~dp0" 2>nul & (call ))
  exit /b 0
)
