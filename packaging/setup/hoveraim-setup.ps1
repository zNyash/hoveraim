# HoverAim installer for Windows: installs, updates, adds the hoveraim tool and uninstalls. Run it again any time.
# In PowerShell:
#   irm https://github.com/zNyash/hoveraim/releases/latest/download/install.ps1 | iex
# Options (irm | iex can't pass arguments, so each also has an environment variable, set before that line):
#   -Tool / -NoTool            $env:HOVERAIM_TOOL = '1' / '0'     add or skip the hoveraim tool without asking
#   -Update                    $env:HOVERAIM_UPDATE = '1'         update what is installed without asking
#   -Uninstall tool|plugin|all $env:HOVERAIM_UNINSTALL = 'tool'   remove without asking (your data is kept)
#   -DeleteData                $env:HOVERAIM_DELETE_DATA = '1'    with -Uninstall: also delete logs, tunes, settings
#   -Plugins PATH              $env:HOVERAIM_PLUGINS = 'D:\OTD\userdata\Plugins'   portable OpenTabletDriver
#   -Version X.Y.Z             $env:HOVERAIM_VERSION = '0.2.0'    that release instead of the newest
#   -Yes                       $env:HOVERAIM_YES = '1'            accept the default answer of every question
# or:  & ([scriptblock]::Create((irm https://github.com/zNyash/hoveraim/releases/latest/download/install.ps1))) -Tool
# The same script is the manual zip's installer (install.bat runs it; it installs the files next to it, offline) and
# the copy kept in %LOCALAPPDATA%\HoverAim as hoveraim-setup.ps1 with hoveraim-setup.bat (it asks GitHub for the
# newest release; offline it can only uninstall).
# With nobody to answer (no console, input redirected, -NonInteractive) nothing is asked: the plugin is installed or
# updated, an installed tool is kept and updated, and nothing is ever removed.
# Everything runs inside one script block, so a download cut off part-way fails to parse and runs nothing. It never
# calls exit (under iex that would close the PowerShell window); errors are thrown, which -File turns into exit code 1.
# Keep this file ASCII: Windows PowerShell 5.1 may decode a download without a charset as Latin-1. Works in Windows
# PowerShell 5.1 and PowerShell 7: no ??, no ternary, no ConvertFrom-Json -AsHashtable.

param(
    [switch]$Tool,
    [switch]$NoTool,
    [switch]$Update,
    [string]$Uninstall = '',
    [switch]$DeleteData,
    [string]$Plugins = '',
    [string]$Version = '',
    [switch]$Yes,
    [switch]$Help
)

& {
    param($self)
    $ErrorActionPreference = 'Stop'
    $ProgressPreference = 'SilentlyContinue'   # Windows PowerShell 5.1 downloads far slower with a progress bar
    $ellipsis = [string][char]0x2026

    # Every piece of state lives in $S: functions change its keys (a plain assignment in a function stays local).
    $S = @{}

    # hoveraim-setup.bat (kept in the data folder; the manual zip's install.bat is the same file). CRLF, ASCII.
    # Plain lines, no parenthesised block (an exit /b inside one can lose its exit code). When the kept copy
    # uninstalls everything, the script leaves this .bat alone (HOVERAIM_FROM_BAT names it) and the .bat deletes
    # itself on its last line: (goto) leaves the batch file first, so cmd never goes back to read a file that's gone.
    $batText = (@(
        '@echo off',
        'rem HoverAim installer for Windows: runs hoveraim-setup.ps1 next to it, for this one run without the',
        'rem PowerShell execution policy. Double-click it, or run it with options, e.g.:  hoveraim-setup.bat -Uninstall tool',
        'setlocal',
        'set "HOVERAIM_FROM_BAT=%~f0"',
        'powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0hoveraim-setup.ps1" %*',
        'if errorlevel 1 goto failed',
        'if not defined HOVERAIM_NO_PAUSE pause',
        'if not exist "%~dp0hoveraim-setup.ps1" ((goto) 2>nul & del "%~f0" & cd /d "%TEMP%" & rd "%~dp0" 2>nul & (call ))',
        'exit /b 0',
        ':failed',
        'if not defined HOVERAIM_NO_PAUSE pause',
        'exit /b 1'
    ) -join "`r`n") + "`r`n"

    function Say([string]$text) { Write-Host $text }

    function Test-Version([string]$v) {
        return ($v -and ($v -match '^[0-9][0-9A-Za-z.-]*$'))
    }

    # true when version $a is older than version $b (numbers compared as numbers)
    function Test-Older([string]$a, [string]$b) {
        $x = @($a -split '[.-]')
        $y = @($b -split '[.-]')
        $n = [Math]::Max($x.Count, $y.Count)
        for ($i = 0; $i -lt $n; $i++) {
            $p = '0'; $q = '0'
            if ($i -lt $x.Count) { $p = $x[$i] }
            if ($i -lt $y.Count) { $q = $y[$i] }
            $pi = 0; $qi = 0
            if ([int]::TryParse($p, [ref]$pi) -and [int]::TryParse($q, [ref]$qi)) {
                if ($pi -lt $qi) { return $true }
                if ($pi -gt $qi) { return $false }
            } else {
                $c = [string]::CompareOrdinal($p, $q)
                if ($c -lt 0) { return $true }
                if ($c -gt 0) { return $false }
            }
        }
        return $false
    }

    # ------------------------------------------------------------------------------------------------ answers

    # An answer, trimmed and lower-cased, or $null at the end of input (or when nobody can answer).
    function Read-Answer([string]$prompt) {
        Write-Host -NoNewline "$prompt "
        if ($S.ttyFile) {
            if ($S.ai -ge $S.answers.Count) { Write-Host ''; return $null }
            $a = [string]$S.answers[$S.ai]
            $S.ai = $S.ai + 1
            Write-Host $a
        } else {
            try { $a = Read-Host } catch { Write-Host ''; return $null }
            if ($null -eq $a) { Write-Host ''; return $null }
        }
        return $a.Trim().ToLowerInvariant()
    }

    # Ask QUESTION DEFAULT: the default when nobody can answer, with -Yes, or on any answer but yes or no.
    function Ask([string]$question, [bool]$default) {
        if ($S.tty -and -not $S.yes) {
            $a = Read-Answer $question
            if ($a -eq 'y' -or $a -eq 'yes') { return $true }
            if ($a -eq 'n' -or $a -eq 'no') { return $false }
        }
        return $default
    }

    # A choice from $valid; one that isn't offered is asked once more; then (or at the end of input) $null.
    function Choose([string[]]$valid) {
        for ($i = 0; $i -lt 2; $i++) {
            $a = Read-Answer 'Choose:'
            if ($null -eq $a) { return $null }
            if ($a -and ($valid -contains $a)) { return $a }
            Say "`"$a`" is not one of the choices."
        }
        return $null
    }

    # ------------------------------------------------------------------------------------------------ state

    function Read-SavedState {
        $S.stPlugins = ''
        $S.stVersion = ''
        $f = Join-Path $S.data 'install.json'
        if (-not (Test-Path -LiteralPath $f)) { return }
        try {
            $j = [IO.File]::ReadAllText($f) | ConvertFrom-Json
            if ($j.plugins) { $S.stPlugins = [string]$j.plugins }
            if ($j.version) { $S.stVersion = [string]$j.version }
        } catch { }
    }

    function Write-State([string]$v) {
        New-Item -ItemType Directory -Force -Path $S.data | Out-Null
        $o = New-Object PSObject -Property ([ordered]@{ plugins = $S.plugins; tool = [bool]$S.toolOn; version = $v })
        $json = $o | ConvertTo-Json
        $f = Join-Path $S.data 'install.json'
        [IO.File]::WriteAllText("$f.new", $json + "`n", (New-Object Text.UTF8Encoding $false))
        Move-Item -LiteralPath "$f.new" -Destination $f -Force
    }

    # ------------------------------------------------------------------------------------------------ detection

    function Get-ToolVersion {
        $v = ''
        try {
            $ErrorActionPreference = 'Continue'
            # piped $null: an old build that reads stdin must not wait for it
            $out = @($null | & $S.toolPath --version 2>$null) | Where-Object { "$_".Trim() } | Select-Object -Last 1
            $word = ("$out".Trim() -split '\s+')[-1]
            if (Test-Version $word) { $v = $word }
        } catch {
            $v = ''
        } finally {
            $ErrorActionPreference = 'Stop'
        }
        return $v
    }

    function Get-State {
        $pd = $S.pluginDir
        $S.pluginOn = $false
        $S.pluginVer = ''
        $S.oldLayout = $false
        if ((Test-Path -LiteralPath (Join-Path $pd 'HoverAim.Plugin.dll')) -or
            (Test-Path -LiteralPath (Join-Path $pd 'HoverAim.Core.dll'))) {
            $S.pluginOn = $true
            $S.oldLayout = $true
        }
        if (Test-Path -LiteralPath (Join-Path $pd 'HoverAim.dll')) {
            $S.pluginOn = $true
            $vf = Join-Path $pd 'hoveraim-version.txt'
            if ((-not $S.oldLayout) -and (Test-Path -LiteralPath $vf)) {
                $v = [string](Get-Content -LiteralPath $vf -TotalCount 1)
                $v = $v.Trim()
                if (Test-Version $v) { $S.pluginVer = $v }
            }
        }

        $S.strays = @()
        if (Test-Path -LiteralPath $S.plugins -PathType Container) {
            foreach ($d in @(Get-ChildItem -LiteralPath $S.plugins -Directory -Force)) {
                if ($d.FullName.TrimEnd('\', '/') -ieq $pd.TrimEnd('\', '/')) { continue }
                if ((Test-Path -LiteralPath (Join-Path $d.FullName 'HoverAim.dll')) -or
                    (Test-Path -LiteralPath (Join-Path $d.FullName 'HoverAim.Plugin.dll'))) {
                    $S.strays += $d.FullName
                }
            }
        }

        $S.toolOn = Test-Path -LiteralPath $S.toolPath
        $S.toolVer = ''
        if ($S.toolOn) { $S.toolVer = Get-ToolVersion }
    }

    function Get-PluginDesc {
        if ($S.pluginVer) { return "plugin $($S.pluginVer)" }
        return 'plugin (an older version)'
    }

    function Get-ToolDesc {
        if ($S.toolVer) { return "hoveraim tool $($S.toolVer)" }
        return 'hoveraim tool (version unknown)'
    }

    function Show-Strays {
        foreach ($d in $S.strays) {
            Say "Another HoverAim copy is in ${d}: OTD would load the filter twice, so it is removed when the plugin is installed."
        }
    }

    function Show-Status {
        if ($S.pluginOn -and $S.toolOn) { Say "Installed: $(Get-PluginDesc), $(Get-ToolDesc)" }
        elseif ($S.pluginOn) { Say "Installed: $(Get-PluginDesc) (hoveraim tool not installed)" }
        else { Say "Installed: $(Get-ToolDesc) (plugin not installed)" }
        if ($S.plugins -ine $S.defaultPlugins) { Say "  Plugins folder: $($S.plugins)" }
        Show-Strays
    }

    function Test-UpdateAvailable {
        if (-not $S.latest) { return $false }
        if ($S.pluginOn) {
            if (-not $S.pluginVer) { return $true }
            if (Test-Older $S.pluginVer $S.latest) { return $true }
        }
        if ($S.toolOn) {
            if (-not $S.toolVer) { return $true }
            if (Test-Older $S.toolVer $S.latest) { return $true }
        }
        return $false
    }

    # $S.latest from the releases/latest redirect, or '' (offline)
    function Find-Latest {
        $S.latest = ''
        $url = 'https://github.com/zNyash/hoveraim/releases/latest'
        if ($env:HOVERAIM_LATEST_URL) { $url = $env:HOVERAIM_LATEST_URL }
        $loc = ''
        try {
            $req = [Net.HttpWebRequest]::Create($url)
            $req.AllowAutoRedirect = $false
            $req.Method = 'HEAD'
            $req.Timeout = 20000
            $resp = $req.GetResponse()
            $loc = [string]$resp.Headers['Location']
            $resp.Close()
        } catch {
            $loc = ''
        }
        $tag = ($loc.TrimEnd('/') -split '/')[-1]
        if ($tag.StartsWith('v')) { $tag = $tag.Substring(1) }
        if (Test-Version $tag) { $S.latest = $tag }
    }

    # ------------------------------------------------------------------------------------------------ files

    function Get-ReleaseFile([string]$name) {
        $dest = Join-Path $S.tmp $name
        try {
            Invoke-WebRequest -UseBasicParsing -Uri "$($S.base)/v$($S.latest)/$name" -OutFile $dest
        } catch {
            throw "Could not download $name of HoverAim $($S.latest) from $($S.base)/v$($S.latest)/ ($($_.Exception.Message)). Check the version and your connection. Nothing was changed."
        }
        $want = $null
        foreach ($line in [IO.File]::ReadAllLines((Join-Path $S.tmp 'SHA256SUMS.txt'))) {
            $parts = $line.Trim() -split '\s+', 2
            if ($parts.Count -eq 2 -and $parts[1].TrimStart('*') -eq $name) { $want = $parts[0] }
        }
        if (-not $want) { throw "SHA256SUMS.txt has no line for $name, so the download can't be checked. Nothing was changed." }
        # .NET directly, not Get-FileHash: that one lives in a module that Windows PowerShell 5.1 can't load when it
        # was started from PowerShell 7 (PSModulePath then points at 7's modules).
        $sha = [Security.Cryptography.SHA256]::Create()
        $fs = [IO.File]::OpenRead($dest)
        try { $got = [BitConverter]::ToString($sha.ComputeHash($fs)).Replace('-', '') } finally { $fs.Dispose(); $sha.Dispose() }
        if ($got -ne $want) { throw "$name does not match its published checksum. Nothing was changed." }   # -ne ignores case
        return $dest
    }

    # Gets every file the change needs (downloaded and checked, or from the unzipped folder) before anything on the
    # machine changes.
    function Get-Sources([bool]$plugin, [bool]$tool) {
        $S.srcDll = $null
        $S.srcTool = $null
        $S.srcSetup = $null
        if ($S.mode -eq 'local') {
            $S.srcDll = Join-Path $S.here 'HoverAim.dll'
            $S.srcTool = Join-Path $S.here 'hoveraim.exe'
            $S.srcSetup = Join-Path $S.here 'hoveraim-setup.ps1'
            $need = @($S.srcDll, $S.srcSetup)
            if ($tool) { $need += $S.srcTool }
            foreach ($f in $need) {
                if (-not (Test-Path -LiteralPath $f)) {
                    throw "$(Split-Path -Leaf $f) is missing next to hoveraim-setup.ps1. Unzip the whole HoverAim zip, then run install.bat again."
                }
            }
            return
        }
        Say "Downloading HoverAim $($S.latest) ..."
        try {
            Invoke-WebRequest -UseBasicParsing -Uri "$($S.base)/v$($S.latest)/SHA256SUMS.txt" -OutFile (Join-Path $S.tmp 'SHA256SUMS.txt')
        } catch {
            throw "Could not download HoverAim $($S.latest) from $($S.base)/v$($S.latest)/ ($($_.Exception.Message)). Check the version and your connection. Nothing was changed."
        }
        $S.srcSetup = Get-ReleaseFile 'install.ps1'
        if ($plugin) {
            $zip = Get-ReleaseFile 'HoverAim.zip'
            $unz = Join-Path $S.tmp 'zip'
            Add-Type -AssemblyName System.IO.Compression.FileSystem   # not Expand-Archive: same module problem as above
            if (Test-Path -LiteralPath $unz) { Remove-Item -LiteralPath $unz -Recurse -Force }
            [IO.Compression.ZipFile]::ExtractToDirectory($zip, $unz)
            $S.srcDll = Join-Path $unz 'HoverAim.dll'
            if (-not (Test-Path -LiteralPath $S.srcDll)) { throw 'HoverAim.zip has no HoverAim.dll. Nothing was changed.' }
        }
        if ($tool) { $S.srcTool = Get-ReleaseFile 'hoveraim-windows-x64.exe' }
    }

    # Removes a file; one that is in use (OpenTabletDriver has the DLL loaded, hoveraim.exe is running) is renamed
    # out of the way instead, which Windows allows, and removed on a later run.
    function Remove-InUse([string]$path) {
        if (-not (Test-Path -LiteralPath $path)) { return }
        try {
            Remove-Item -LiteralPath $path -Force
        } catch {
            Move-Item -LiteralPath $path -Destination ("$path.old-" + [guid]::NewGuid().ToString('N')) -Force
        }
    }

    function Clear-OldCopies([string]$dir) {
        if (Test-Path -LiteralPath $dir -PathType Container) {
            Get-ChildItem -LiteralPath $dir -Force -Filter '*.old-*' | ForEach-Object {
                Remove-Item -LiteralPath $_.FullName -Force -ErrorAction SilentlyContinue
            }
        }
    }

    function Remove-Strays {
        $names = 'HoverAim.dll', 'HoverAim.pdb', 'HoverAim.deps.json', 'HoverAim.Plugin.dll', 'HoverAim.Plugin.pdb',
                 'HoverAim.Plugin.deps.json', 'HoverAim.Core.dll', 'HoverAim.Core.pdb', 'hoveraim-version.txt', 'INSTALL.txt',
                 'metadata.json'
        foreach ($d in $S.strays) {
            foreach ($n in $names) { Remove-InUse (Join-Path $d $n) }
            Clear-OldCopies $d
            if (@(Get-ChildItem -LiteralPath $d -Force).Count -eq 0) {
                Remove-Item -LiteralPath $d -Force
                Say "Removed another HoverAim copy (OTD would load the filter twice): $d"
            } else {
                Say "Removed another HoverAim copy (OTD would load the filter twice) from $d; its other files are left."
            }
        }
        $S.strays = @()
    }

    function Install-Plugin {
        $pd = $S.pluginDir
        New-Item -ItemType Directory -Force -Path $pd | Out-Null
        Clear-OldCopies $pd
        $dll = Join-Path $pd 'HoverAim.dll'
        try {
            Copy-Item -LiteralPath $S.srcDll -Destination "$dll.new" -Force
            Remove-InUse $dll
            Move-Item -LiteralPath "$dll.new" -Destination $dll -Force
            # 0.1.9 and older: two files. Never leave them next to HoverAim.dll: OTD would load the filter twice.
            Remove-InUse (Join-Path $pd 'HoverAim.Plugin.dll')
            Remove-InUse (Join-Path $pd 'HoverAim.Core.dll')
        } catch {
            throw "Could not write the plugin into $pd ($($_.Exception.Message)). Close OpenTabletDriver (also from the tray icon), then run this again."
        }
        [IO.File]::WriteAllText((Join-Path $pd 'hoveraim-version.txt'), "$($S.latest)`n")
        # what OTD's Plugin Manager shows (owner, version, links); older releases have none
        $meta = Join-Path (Split-Path -Parent $S.srcDll) 'metadata.json'
        if (Test-Path -LiteralPath $meta) { Copy-Item -LiteralPath $meta -Destination (Join-Path $pd 'metadata.json') -Force }
        Remove-Strays
    }

    function Remove-Plugin {
        $pd = $S.pluginDir
        if (Test-Path -LiteralPath $pd) {
            try {
                Remove-Item -LiteralPath $pd -Recurse -Force
            } catch {
                throw "Could not remove $pd ($($_.Exception.Message)). Close OpenTabletDriver (also from the tray icon), then run this again."
            }
        }
        Remove-Strays
    }

    function Get-UserPathParts {
        $reg = [Microsoft.Win32.Registry]::CurrentUser.CreateSubKey('Environment')
        $raw = [string]$reg.GetValue('Path', '', [Microsoft.Win32.RegistryValueOptions]::DoNotExpandEnvironmentNames)
        $reg.Close()
        return @($raw -split ';' | Where-Object { $_ -ne '' })
    }

    function Set-UserPath([string[]]$parts) {
        # written raw (REG_EXPAND_SZ), so entries like %USERPROFILE%\bin keep working
        $reg = [Microsoft.Win32.Registry]::CurrentUser.CreateSubKey('Environment')
        $reg.SetValue('Path', ($parts -join ';'), [Microsoft.Win32.RegistryValueKind]::ExpandString)
        $reg.Close()
        # tell Windows the environment changed, so new terminals see the PATH
        [Environment]::SetEnvironmentVariable('HOVERAIM_PATH_REFRESH', '1', 'User')
        [Environment]::SetEnvironmentVariable('HOVERAIM_PATH_REFRESH', $null, 'User')
    }

    function Install-Tool {
        $app = $S.data
        New-Item -ItemType Directory -Force -Path $app | Out-Null
        Clear-OldCopies $app
        $exe = $S.toolPath
        try {
            Copy-Item -LiteralPath $S.srcTool -Destination "$exe.new" -Force
            Remove-InUse $exe
            Move-Item -LiteralPath "$exe.new" -Destination $exe -Force
        } catch {
            throw "Could not copy hoveraim.exe to $app ($($_.Exception.Message)). Close any HoverAim window, then run this again."
        }
        if (-not $S.onWindows) { return }

        $want = $app.TrimEnd('\')
        $parts = Get-UserPathParts
        $has = @($parts | Where-Object { [Environment]::ExpandEnvironmentVariables($_).TrimEnd('\') -ieq $want })
        if ($has.Count -eq 0) {
            Set-UserPath (@($parts) + $want)
            Say "  Added to your PATH: $want (open a new terminal to use it)"
        }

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
        Say "  Start menu shortcut: $lnk"
        Say '  Tab completion in PowerShell: see docs/install.md on GitHub (hoveraim completion powershell).'
    }

    # Only the tool's own files: %LOCALAPPDATA%\HoverAim is also the data folder.
    function Remove-Tool {
        try {
            Remove-InUse $S.toolPath
        } catch {
            throw "Could not remove $($S.toolPath) ($($_.Exception.Message)). Close any HoverAim window, then run this again."
        }
        if (-not $S.onWindows) { return }
        $want = $S.data.TrimEnd('\')
        $parts = Get-UserPathParts
        $keep = @($parts | Where-Object { [Environment]::ExpandEnvironmentVariables($_).TrimEnd('\') -ine $want })
        if ($keep.Count -ne $parts.Count) {
            Set-UserPath $keep
            Say "Removed from your PATH: $want"
        }
        $lnk = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs\HoverAim.lnk'
        if (Test-Path -LiteralPath $lnk) {
            Remove-Item -LiteralPath $lnk -Force
            Say "Start menu shortcut removed: $lnk"
        }
    }

    function Save-KeptCopy {
        New-Item -ItemType Directory -Force -Path $S.data | Out-Null
        $ps1 = Join-Path $S.data 'hoveraim-setup.ps1'
        if ($S.srcSetup -and ($S.srcSetup -ine $ps1)) {
            Copy-Item -LiteralPath $S.srcSetup -Destination "$ps1.new" -Force
            Move-Item -LiteralPath "$ps1.new" -Destination $ps1 -Force
        }
        [IO.File]::WriteAllText((Join-Path $S.data 'hoveraim-setup.bat'), $batText, [Text.Encoding]::ASCII)
        Remove-Item -LiteralPath (Join-Path $S.data 'uninstall.bat') -Force -ErrorAction SilentlyContinue   # 0.1.9 and older
    }

    $installerFiles = 'hoveraim.exe', 'hoveraim-setup.ps1', 'hoveraim-setup.bat', 'install.json', 'install.json.new',
                      'uninstall.bat', 'hoveraim.exe.new', 'hoveraim-setup.ps1.new'

    function Test-HasData {
        if (-not (Test-Path -LiteralPath $S.data -PathType Container)) { return $false }
        foreach ($f in @(Get-ChildItem -LiteralPath $S.data -Force)) {
            if ($installerFiles -contains $f.Name) { continue }
            if ($f.Name -like '*.old-*') { continue }
            return $true
        }
        return $false
    }

    function Remove-Data {
        foreach ($f in @(Get-ChildItem -LiteralPath $S.data -Force)) {
            if ($installerFiles -contains $f.Name) { continue }
            Remove-Item -LiteralPath $f.FullName -Recurse -Force -ErrorAction SilentlyContinue
        }
        if (Test-HasData) { Say "Some files in $($S.data) could not be deleted: close HoverAim and delete them by hand." }
        else { Say "Deleted your logs, tunes and settings in $($S.data)" }
    }

    function Show-Restart {
        if (-not $S.onWindows) { return }
        $otd = @(Get-Process -Name 'OpenTabletDriver.Daemon', 'OpenTabletDriver.UX.Wpf', 'OpenTabletDriver.UX' -ErrorAction SilentlyContinue)
        if ($otd.Count -gt 0) { Say 'Restart OpenTabletDriver to load the change (also from the tray icon).' }
    }

    function Show-Again {
        Say 'Update, add the tool or uninstall later: run the same line again (or, offline: & "$env:LOCALAPPDATA\HoverAim\hoveraim-setup.bat").'
    }

    # ------------------------------------------------------------------------------------------------ actions

    function Get-Verb([string]$old, [bool]$was) {
        if (-not $was) { return 'installed' }
        if ($old -eq $S.latest) { return 'reinstalled' }
        if ($old) { return "updated from $old" }
        return 'updated'
    }

    function Invoke-Install([bool]$plugin, [bool]$tool) {
        Get-Sources $plugin $tool
        $wasPlugin = [bool]$S.pluginOn
        $wasTool = [bool]$S.toolOn
        Say ''
        if ($plugin) {
            Install-Plugin
            $S.pluginOn = $true
            Say "Plugin $($S.latest) $(Get-Verb $S.pluginVer $wasPlugin): $($S.pluginDir)"
            $S.pluginVer = $S.latest
        }
        if ($tool) {
            Install-Tool
            $S.toolOn = $true
            Say "hoveraim tool $($S.latest) $(Get-Verb $S.toolVer $wasTool): $($S.toolPath)"
            $S.toolVer = $S.latest
        }
        Save-KeptCopy
        Write-State $S.latest
        Say ''
        if ($plugin) { Show-Restart }
        if ($S.toolOn) {
            if ((-not $wasPlugin) -or (-not $wasTool)) {
                Say 'Next:'
                Say '  1. In OpenTabletDriver, Filters: add HoverAim Logger, enable it, then Save and Apply.'
                Say '     (HoverAim Filter can stay off until your first tune.)'
                Say '  2. Open HoverAim from the Start menu and choose "Check setup (doctor)",'
                Say '     or in a new terminal run:  hoveraim doctor'
                Say '  3. After some plays: choose "Tune the filter to your plays (tune)", or run:  hoveraim tune'
            }
        } elseif (-not $wasPlugin) {
            Say 'Next: in OpenTabletDriver, Filters: add HoverAim Filter, enable it, then Save and Apply.'
            Say 'Want presets tuned to your own plays? Run this again and add the hoveraim tool.'
        }
        Show-Again
    }

    # Invoke-Uninstall tool|plugin|all ASK: ASK asks about the data; otherwise it is deleted only with -DeleteData
    function Invoke-Uninstall([string]$what, [bool]$askData) {
        $rmTool = ($what -eq 'tool' -or $what -eq 'all')
        $rmPlugin = ($what -eq 'plugin' -or $what -eq 'all')
        $changed = $false
        $pluginChanged = $false
        Say ''
        if ($rmPlugin) {
            if ($S.pluginOn -or $S.strays.Count -gt 0) {
                $was = $S.pluginOn
                Remove-Plugin
                if ($was) { Say "Plugin removed: $($S.pluginDir)" }
                $S.pluginOn = $false
                $changed = $true
                $pluginChanged = $true
            } else {
                Say "The plugin is not installed (looked in $($S.pluginDir))."
            }
        }
        if ($rmTool) {
            if ($S.toolOn) {
                Remove-Tool
                $S.toolOn = $false
                $changed = $true
                Say "hoveraim tool removed: $($S.toolPath)"
            } else {
                Say 'The hoveraim tool is not installed.'
            }
        }

        # the data question: when the tool goes (it reads the data), and when the last part goes
        $last = (-not $S.pluginOn) -and (-not $S.toolOn)
        if ($changed -and ($rmTool -or $last) -and (Test-HasData)) {
            if ($askData) {
                if (Ask "Also delete your logs, tunes and settings in $($S.data)? [y/N]" $false) { Remove-Data }
                else { Say "Kept $($S.data)" }
            } elseif ($S.deleteData) {
                Remove-Data
            } else {
                Say "Kept your logs, tunes and settings in $($S.data)"
            }
        } elseif ($S.deleteData -and (Test-HasData)) {
            Say "Kept your logs, tunes and settings in $($S.data): the hoveraim tool still uses them."
        }

        if ($last) {
            $keptBat = Join-Path $S.data 'hoveraim-setup.bat'
            $batRunning = $env:HOVERAIM_FROM_BAT -and ([IO.Path]::GetFullPath($env:HOVERAIM_FROM_BAT) -eq [IO.Path]::GetFullPath($keptBat))
            foreach ($n in 'hoveraim-setup.ps1', 'hoveraim-setup.bat', 'install.json', 'uninstall.bat') {
                if ($batRunning -and $n -eq 'hoveraim-setup.bat') { continue }   # it deletes itself when it ends
                Remove-Item -LiteralPath (Join-Path $S.data $n) -Force -ErrorAction SilentlyContinue
            }
            Clear-OldCopies $S.data
            if ((Test-Path -LiteralPath $S.data) -and @(Get-ChildItem -LiteralPath $S.data -Force).Count -eq 0) {
                Remove-Item -LiteralPath $S.data -Force
            }
            if ($changed) { Say 'HoverAim is uninstalled.' }
        } elseif ($changed) {
            $v = $S.stVersion
            if (-not $v) { $v = $S.pluginVer }
            if (-not $v) { $v = $S.toolVer }
            Write-State $v
        }
        if ($pluginChanged) { Say ''; Show-Restart }
        if ($changed -and -not $last) { Show-Again }
    }

    function Show-UninstallMenu {
        Say ''
        Say "Uninstall$ellipsis"
        $c = @('q')
        if ($S.toolOn) { Say '  1  The hoveraim tool only'; $c += '1' }
        if ($S.pluginOn) { Say '  2  The plugin only'; $c += '2' }
        if ($S.pluginOn -and $S.toolOn) { Say '  3  Both'; $c += '3' }
        Say '  q  Quit'
        $choice = Choose $c
        if ($choice -eq '1') { Invoke-Uninstall 'tool' $true }
        elseif ($choice -eq '2') { Invoke-Uninstall 'plugin' $true }
        elseif ($choice -eq '3') { Invoke-Uninstall 'all' $true }
        else { Say 'Nothing was changed.' }
    }

    function Show-Menu([bool]$online) {
        $c = @('3', 'q')
        if ($online) {
            Say '  1  Reinstall'
            $c += '1'
            if (-not $S.toolOn) { Say '  2  Add the hoveraim tool'; $c += '2' }
            elseif (-not $S.pluginOn) { Say '  2  Install the plugin'; $c += '2' }
        }
        Say "  3  Uninstall$ellipsis"
        Say '  q  Quit'
        $choice = Choose $c
        if ($choice -eq '1') { Invoke-Install ([bool]$S.pluginOn) ([bool]$S.toolOn) }
        elseif ($choice -eq '2') {
            if (-not $S.toolOn) { Invoke-Install $false $true } else { Invoke-Install $true $false }
        }
        elseif ($choice -eq '3') { Show-UninstallMenu }
        else { Say 'Nothing was changed.' }
    }

    # ------------------------------------------------------------------------------------------------ main

    if ($Help) {
        Say 'HoverAim installer. Options: -Tool, -NoTool, -Update, -Uninstall tool|plugin|all, -DeleteData,'
        Say '-Plugins PATH, -Version X.Y.Z, -Yes (or the HOVERAIM_* environment variables; see docs/install.md).'
        Say 'Run with no options to see what is installed and choose what to do.'
        return
    }

    # options: the parameter, else its environment variable
    $wantTool = $null
    if ($Tool -and $NoTool) { throw '-Tool and -NoTool can''t go together. Nothing was changed.' }
    if ($Tool) { $wantTool = $true } elseif ($NoTool) { $wantTool = $false }
    elseif ($env:HOVERAIM_TOOL -eq '1') { $wantTool = $true } elseif ($env:HOVERAIM_TOOL -eq '0') { $wantTool = $false }
    $doUpdate = ($Update -or $env:HOVERAIM_UPDATE -eq '1')
    $what = $Uninstall
    if (-not $what -and $env:HOVERAIM_UNINSTALL) { $what = $env:HOVERAIM_UNINSTALL }
    $S.deleteData = ($DeleteData -or $env:HOVERAIM_DELETE_DATA -eq '1')
    # one-shot actions: cleared, so a later run of the one-liner in the same window doesn't remove anything again
    Remove-Item Env:HOVERAIM_UNINSTALL, Env:HOVERAIM_DELETE_DATA -ErrorAction SilentlyContinue
    $S.yes = ($Yes -or $env:HOVERAIM_YES -eq '1')
    $pluginsArg = $Plugins
    if (-not $pluginsArg -and $env:HOVERAIM_PLUGINS) { $pluginsArg = $env:HOVERAIM_PLUGINS }
    $versionArg = $Version
    if (-not $versionArg -and $env:HOVERAIM_VERSION) { $versionArg = $env:HOVERAIM_VERSION }
    $versionArg = "$versionArg".Trim()
    if ($versionArg.StartsWith('v')) { $versionArg = $versionArg.Substring(1) }

    $what = "$what".Trim().ToLowerInvariant()
    if ($what -and @('tool', 'plugin', 'all') -notcontains $what) {
        throw "-Uninstall takes tool, plugin or all (not `"$what`"). Nothing was changed."
    }
    if ($what -and (($null -ne $wantTool) -or $doUpdate)) {
        throw '-Uninstall can''t go with -Tool, -NoTool or -Update. Nothing was changed.'
    }
    if ($S.deleteData -and -not $what) { throw '-DeleteData only goes with -Uninstall. Nothing was changed.' }
    if ($versionArg -and -not (Test-Version $versionArg)) { throw "Not a version: $versionArg (use e.g. 0.2.0). Nothing was changed." }

    $S.onWindows = [Environment]::OSVersion.Platform -eq [PlatformID]::Win32NT
    if ($S.onWindows) {
        $arch = $env:PROCESSOR_ARCHITECTURE
        if ($env:PROCESSOR_ARCHITEW6432) { $arch = $env:PROCESSOR_ARCHITEW6432 }   # 32-bit PowerShell on 64-bit Windows
        if ($arch -ne 'AMD64') { throw "HoverAim's installer supports 64-bit x64 Windows only (this is $arch). Nothing was changed." }
    } elseif (-not $env:HOVERAIM_BASE_URL) {
        throw 'This installer is for Windows. On Linux, use the curl line from the README. Nothing was changed.'
    }

    # GitHub needs TLS 1.2, which Windows PowerShell 5.1 does not always offer by default
    try {
        [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    } catch { }

    $la = $env:LOCALAPPDATA
    if (-not $la) { throw 'LOCALAPPDATA is not set. Nothing was changed.' }
    $S.data = Join-Path $la 'HoverAim'
    $S.toolPath = Join-Path $S.data 'hoveraim.exe'
    $S.defaultPlugins = Join-Path $la 'OpenTabletDriver\Plugins'

    Read-SavedState
    $p = $S.defaultPlugins
    if ($S.stPlugins) { $p = $S.stPlugins }
    if ($pluginsArg) { $p = $pluginsArg }
    # absolute, against PowerShell's current folder (not the process's), so install.json holds a folder later runs
    # from anywhere find again
    $p = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($p.Trim().Trim('"'))
    $p = [IO.Path]::GetFullPath($p).TrimEnd('\', '/')
    if ((Split-Path -Leaf $p) -ieq 'HoverAim') { $S.pluginDir = $p; $p = Split-Path -Parent $p }
    else { $S.pluginDir = Join-Path $p 'HoverAim' }
    $S.plugins = $p

    # where this copy runs from: the release download (iex, no file), the unzipped manual zip (the plugin next to
    # it), or the copy kept in the data folder
    $S.here = $null
    if ($self -and ((Split-Path -Leaf $self) -ieq 'hoveraim-setup.ps1')) { $S.here = Split-Path -Parent $self }
    $S.mode = 'download'
    if ($S.here -and ($S.here.TrimEnd('\', '/') -ieq $S.data.TrimEnd('\', '/'))) { $S.mode = 'kept' }
    elseif ($S.here -and (Test-Path -LiteralPath (Join-Path $S.here 'HoverAim.dll'))) { $S.mode = 'local' }
    if ($versionArg -and $S.mode -eq 'local') { $S.mode = 'download' }

    $S.base = 'https://github.com/zNyash/hoveraim/releases/download'
    if ($env:HOVERAIM_BASE_URL) { $S.base = $env:HOVERAIM_BASE_URL }
    $S.base = $S.base.TrimEnd('/')

    # who answers: the file in HOVERAIM_TTY (tests), else the console when there is one
    $S.tty = $false
    $S.ttyFile = $false
    if ($env:HOVERAIM_TTY) {
        if (Test-Path -LiteralPath $env:HOVERAIM_TTY) {
            $S.answers = @(Get-Content -LiteralPath $env:HOVERAIM_TTY -Encoding UTF8)
            $S.ai = 0
            $S.tty = $true
            $S.ttyFile = $true
        }
    } else {
        $nonInteractive = @([Environment]::GetCommandLineArgs() | Where-Object { $_ -like '-NonI*' }).Count -gt 0
        $redirected = $false
        try { $redirected = [Console]::IsInputRedirected } catch { $redirected = $true }
        $S.tty = [Environment]::UserInteractive -and (-not $nonInteractive) -and (-not $redirected)
    }

    $S.tmp = Join-Path ([IO.Path]::GetTempPath()) ('hoveraim-setup-' + [guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $S.tmp | Out-Null
    try {
        Get-State

        if ($what) {
            $S.latest = ''
            Invoke-Uninstall $what $false
            return
        }

        # the release to install: -Version, else this script's own, else (kept copy) the newest on GitHub
        $baked = '@VERSION@'
        $S.latest = ''
        if ($versionArg) { $S.latest = $versionArg }
        elseif ($S.mode -ne 'kept' -and (Test-Version $baked)) { $S.latest = $baked }
        else { Find-Latest }

        if ((-not $S.pluginOn) -and (-not $S.toolOn)) {
            if (-not $S.latest) {
                if ($doUpdate -or $wantTool -eq $true) { throw 'The newest release couldn''t be found (offline?). Nothing was changed.' }
                Say 'HoverAim is not installed, and the newest release couldn''t be found (offline?). Nothing was changed.'
                return
            }
            Say "HoverAim $($S.latest)"
            Show-Strays
            $t = $false
            if ($null -ne $wantTool) { $t = $wantTool }
            elseif ($S.tty -and -not $S.yes) {
                Say 'Install the hoveraim tool too? It reads HoverAim''s logs and tunes the filter to your own plays'
                $t = Ask '(about 70 MB). You can add it later.  [y/N]' $false
            } elseif (-not $S.tty) {
                Say 'No terminal to ask: installing the plugin only (add the hoveraim tool later by running this again).'
            }
            Invoke-Install $true $t
            return
        }

        Show-Status

        if (-not $S.latest) {
            Say 'The newest release couldn''t be found (offline?), so only uninstalling is possible now.'
            if ($doUpdate -or $wantTool -eq $true) { throw 'Can''t update without reaching GitHub. Nothing was changed.' }
            if ($S.tty -and -not $S.yes) { Show-Menu $false } else { Say 'Nothing was changed.' }
            return
        }

        # with nobody to ask (no terminal, or -Yes) the plugin is installed or updated even when it is missing;
        # -Update only updates what is there
        $unattended = (-not $S.tty) -or $S.yes
        $p = [bool]$S.pluginOn
        if ($unattended -and -not $doUpdate) { $p = $true }
        $t = [bool]$S.toolOn
        if ($wantTool -eq $true) { $t = $true }

        if (Test-UpdateAvailable) {
            if ($doUpdate -or $unattended) {
                Say "Update available: $($S.latest)."
                Invoke-Install $p $t
                return
            }
            if (Ask "Update available: $($S.latest). Update now? [Y/n]" $true) {
                Invoke-Install $p $t
                return
            }
        }

        if ($unattended -or $doUpdate -or ($null -ne $wantTool)) {
            $addPlugin = $p -and -not $S.pluginOn
            $addTool = $t -and -not $S.toolOn
            if ($addPlugin -or $addTool) { Invoke-Install $addPlugin $addTool }
            else { Say "HoverAim is up to date ($($S.latest)). Nothing was changed." }
            return
        }

        Show-Menu $true
    } finally {
        Remove-Item -LiteralPath $S.tmp -Recurse -Force -ErrorAction SilentlyContinue
    }
} $MyInvocation.MyCommand.Path
