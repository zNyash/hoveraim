@echo off
rem HoverAim uninstaller for Windows. Double-click it, or run:  uninstall.bat ["C:\path\to\OTD\Plugins"]
rem Removes the plugin, hoveraim.exe, its PATH entry and Start menu shortcut, then asks before deleting your
rem logs and data (%LOCALAPPDATA%\HoverAim).
setlocal
rem Run from %LOCALAPPDATA%\HoverAim, answering y would delete this file while cmd still reads it, so a copy in
rem %TEMP% does the work. The copy gets the Plugins folder through HA_PLUGINS. It runs without "call", so cmd
rem hands over to it for good: after a call, cmd reopens this file, which fails once its folder is deleted. The
rem copy's exit code is the script's. No delayed expansion here: it would strip the "!" in the PowerShell line below.
if defined HA_UNINSTALL_COPY goto start
set "HA_PLUGINS=%~1"
set "HA_IN_HOME="
if /i "%~dp0"=="%LOCALAPPDATA%\HoverAim\" set "HA_IN_HOME=1"
for %%I in ("%LOCALAPPDATA%\HoverAim\.") do if /i "%~sdp0"=="%%~sI\" set "HA_IN_HOME=1"
if not defined HA_IN_HOME goto start
copy /y "%~f0" "%TEMP%\hoveraim-uninstall.bat" >nul || goto start
set "HA_UNINSTALL_COPY=1"
cd /d "%TEMP%"
".\hoveraim-uninstall.bat"
:start
set "HA_SELF=%~f0"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$t = [IO.File]::ReadAllText($env:HA_SELF); iex $t.Substring($t.LastIndexOf('#' + '!PS'))"
set "HA_RC=%errorlevel%"
if not "%HA_RC%"=="0" goto done
if not exist "%LOCALAPPDATA%\HoverAim\" goto done
echo.
echo Your HoverAim logs and data are in "%LOCALAPPDATA%\HoverAim".
set "HA_ANS="
set /p "HA_ANS=Delete your HoverAim logs and data too? [y/N] "
if /i "%HA_ANS%"=="y" goto wipe
if /i "%HA_ANS%"=="yes" goto wipe
echo Kept "%LOCALAPPDATA%\HoverAim"
goto done
:wipe
rd /s /q "%LOCALAPPDATA%\HoverAim"
if exist "%LOCALAPPDATA%\HoverAim\" (
  echo Some files could not be deleted: close HoverAim and delete "%LOCALAPPDATA%\HoverAim" by hand.
) else (
  echo Deleted "%LOCALAPPDATA%\HoverAim"
)
:done
echo.
echo Restart OpenTabletDriver to finish.
if not defined HOVERAIM_NO_PAUSE pause
exit /b %HA_RC%

#!PS  (everything below is PowerShell, run by the line above)
$ErrorActionPreference = 'Stop'
try {
    $la = $env:LOCALAPPDATA
    if ($env:HA_PLUGINS) { $plugins = $env:HA_PLUGINS.TrimEnd('\') } else { $plugins = Join-Path $la 'OpenTabletDriver\Plugins' }
    if ((Split-Path -Leaf $plugins) -ieq 'HoverAim') { $dest = $plugins } else { $dest = Join-Path $plugins 'HoverAim' }

    if (Test-Path -LiteralPath $dest) {
        try { Remove-Item -LiteralPath $dest -Recurse -Force }
        catch { throw "Could not remove $dest ($($_.Exception.Message)). Close OpenTabletDriver (also from the tray icon), then run uninstall.bat again." }
        Write-Host "Plugin removed:  $dest"
    } else {
        Write-Host "No plugin at $dest"
    }

    $app = Join-Path $la 'HoverAim'
    $exe = Join-Path $app 'hoveraim.exe'
    if (Test-Path -LiteralPath $exe) {
        try { Remove-Item -LiteralPath $exe -Force }
        catch { throw "Could not remove $exe ($($_.Exception.Message)). Close any HoverAim window, then run uninstall.bat again." }
        Write-Host "Program removed: $exe"
    }

    $reg = [Microsoft.Win32.Registry]::CurrentUser.CreateSubKey('Environment')
    $raw = [string]$reg.GetValue('Path', '', [Microsoft.Win32.RegistryValueOptions]::DoNotExpandEnvironmentNames)
    $parts = @($raw -split ';' | Where-Object { $_ -ne '' })
    $want = $app.TrimEnd('\')
    $keep = @($parts | Where-Object { [Environment]::ExpandEnvironmentVariables($_).TrimEnd('\') -ine $want })
    if ($keep.Count -ne $parts.Count) {
        $newPath = $keep -join ';'
        $reg.SetValue('Path', $newPath, [Microsoft.Win32.RegistryValueKind]::ExpandString)
        [Environment]::SetEnvironmentVariable('HOVERAIM_PATH_REFRESH', '1', 'User')
        [Environment]::SetEnvironmentVariable('HOVERAIM_PATH_REFRESH', $null, 'User')
        Write-Host "Removed from your PATH: $want"
    }
    $reg.Close()

    $lnk = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs\HoverAim.lnk'
    if (Test-Path -LiteralPath $lnk) {
        Remove-Item -LiteralPath $lnk -Force
        Write-Host "Start menu shortcut removed: $lnk"
    }
    exit 0
} catch {
    Write-Host ''
    Write-Host "Uninstall failed: $($_.Exception.Message)"
    exit 1
}
