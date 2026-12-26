@echo off
rem HoverAim installer for Windows. Double-click it, or run:  install.bat ["C:\path\to\OTD\Plugins"]
rem The optional folder is for portable OpenTabletDriver: its Plugins folder.
rem Puts the plugin in <Plugins>\HoverAim and hoveraim.exe in %LOCALAPPDATA%\HoverAim (added to your PATH, with a
rem "HoverAim" Start menu shortcut, and a copy of uninstall.bat). No admin rights needed. Safe to run again (upgrades).
setlocal
set "HA_SELF=%~f0"
set "HA_HERE=%~dp0"
set "HA_PLUGINS=%~1"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$t = [IO.File]::ReadAllText($env:HA_SELF); iex $t.Substring($t.LastIndexOf('#' + '!PS'))"
set "HA_RC=%errorlevel%"
if not defined HOVERAIM_NO_PAUSE pause
exit /b %HA_RC%

#!PS  (everything below is PowerShell, run by the line above)
$ErrorActionPreference = 'Stop'
try {
    $here = $env:HA_HERE
    $la = $env:LOCALAPPDATA
    if ($env:HA_PLUGINS) { $plugins = $env:HA_PLUGINS.TrimEnd('\') } else { $plugins = Join-Path $la 'OpenTabletDriver\Plugins' }
    if ((Split-Path -Leaf $plugins) -ieq 'HoverAim') { $dest = $plugins } else { $dest = Join-Path $plugins 'HoverAim' }

    foreach ($f in 'HoverAim.Plugin.dll', 'HoverAim.Core.dll', 'hoveraim.exe') {
        if (-not (Test-Path -LiteralPath (Join-Path $here $f))) {
            throw "$f is missing next to install.bat. Unzip the whole HoverAim zip, then run install.bat again."
        }
    }

    New-Item -ItemType Directory -Force -Path $dest | Out-Null
    try {
        foreach ($f in 'HoverAim.Plugin.dll', 'HoverAim.Core.dll') {
            Copy-Item -LiteralPath (Join-Path $here $f) -Destination (Join-Path $dest $f) -Force
        }
    } catch {
        throw "Could not copy the plugin into $dest ($($_.Exception.Message)). Close OpenTabletDriver (also from the tray icon), then run install.bat again."
    }
    Write-Host "Plugin installed:  $dest"

    $app = Join-Path $la 'HoverAim'
    New-Item -ItemType Directory -Force -Path $app | Out-Null
    $exe = Join-Path $app 'hoveraim.exe'
    try {
        Copy-Item -LiteralPath (Join-Path $here 'hoveraim.exe') -Destination $exe -Force
    } catch {
        throw "Could not copy hoveraim.exe to $app ($($_.Exception.Message)). Close any HoverAim window, then run install.bat again."
    }
    Write-Host "Program installed: $exe"
    # keep the uninstall script, so HoverAim can be removed without the unzipped folder
    $un = Join-Path $here 'uninstall.bat'
    if (Test-Path -LiteralPath $un) { Copy-Item -LiteralPath $un -Destination (Join-Path $app 'uninstall.bat') -Force }

    # User PATH, once. Read and written raw (REG_EXPAND_SZ), so entries like %USERPROFILE%\bin keep working.
    $reg = [Microsoft.Win32.Registry]::CurrentUser.CreateSubKey('Environment')
    $raw = [string]$reg.GetValue('Path', '', [Microsoft.Win32.RegistryValueOptions]::DoNotExpandEnvironmentNames)
    $parts = @($raw -split ';' | Where-Object { $_ -ne '' })
    $want = $app.TrimEnd('\')
    $has = @($parts | Where-Object { [Environment]::ExpandEnvironmentVariables($_).TrimEnd('\') -ieq $want })
    if ($has.Count -eq 0) {
        $newPath = (@($parts) + $want) -join ';'
        $reg.SetValue('Path', $newPath, [Microsoft.Win32.RegistryValueKind]::ExpandString)
        # tell Windows the environment changed, so new terminals see the PATH
        [Environment]::SetEnvironmentVariable('HOVERAIM_PATH_REFRESH', '1', 'User')
        [Environment]::SetEnvironmentVariable('HOVERAIM_PATH_REFRESH', $null, 'User')
        Write-Host "Added to your PATH: $want (open a new terminal to use it)"
    } else {
        Write-Host "Already on your PATH: $want"
    }
    $reg.Close()

    # Start menu shortcut: search "HoverAim" in the Start menu to open the hoveraim menu.
    $programs = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs'
    New-Item -ItemType Directory -Force -Path $programs | Out-Null
    $lnk = Join-Path $programs 'HoverAim.lnk'
    $shell = New-Object -ComObject WScript.Shell
    $s = $shell.CreateShortcut($lnk)
    $s.TargetPath = $exe
    $s.WorkingDirectory = $app
    $s.Description = 'HoverAim: check setup, tune presets, progress'
    $s.Save()
    Write-Host "Start menu shortcut: $lnk"

    Write-Host ''
    Write-Host 'Restart OpenTabletDriver so it loads the plugin.'
    Write-Host ''
    Write-Host 'Next:'
    Write-Host '  1. In OpenTabletDriver, Filters: add HoverAim Logger, enable it, then Save and Apply.'
    Write-Host '     (HoverAim Filter can stay off until your first tune.)'
    Write-Host '  2. Open HoverAim from the Start menu and choose "Check setup (doctor)",'
    Write-Host '     or in a new terminal run:  hoveraim doctor'
    Write-Host '  3. After some plays: choose "Tune the filter to your plays (tune)", or run:  hoveraim tune'
    Write-Host '  Tab completion in PowerShell: see docs/install.md on GitHub (hoveraim completion powershell).'
    exit 0
} catch {
    Write-Host ''
    Write-Host "Install failed: $($_.Exception.Message)"
    exit 1
}
