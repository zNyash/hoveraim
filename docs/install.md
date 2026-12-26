# Installing HoverAim

## Before you start

- Update [OpenTabletDriver](https://opentabletdriver.net/) to the latest 0.6.x version first
  ([download](https://github.com/OpenTabletDriver/OpenTabletDriver/releases)), and let it install .NET if it asks.
  HoverAim uses the same .NET. If yours is older, the filters won't show up in OTD, or `hoveraim tune` won't start.
- You'll need osu! stable. osu!lazer isn't supported yet.
- Windows or Linux, 64-bit.
- If you're going to use the hoveraim tool, get [tosu](https://github.com/tosuapp/tosu) too, so your failed and quit
  plays count as well (see [hoveraim record](tool.md#record)).

## What gets installed

- **The plugin**, always. It's one file, `HoverAim.dll`, with both HoverAim Filter and HoverAim Logger in it. It goes
  in OTD's `Plugins/HoverAim` folder (Windows: `%LOCALAPPDATA%\OpenTabletDriver\Plugins\HoverAim`, Linux:
  `~/.config/OpenTabletDriver/Plugins/HoverAim`). Next to it go two small files: `hoveraim-version.txt`, so the
  installer knows which version you have, and `metadata.json`, which is what OTD's Plugin Manager shows about it
  (who made it, the version, the links).
- **The hoveraim tool**, only if you want it. It's about 70 MB. It reads the Logger's recordings and tunes the
  filter to your own plays. See [the hoveraim tool](tool.md).
  - Windows: it goes in `%LOCALAPPDATA%\HoverAim\hoveraim.exe`, gets added to your PATH, and you get a **HoverAim**
    shortcut in the Start menu that opens the [hoveraim menu](tool.md#menu). Open a new terminal after installing,
    so it sees the new PATH.
  - Linux: it goes in `~/.local/bin/hoveraim`, with tab completion for fish and bash. If `~/.local/bin` isn't on
    your PATH, the installer tells you and shows you the line to add.
- **A copy of the installer itself**, in HoverAim's data folder, so you can update or uninstall later without the
  internet line or the zip. That's `~/.local/share/hoveraim/hoveraim-setup.sh` on Linux, and `hoveraim-setup.ps1`
  with `hoveraim-setup.bat` in `%LOCALAPPDATA%\HoverAim` on Windows. Next to it there's `install.json`, which
  remembers which Plugins folder you used and if you picked the tool.

You don't need admin rights for any of this. On Linux, if OTD runs as a systemd user service, the installer
restarts it for you after changing the plugin. On Windows it just tells you when you need to restart OTD.

## The installer

Just paste one line in a terminal.

Linux:

```sh
curl -fsSL https://github.com/zNyash/hoveraim/releases/latest/download/install.sh | sh
```

Windows (in PowerShell):

```powershell
irm https://github.com/zNyash/hoveraim/releases/latest/download/install.ps1 | iex
```

It checks what you already have, and then:

- **Nothing installed yet:** it asks if you want the hoveraim tool too. Press Enter for no (just the plugin), or
  type `y`. You can always add the tool later.
- **There's an update:** it shows what you have and asks `Update now? [Y/n]`. Enter means yes. It updates
  everything you have, so if you have the tool, the tool gets updated too. It never adds the tool on its own though,
  only if you ask.
- **Already up to date (or you said no):** you get a menu.

  ```
  Installed: plugin 0.2.0 (hoveraim tool not installed)
    1  Reinstall
    2  Add the hoveraim tool
    3  Uninstall…
    q  Quit
  ```

  `2` only shows up when something's missing. It adds the tool, or puts the plugin back if only the tool is left.
  `3` asks what you want to remove: just the tool, just the plugin, or both.

Every download gets checked against the release's `SHA256SUMS.txt` before anything on your PC changes. If the check
fails, nothing changes at all.

If it finds another HoverAim copy in some other folder inside OTD's Plugins folder (like `Plugins/HoverAim-0.1.9`
from OTD's Plugin Manager), it tells you and removes it, because otherwise OTD would load the filter twice. And if
you had 0.1.9 or older (those had two files, `HoverAim.Plugin.dll` and `HoverAim.Core.dll`), it swaps them for the
new single `HoverAim.dll`.

Next up: [first setup](../README.md#first-setup).

## Updating

Run the same line again and say yes. Or, without the internet line, run the copy it keeps:
`sh ~/.local/share/hoveraim/hoveraim-setup.sh` on Linux, or `& "$env:LOCALAPPDATA\HoverAim\hoveraim-setup.bat"` in
PowerShell on Windows. That copy asks GitHub for the newest version. If it can't reach GitHub, it only lets you
uninstall.

## Uninstalling

Run the installer again (the same line, or the kept copy above) and pick `3  Uninstall…`. Then:

- **Just the hoveraim tool:** removes the program. On Windows also its PATH entry and Start menu shortcut, on
  Linux its tab completion. The plugin stays.
- **Just the plugin:** removes OTD's `Plugins/HoverAim` folder. The tool stays.
- **Both.**

When you remove the tool, or the last thing you had, it asks
`Also delete your logs, tunes and settings in <data folder>? [y/N]`. Enter keeps them. When you remove everything,
the kept installer copy and `install.json` go too, even if you keep your data.

## Skipping the questions: options

You can answer every question up front, which is handy for scripts, or when there's no terminal to ask. If there's
no terminal and you don't give any options, it doesn't ask anything: it installs or updates the plugin, keeps and
updates the tool if you have it, and never removes anything.

| Linux             | Windows (parameter) | Windows (environment variable)    | What it does                                       |
| ----------------- | ------------------- | --------------------------------- | -------------------------------------------------- |
| `--tool`          | `-Tool`             | `HOVERAIM_TOOL=1`                 | install the hoveraim tool too, no question         |
| `--no-tool`       | `-NoTool`           | `HOVERAIM_TOOL=0`                 | don't install the tool, no question                |
| `--update`        | `-Update`           | `HOVERAIM_UPDATE=1`               | update what you have, no question                  |
| `--uninstall X`   | `-Uninstall X`      | `HOVERAIM_UNINSTALL=X`            | remove `tool`, `plugin` or `all`, no question      |
| `--delete-data`   | `-DeleteData`       | `HOVERAIM_DELETE_DATA=1`          | with uninstall: also delete logs, tunes, settings  |
| `--plugins PATH`  | `-Plugins PATH`     | `HOVERAIM_PLUGINS=PATH`           | portable OTD's Plugins folder (it remembers it)    |
| `--version X.Y.Z` | `-Version X.Y.Z`    | `HOVERAIM_VERSION=X.Y.Z`          | install that version instead of the newest         |
| `--yes`           | `-Yes`              | `HOVERAIM_YES=1`                  | go with the default answer for every question      |

On Linux, the options go after `sh -s --`:

```sh
curl -fsSL https://github.com/zNyash/hoveraim/releases/latest/download/install.sh | sh -s -- --tool
```

On Windows, `irm … | iex` can't take parameters, so set the environment variable first, in the same PowerShell
window:

```powershell
$env:HOVERAIM_TOOL = '1'
irm https://github.com/zNyash/hoveraim/releases/latest/download/install.ps1 | iex
```

Or run it as a script block, which does take the parameters:

```powershell
& ([scriptblock]::Create((irm https://github.com/zNyash/hoveraim/releases/latest/download/install.ps1))) -Tool
```

`HOVERAIM_UNINSTALL` and `HOVERAIM_DELETE_DATA` get cleared after one run, so if you run the line again later in
the same window, it won't remove anything again by accident. The kept copy and the zip's `install.bat` take the
parameters directly, like `& "$env:LOCALAPPDATA\HoverAim\hoveraim-setup.bat" -Uninstall tool`.

## Portable OpenTabletDriver

Give the installer your portable OTD's Plugins folder once. After that it remembers it (in `install.json`), so you
don't need to give it again.

- Linux: `curl -fsSL https://github.com/zNyash/hoveraim/releases/latest/download/install.sh | sh -s -- --plugins "/path/to/Plugins"`
- Windows: first run `$env:HOVERAIM_PLUGINS = 'D:\OTD\userdata\Plugins'`, in the same window, then the install line.
- From the zip: `install.bat -Plugins "D:\OTD\userdata\Plugins"` or `sh install.sh --plugins "/path/to/Plugins"`.

## Installing a specific version

Use `--version` (Linux) or `HOVERAIM_VERSION` (Windows):

```sh
curl -fsSL https://github.com/zNyash/hoveraim/releases/latest/download/install.sh | sh -s -- --version 0.2.0
```

```powershell
$env:HOVERAIM_VERSION = '0.2.0'
irm https://github.com/zNyash/hoveraim/releases/latest/download/install.ps1 | iex
```

This only works for versions that came with this installer (the ones after 0.1.9). Older ones don't have
`HoverAim.zip`, so the installer stops before changing anything.

## Installing by hand from the zip

If the PC has no internet, or you just don't like piping a script into a shell:

1. Download `HoverAim-<version>-windows.zip` or `HoverAim-<version>-linux.zip` from the
   [Releases](https://github.com/zNyash/hoveraim/releases) page and unzip it anywhere. It has `HoverAim.dll`, the
   hoveraim tool and the installer in it.
2. Run the installer that's in the unzipped folder. It installs the files right next to it, nothing gets downloaded:
   - Windows: double-click `install.bat`. (It runs `hoveraim-setup.ps1` for you. Windows blocks double-clicking
     PowerShell scripts by default, that's why there's a `.bat`.)
   - Linux: `sh install.sh`
3. It asks the same questions as the one-line installer, and takes the same options.

## Just the plugin

`HoverAim.zip` on the [Releases](https://github.com/zNyash/hoveraim/releases) page is only the plugin. The easiest
way to use it is to drag it into OTD's Plugin Manager window, and OTD installs it for you. That's only the plugin
though, not the hoveraim tool, so use the installer if you want the tool too.

You can also do it fully by hand: close OTD, put `HoverAim.dll` in the `Plugins/HoverAim` folder from above (make
the folder if it's not there), and start OTD again. If that folder still has `HoverAim.Plugin.dll` or
`HoverAim.Core.dll` from an older version, delete them, or OTD loads the filter twice.

## Tab completion

With tab completion, pressing Tab after `hoveraim ` shows you the commands, and after a command it shows its
options.

- **fish and bash (Linux):** the installer sets it up when you install the tool. Just open a new terminal.
- **zsh:** add this line to `~/.zshrc`:

  ```sh
  eval "$(hoveraim completion zsh)"
  ```

- **PowerShell:** add this line to your profile (open it with `notepad $PROFILE`):

  ```powershell
  hoveraim completion powershell | Out-String | Invoke-Expression
  ```

If you want to set up fish or bash yourself, `hoveraim completion fish > ~/.config/fish/completions/hoveraim.fish`
works too. See [hoveraim completion](tool.md#completion).
