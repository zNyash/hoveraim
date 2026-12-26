# Installing HoverAim

## Before you start

- Update [OpenTabletDriver](https://opentabletdriver.net/) to the latest 0.6.x release
  ([download](https://github.com/OpenTabletDriver/OpenTabletDriver/releases)) and let it install .NET if it asks.
  HoverAim uses the same .NET runtime. With an older one, the filters don't show up in OTD or `hoveraim tune` can't
  start its simulator.
- osu! stable. osu!lazer is not supported.
- Windows or Linux, x64.
- [tosu](https://github.com/tosuapp/tosu), so failed and quit plays count too (see
  [hoveraim record](tool.md#record)).

## One-line install

Paste one line in a terminal.

Linux:

```sh
curl -fsSL https://github.com/zNyash/hoveraim/releases/latest/download/install.sh | sh
```

Windows (in PowerShell):

```powershell
irm https://github.com/zNyash/hoveraim/releases/latest/download/install.ps1 | iex
```

It downloads the latest release for your system, checks it against the release's checksums, and runs the release's
install script. Restart OpenTabletDriver if it asks you to.

The script puts the plugin (HoverAim Filter and HoverAim Logger) in OTD's `Plugins/HoverAim` folder and installs
the `hoveraim` program:

- **Windows:** in `%LOCALAPPDATA%\HoverAim`, added to your PATH, with a **HoverAim** Start menu shortcut that opens
  the [hoveraim menu](tool.md#menu). No admin rights needed. Open a new terminal afterwards so it sees the PATH.
- **Linux:** in `~/.local/bin`, with tab completion for fish and bash. If OTD runs as a systemd user service, the
  script restarts it. If `~/.local/bin` isn't on your PATH, the script says so and shows the line to add.

Next: [first setup](../README.md#first-setup).

## Manual install

For a machine without internet, or if you'd rather not pipe a script into a shell:

1. Download `HoverAim-<version>-windows.zip` or `HoverAim-<version>-linux.zip` from the
   [Releases](https://github.com/zNyash/hoveraim/releases) page and unzip it anywhere.
2. Run the install script in the unzipped folder:
   - Windows: double-click `install.bat`.
   - Linux: `sh install.sh`
3. Restart OpenTabletDriver if the script asks you to.

Running the script again upgrades in place.

## Portable OpenTabletDriver

Give the installer the portable OTD's Plugins folder.

- One line on Linux: end it with `sh -s -- --plugins "/path/to/Plugins"` instead of `sh`.
- One line on Windows: run `$env:HOVERAIM_PLUGINS = 'D:\OTD\userdata\Plugins'` first, in the same window.
- From the zip: `install.bat "D:\OTD\userdata\Plugins"` or `sh install.sh "/path/to/Plugins"`.

The uninstall scripts take the same folder at the end.

## Installing a given version

This works for 0.1.8 and later (the releases that came with the one-line installer).

On Linux, end the line with `sh -s -- --version 0.1.8` instead of `sh`:

```sh
curl -fsSL https://github.com/zNyash/hoveraim/releases/latest/download/install.sh | sh -s -- --version 0.1.8
```

On Windows, set the version first, in the same PowerShell window:

```powershell
$env:HOVERAIM_VERSION = '0.1.8'
irm https://github.com/zNyash/hoveraim/releases/latest/download/install.ps1 | iex
```

## Updating

Run the same one-line install again. It installs the newest release over the old one and tells you which version
you went from and to. With the zip, run the new zip's install script.

## Uninstalling

- Linux: `sh ~/.local/share/hoveraim/uninstall.sh`
- Windows (PowerShell): `& "$env:LOCALAPPDATA\HoverAim\uninstall.bat"`
- From the unzipped folder: double-click `uninstall.bat`, or `sh uninstall.sh`.

It removes the plugin and the program, then asks before deleting your logs and data. For portable OTD, add its
Plugins folder at the end.

## Tab completion

With tab completion, pressing Tab after `hoveraim ` lists the commands, and after a command lists its options.

- **fish and bash (Linux):** set up by the installer. Open a new terminal.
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
