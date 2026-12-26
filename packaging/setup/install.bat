@echo off
rem HoverAim installer for Windows: runs hoveraim-setup.ps1 next to it, for this one run without the
rem PowerShell execution policy. Double-click it, or run it with options, e.g.:  hoveraim-setup.bat -Uninstall tool
setlocal
(
  powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0hoveraim-setup.ps1" %*
  if errorlevel 1 (
    if not defined HOVERAIM_NO_PAUSE pause
    exit /b 1
  )
  if not defined HOVERAIM_NO_PAUSE pause
  exit /b 0
)
