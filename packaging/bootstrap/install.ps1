# HoverAim one-line installer for Windows. Installs or upgrades HoverAim, in PowerShell:
#   irm https://github.com/zNyash/hoveraim/releases/latest/download/install.ps1 | iex
# Options, as environment variables set before that line:
#   $env:HOVERAIM_VERSION = '0.1.7'                  a given release instead of this script's own
#   $env:HOVERAIM_PLUGINS = 'D:\OTD\userdata\Plugins' portable OpenTabletDriver: its Plugins folder
# Downloads the release's Windows zip, checks it against the release's SHA256SUMS.txt, unzips it to a temp folder and
# runs the zip's own install.bat. Everything sits in one script block run on the last lines, so a download cut off
# part-way fails to parse and runs nothing. It never calls exit: under iex that would close the PowerShell window.
# Keep this file ASCII: Windows PowerShell 5.1 may decode a download without a charset as Latin-1.

& {
    $ErrorActionPreference = 'Stop'
    $ProgressPreference = 'SilentlyContinue'   # Windows PowerShell 5.1 downloads far slower with a progress bar

    $version = '@VERSION@'
    if ($env:HOVERAIM_VERSION) { $version = $env:HOVERAIM_VERSION.Trim() }
    if ($version.StartsWith('v')) { $version = $version.Substring(1) }
    if ($version -notmatch '^[0-9][0-9A-Za-z.-]*$') {
        throw "No usable version ($version). Set `$env:HOVERAIM_VERSION to a version like 0.1.7."
    }
    $plugins = $env:HOVERAIM_PLUGINS

    $onWindows = [Environment]::OSVersion.Platform -eq [PlatformID]::Win32NT
    $base = 'https://github.com/zNyash/hoveraim/releases/download'
    if ($env:HOVERAIM_BASE_URL) { $base = $env:HOVERAIM_BASE_URL }
    $base = $base.TrimEnd('/')
    if ($onWindows) {
        $arch = $env:PROCESSOR_ARCHITECTURE
        if ($env:PROCESSOR_ARCHITEW6432) { $arch = $env:PROCESSOR_ARCHITEW6432 }   # 32-bit PowerShell on 64-bit Windows
        if ($arch -ne 'AMD64') {
            throw "HoverAim's installer supports 64-bit x64 Windows only (this is $arch). Nothing was changed."
        }
    } elseif (-not $env:HOVERAIM_BASE_URL) {
        throw 'This installer is for Windows. On Linux, use the curl line from the README. Nothing was changed.'
    }

    # GitHub needs TLS 1.2, which Windows PowerShell 5.1 does not always offer by default
    try {
        [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    } catch { }

    $zip = "HoverAim-$version-windows.zip"
    $tmp = Join-Path ([IO.Path]::GetTempPath()) ('hoveraim-install-' + [guid]::NewGuid().ToString('N'))
    $hadNoPause = Test-Path Env:HOVERAIM_NO_PAUSE
    $oldNoPause = $env:HOVERAIM_NO_PAUSE
    try {
        New-Item -ItemType Directory -Path $tmp | Out-Null
        $zipFile = Join-Path $tmp $zip
        $sumsFile = Join-Path $tmp 'SHA256SUMS.txt'
        Write-Host "Downloading HoverAim $version ..."
        try {
            Invoke-WebRequest -UseBasicParsing -Uri "$base/v$version/$zip" -OutFile $zipFile
            Invoke-WebRequest -UseBasicParsing -Uri "$base/v$version/SHA256SUMS.txt" -OutFile $sumsFile
        } catch {
            throw "Could not download HoverAim $version from $base/v$version/ ($($_.Exception.Message)). Check the version and your connection."
        }

        $want = $null
        foreach ($line in [IO.File]::ReadAllLines($sumsFile)) {
            $parts = $line.Trim() -split '\s+', 2
            if ($parts.Count -eq 2 -and $parts[1].TrimStart('*') -eq $zip) { $want = $parts[0] }
        }
        if (-not $want) {
            throw "SHA256SUMS.txt has no line for $zip, so the download can't be checked. Nothing was installed."
        }
        $got = (Get-FileHash -LiteralPath $zipFile -Algorithm SHA256).Hash
        if ($got -ne $want) {   # -ne on strings ignores case
            throw "$zip does not match its published checksum. Nothing was installed."
        }

        $unz = Join-Path $tmp 'zip'
        Expand-Archive -LiteralPath $zipFile -DestinationPath $unz -Force
        $bat = Join-Path $unz 'install.bat'
        if (-not (Test-Path -LiteralPath $bat)) { throw "$zip has no install.bat. Nothing was installed." }

        if (-not $onWindows) {
            # test runs on Linux or macOS: everything up to here is checked; install.bat needs Windows
            Write-Host "Checked and unpacked. Would run: $bat"
            return
        }

        # the version installed now, if any; an old or broken hoveraim just counts as "none"
        $old = ''
        $exe = Join-Path $env:LOCALAPPDATA 'HoverAim\hoveraim.exe'
        if (-not (Test-Path -LiteralPath $exe)) {
            $cmd = Get-Command hoveraim -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
            if ($cmd) { $exe = $cmd.Path } else { $exe = $null }
        }
        if ($exe) {
            try {
                $ErrorActionPreference = 'Continue'
                $out = @($null | & $exe --version 2>$null) | Where-Object { "$_".Trim() } | Select-Object -Last 1
                $word = ("$out".Trim() -split '\s+')[-1]
                if ($word -match '^[0-9]+\.[0-9]') { $old = $word }
            } catch {
                $old = ''
            } finally {
                $ErrorActionPreference = 'Stop'
            }
        }

        Write-Host ''
        $env:HOVERAIM_NO_PAUSE = '1'
        if ($plugins) { & $bat $plugins } else { & $bat }
        if ($LASTEXITCODE -ne 0) { throw "install.bat failed with exit code $LASTEXITCODE." }

        Write-Host ''
        if (-not $old) { Write-Host "HoverAim $version installed." }
        elseif ($old -eq $version) { Write-Host "HoverAim $version reinstalled." }
        else { Write-Host ("HoverAim $old " + [char]0x2192 + " $version") }
        Write-Host 'Update later: run the same line again.'
        if ($plugins) {
            Write-Host "Uninstall:    & `"`$env:LOCALAPPDATA\HoverAim\uninstall.bat`" `"$plugins`""
        } else {
            Write-Host 'Uninstall:    & "$env:LOCALAPPDATA\HoverAim\uninstall.bat"'
        }
    } finally {
        if ($hadNoPause) { $env:HOVERAIM_NO_PAUSE = $oldNoPause } else { Remove-Item Env:HOVERAIM_NO_PAUSE -ErrorAction SilentlyContinue }
        Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue
    }
}
