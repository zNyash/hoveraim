# Installing HoverAim

## Before you start

- Update [OpenTabletDriver](https://opentabletdriver.net/) to the latest 0.6.x release
  ([download](https://github.com/OpenTabletDriver/OpenTabletDriver/releases)) and let it install .NET if it asks.
  HoverAim uses the same .NET runtime. With an older one, the filters don't show up in OTD or `hoveraim tune` can't
  start its simulator.
- osu! stable. osu!lazer is not supported.
- Windows or Linux, x64.
- With the hoveraim tool: [tosu](https://github.com/tosuapp/tosu), so failed and quit plays count too (see
  [hoveraim record](tool.md#record)).

## What gets installed

- **The plugin**, always: one file, `HoverAim.dll`, holding HoverAim Filter and HoverAim Logger. It goes in OTD's
  `Plugins/HoverAim` folder (Windows: `%LOCALAPPDATA%\OpenTabletDriver\Plugins\HoverAim`, Linux:
  `~/.config/OpenTabletDriver/Plugins/HoverAim`), next to a `hoveraim-version.txt` that says which release it is.
- **The hoveraim tool**, if you want it (about 70 MB): it reads the Logger's recordings and tunes the filter to your
  own plays. See [the hoveraim tool](tool.md).
  - Windows: `%LOCALAPPDATA%\HoverAim\hoveraim.exe`, added to your PATH, with a **HoverAim** Start menu shortcut
    that opens the [hoveraim menu](tool.md#menu). Open a new terminal afterwards so it sees the PATH.
  - Linux: `~/.local/bin/hoveraim`, with tab completion for fish and bash. If `~/.local/bin` isn't on your PATH,
    the installer says so and shows the line to add.
- **A copy of the installer** in HoverAim's data folder, so you can update or uninstall later without the internet
  line or the zip: `~/.local/share/hoveraim/hoveraim-setup.sh` on Linux, `hoveraim-setup.ps1` with
  `hoveraim-setup.bat` in `%LOCALAPPDATA%\HoverAim` on Windows. Next to it, `install.json` remembers the Plugins
  folder you used and whether you chose the tool.

No admin rights are needed. On Linux, if OTD runs as a systemd user service, the installer restarts it after a
plugin change. On Windows it tells you when OpenTabletDriver needs a restart.

## The installer

Paste one line in a terminal.

Linux:

```sh
curl -fsSL https://github.com/zNyash/hoveraim/releases/latest/download/install.sh | sh
```

Windows (in PowerShell):

```powershell
irm https://github.com/zNyash/hoveraim/releases/latest/download/install.ps1 | iex
```

It works out what is installed, then:

- **Nothing installed yet:** it asks whether to install the hoveraim tool too. Press Enter for no (just the
  plugin), or type `y`. You can add the tool later.
- **An update is out:** it shows what you have and asks `Update now? [Y/n]`. Enter means yes. Everything you have
  is updated: an installed tool stays installed and gets updated with the plugin, and the tool is never added
  unless you ask.
- **Up to date (or you answered no):** a menu.

  ```
  Installed: plugin 0.2.0 (hoveraim tool not installed)
    1  Reinstall
    2  Add the hoveraim tool
    3  Uninstall…
    q  Quit
  ```

  `2` only shows up when something is missing: it adds the tool, or puts the plugin back if only the tool is left.
  `3` asks what to remove: the hoveraim tool only, the plugin only, or both.

Every download is checked against the release's `SHA256SUMS.txt` before anything on your machine changes. If a
check fails, nothing is changed.

If the installer finds another HoverAim copy in a different folder under OTD's Plugins folder (for example
`Plugins/HoverAim-0.1.9` from OTD's Plugin Manager), it says so and removes it, because OTD would load the filter
twice. An install from 0.1.9 or older (two DLLs, `HoverAim.Plugin.dll` and `HoverAim.Core.dll`) is replaced by the
single `HoverAim.dll`.

Next: [first setup](../README.md#first-setup).

## Updating

Run the same line again and answer yes. Or, without the internet line: `sh ~/.local/share/hoveraim/hoveraim-setup.sh`
on Linux, `& "$env:LOCALAPPDATA\HoverAim\hoveraim-setup.bat"` in PowerShell on Windows. That kept copy asks GitHub
for the newest release. When it can't reach GitHub, it only offers to uninstall.

## Uninstalling

Run the installer (the same line, or the kept copy above) and choose `3  Uninstall…`, then:

- **The hoveraim tool only:** removes the program (Windows: also its PATH entry and Start menu shortcut; Linux: its
  tab completion). The plugin stays.
- **The plugin only:** removes OTD's `Plugins/HoverAim` folder. The tool stays.
- **Both.**

When the tool goes, or the last part goes, it asks
`Also delete your logs, tunes and settings in <data folder>? [y/N]`. Enter keeps them. When everything is removed,
the kept installer copy and `install.json` go too, even if you keep your data.

## Without questions: options

Every question can be answered up front, for scripts or when there's no terminal. With no terminal and no options
the installer asks nothing: it installs or updates the plugin, keeps and updates an installed tool, and never
removes anything.

| Linux             | Windows (parameter) | Windows (environment variable)    | What it does                                         |
| ----------------- | ------------------- | --------------------------------- | ---------------------------------------------------- |
| `--tool`          | `-Tool`             | `HOVERAIM_TOOL=1`                 | install the hoveraim tool too, without asking        |
| `--no-tool`       | `-NoTool`           | `HOVERAIM_TOOL=0`                 | don't install the tool, without asking               |
| `--update`        | `-Update`           | `HOVERAIM_UPDATE=1`               | update what's installed, without asking              |
| `--uninstall X`   | `-Uninstall X`      | `HOVERAIM_UNINSTALL=X`            | remove `tool`, `plugin` or `all`, without asking     |
| `--delete-data`   | `-DeleteData`       | `HOVERAIM_DELETE_DATA=1`          | with uninstall: delete your logs, tunes and settings |
| `--plugins PATH`  | `-Plugins PATH`     | `HOVERAIM_PLUGINS=PATH`           | portable OTD's Plugins folder (remembered)           |
| `--version X.Y.Z` | `-Version X.Y.Z`    | `HOVERAIM_VERSION=X.Y.Z`          | install that release instead of the newest           |
| `--yes`           | `-Yes`              | `HOVERAIM_YES=1`                  | take the default answer of every question            |

On Linux, options go after `sh -s --`:

```sh
curl -fsSL https://github.com/zNyash/hoveraim/releases/latest/download/install.sh | sh -s -- --tool
```

On Windows, `irm … | iex` can't take parameters. Set the environment variable first, in the same PowerShell window:

```powershell
$env:HOVERAIM_TOOL = '1'
irm https://github.com/zNyash/hoveraim/releases/latest/download/install.ps1 | iex
```

or run the downloaded script as a script block, which takes the parameters:

```powershell
& ([scriptblock]::Create((irm https://github.com/zNyash/hoveraim/releases/latest/download/install.ps1))) -Tool
```

`HOVERAIM_UNINSTALL` and `HOVERAIM_DELETE_DATA` are cleared after one run, so running the line again later in the
same window doesn't remove anything again. The kept copy and the zip's `install.bat` take the parameters directly:
`& "$env:LOCALAPPDATA\HoverAim\hoveraim-setup.bat" -Uninstall tool`.

## Portable OpenTabletDriver

Give the installer the portable OTD's Plugins folder once. Later runs find it again through `install.json`.

- Linux: `curl -fsSL https://github.com/zNyash/hoveraim/releases/latest/download/install.sh | sh -s -- --plugins "/path/to/Plugins"`
- Windows: run `$env:HOVERAIM_PLUGINS = 'D:\OTD\userdata\Plugins'` first, in the same window, then the install line.
- From the zip: `install.bat -Plugins "D:\OTD\userdata\Plugins"` or `sh install.sh --plugins "/path/to/Plugins"`.

## Installing a given version

Use `--version` (Linux) or `HOVERAIM_VERSION` (Windows):

```sh
curl -fsSL https://github.com/zNyash/hoveraim/releases/latest/download/install.sh | sh -s -- --version 0.2.0
```

```powershell
$env:HOVERAIM_VERSION = '0.2.0'
irm https://github.com/zNyash/hoveraim/releases/latest/download/install.ps1 | iex
```

This works for the releases that came with this installer (the ones after 0.1.9). Older releases have no
`HoverAim.zip`, so the installer stops before changing anything.

## Manual install

For a machine without internet, or if you'd rather not pipe a script into a shell:

1. Download `HoverAim-<version>-windows.zip` or `HoverAim-<version>-linux.zip` from the
   [Releases](https://github.com/zNyash/hoveraim/releases) page and unzip it anywhere. It holds `HoverAim.dll`,
   the hoveraim tool and the installer.
2. Run the installer in the unzipped folder. It installs the files next to it, with no download:
   - Windows: double-click `install.bat`. (It runs `hoveraim-setup.ps1` for that one run without PowerShell's
     execution policy, which otherwise blocks double-clicked scripts.)
   - Linux: `sh install.sh`
3. It asks the same questions as the one-line installer and takes the same options.

## Just the plugin file

`HoverAim.zip` on the [Releases](https://github.com/zNyash/hoveraim/releases) page is the plugin alone:
`HoverAim.dll` and an `INSTALL.txt`. To install it by hand, close OTD, put `HoverAim.dll` in the `Plugins/HoverAim`
folder above (create it), and start OTD. If that folder still holds `HoverAim.Plugin.dll` or `HoverAim.Core.dll`
from an older version, delete them: OTD would load the filter twice.

You can also drag `HoverAim.zip` into OTD's Plugin Manager window, and it installs the plugin for you. That only
installs the plugin, not the hoveraim tool, so use the installer if you want the tool too.

## Tab completion

With tab completion, pressing Tab after `hoveraim ` lists the commands, and after a command lists its options.

- **fish and bash (Linux):** set up by the installer with the tool. Open a new terminal.
- **zsh:** add this line to `~/.zshrc`:

  ```sh
  eval "$(hoveraim completion zsh)"
  ```

- **PowerShell:** add this line to your profile (open it with `notepad $PROFILE`):

  ```powershell
  hoveraim completion powershell | Out-String | Invoke-Expression
  ```

To set up fish or bash yourself, `hoveraim completion fish > ~/.config/fish/completions/hoveraim.fish` works too.
See [hoveraim completion](tool.md#completion).
