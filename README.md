# HoverAim

An OpenTabletDriver filter for osu! stable that is tuned from your own play.

It records your pen while you play, lines the recording up with your replays, and tests the filter on your own
movement. Then it suggests three presets: responsive, balanced and stable. You type one into OTD and play.
As you keep playing, `hoveraim tune` tunes it again and `hoveraim progress` shows how your aim changes.

## What it is not

It's not an aim assist. The filter only smooths your own pen movement. It never reads the game, doesn't know where
circles are, and never moves the cursor toward anything. All the analysis happens after you play, from the raw
tablet input the Logger recorded.

## Requirements

- The latest [OpenTabletDriver](https://opentabletdriver.net/) 0.6.x. Update OTD before installing HoverAim. The
  OTD installer sets up the .NET runtime HoverAim also uses, and with an older one `hoveraim tune` can't start its
  simulator or the filters don't show up in OTD.
- osu! stable. osu!lazer is not supported.
- Windows or Linux, x64.
- [tosu](https://github.com/tosuapp/tosu), so failed and quit plays count too (see First setup).

## Install

First update OpenTabletDriver to the latest 0.6.x release if you haven't already
([download](https://github.com/OpenTabletDriver/OpenTabletDriver/releases)) and let it install .NET if it asks.
Then paste one line in a terminal.

Linux:

```sh
curl -fsSL https://github.com/zNyash/hoveraim/releases/latest/download/install.sh | sh
```

Windows (in PowerShell):

```powershell
irm https://github.com/zNyash/hoveraim/releases/latest/download/install.ps1 | iex
```

It downloads the latest release for your system, checks it against the release's checksums, and runs the release's
install script. Running the same line again updates HoverAim to the newest release. Restart OpenTabletDriver if it
asks you to.

The script puts the plugin in OTD's `Plugins/HoverAim` folder and installs the `hoveraim` program:

- **Windows:** in `%LOCALAPPDATA%\HoverAim`, added to your PATH, with a **HoverAim** Start menu shortcut that
  opens the hoveraim menu.
- **Linux:** in `~/.local/bin`. If OTD runs as a systemd user service, the script restarts it.

Options:

- A given release instead of the latest. On Linux, end the line with `sh -s -- --version 0.1.8` instead of `sh`:

  ```sh
  curl -fsSL https://github.com/zNyash/hoveraim/releases/latest/download/install.sh | sh -s -- --version 0.1.8
  ```

  On Windows, run `$env:HOVERAIM_VERSION = '0.1.8'` first, in the same window.
  This works for 0.1.8 and later (releases that came with the one-line installer).
- Portable OTD: give its Plugins folder. On Linux, end the line with `sh -s -- --plugins "/path/to/Plugins"`. On
  Windows, run `$env:HOVERAIM_PLUGINS = 'D:\OTD\userdata\Plugins'` first.

To remove HoverAim:

- Linux: `sh ~/.local/share/hoveraim/uninstall.sh`
- Windows (PowerShell): `& "$env:LOCALAPPDATA\HoverAim\uninstall.bat"`

It asks before deleting your logs. For portable OTD, add its Plugins folder at the end.

### Manual install

For a machine without internet, or if you'd rather not pipe a script into a shell:

1. Download `HoverAim-<version>-windows.zip` or `HoverAim-<version>-linux.zip` from the
   [Releases](../../releases) page and unzip it anywhere.
2. Run the install script in the unzipped folder:
   - Windows: double-click `install.bat`.
   - Linux: `sh install.sh`
3. Restart OpenTabletDriver if the script asks you to.

Running the script again upgrades in place. `uninstall.bat` or `sh uninstall.sh` in the same folder removes
HoverAim.

## First setup

1. **Turn on only the Logger.** In OTD, go to Filters, add **HoverAim Logger**, enable it, then Save and Apply.
   Leave **HoverAim Filter** off for now, since there's nothing to tune it from yet. The Logger records your pen
   only while osu! is running.
2. **Have tosu running while you play.** osu! only saves a replay when you finish a map, so failed plays and plays
   you quit halfway would be missed. `hoveraim record` catches them through
   [tosu](https://github.com/tosuapp/tosu). Install tosu, or use the one osu-winello starts with osu!. Then keep this
   running while you play:

   ```
   hoveraim record
   ```

   It starts tosu if none is running, and stops it afterwards if it started it.
3. **Run `hoveraim doctor` before you play.** It checks OTD, the plugin, the Logger, your osu! folder, tosu and
   your logs. Anything marked ✗ comes with what to do.
4. **Play** as you normally would. More plays give better presets.
5. **Run `hoveraim tune`.** It prints three presets: **responsive** (least lag), **balanced** and **stable**
   (steadiest). Each one also keeps the start of a jump from lagging more than
   4, 7 or 10 ms, so jumps don't feel heavy to start. Braking weight and Stream steadiness stay on only when they
   clearly help on your plays; the notes under the table say why. `--no-braking`, `--no-stream-steadiness` and
   `--preset balanced` change what it tunes (`hoveraim tune -h` lists them).
6. **Turn on HoverAim Filter.** In OTD, add HoverAim Filter, enable it and Save. Then `hoveraim apply balanced`
   puts that preset's four values (Shake smoothing, Speed release, Braking weight, Stream steadiness) into OTD for
   you, after backing up its settings; `hoveraim apply --undo` steps back. Keep the Logger on, so later tunes learn
   from your new plays.

On Windows you can also open **HoverAim** from the Start menu, which shows a numbered menu with the same commands.

## Disk use

Each log is about 2 MB, so 100 logs take roughly 200 MB. The plugin keeps it around there by itself:

- It deletes logs that `tune`, `report` or `progress` checked and found no play in.
- It keeps at most 100 logs, deleting the oldest first. To change that, set `"max_logs"` in `settings.json` in
  your HoverAim folder (see Where files go, in the FAQ).

To free space yourself, `hoveraim clean` deletes the unused logs and `hoveraim clean --all` deletes every log. Both
show how many files and MB first, and ask. `hoveraim doctor` shows how much space your logs use.

Cleaning doesn't remove plays from your progress history. Once `progress` has measured a play, it stays there
after its log is deleted. `tune` does lose it, because it needs the pen data.

The `logs/old/` folder is never cleaned and doesn't count toward the limit. If you're upgrading with more than 100
logs, run `hoveraim progress` once first: the plugin trims to 100 the first time OTD loads it, and this keeps every
play's results. To keep the log files themselves, move them into `logs/old/`.

## What each field does

### Shake smoothing (Hz)

How heavy the cursor feels when you're barely moving. Lower is heavier and steadier but adds lag. Higher is lighter
and closer to raw. Movement that wobbles faster than this many times per second gets smoothed out.

![Shake smoothing: a shaky pen held still, raw and smoothed](docs/img/shake-smoothing.svg)

### Speed release

How quickly smoothing gets out of the way as you speed up. Higher makes fast movement freer, lower makes it
heavier.

The smoothing cutoff is `Shake smoothing + Speed release × pen speed (mm/s)`. With 6 Hz and 0.2:

| You're doing        | Pen speed | Cutoff | Cursor behind your pen by about |
| ------------------- | --------- | ------ | ------------------------------- |
| Holding on a circle | 5 mm/s    | 7 Hz   | 23 ms                           |
| A slow slider       | 40 mm/s   | 14 Hz  | 11 ms                           |
| A stream            | 120 mm/s  | 30 Hz  | 5 ms                            |
| A jump              | 250 mm/s  | 56 Hz  | 3 ms                            |

![Speed release: the cutoff rises with pen speed](docs/img/speed-release.svg)

- **Too low:** fast moves feel heavy or floaty, and you land behind the circle on jumps.
- **Too high:** slow sliders and small moves feel as shaky as raw.

### Braking weight

Extra weight while you slow down at the end of a jump, meant to keep the cursor from sliding past the circle. It
adds a little lag as you land. If you don't overshoot circles, leave it at 0. 0 is off.

![Braking weight: landing with and without braking](docs/img/braking.svg)

### Stream steadiness

Extra sideways stability when your pen moves like it does in streams: quick back-and-forth, or steady even-speed
motion. Positions along your movement are kept, so rhythm and spacing don't change. 0 is off.

![Stream steadiness: sideways wobble smoothed, along the stream kept](docs/img/stream-steadiness.svg)

### Prediction and Prediction (ms)

Looks a few milliseconds ahead along your own movement to hide the lag smoothing adds. Off by default. Prediction
(ms) sets how far ahead, from 0 to 10 ms. Too much makes the cursor run past where you stop.

![Prediction: lag with and without prediction](docs/img/prediction.svg)

### Log filtered output

Also writes what the filter sent to the cursor into the log, so hoveraim can compare it with your raw pen. Leave it
on.

### Frequency

How many times per second the filter sends a cursor position (OTD's own setting). 1000 Hz is a good value.

## Presets and progress

- `hoveraim presets` prints the latest tune's presets again. `hoveraim presets --all` lists every tune you've saved.
- `hoveraim report` writes the report again from your logs, keeping the latest tune's presets.
- `hoveraim progress` writes `progress.html`, showing how your raw hand and your results changed day by day.
- Started from the menu, `tune`, `report` and `progress` open their report in your browser.
- The old command names `fit` and `analyze` still work.

## Tab completion

On Linux the installer sets it up for fish and bash. For zsh, add to `~/.zshrc`:

```
eval "$(hoveraim completion zsh)"
```

For PowerShell, add to your profile (`notepad $PROFILE`):

```
hoveraim completion powershell | Out-String | Invoke-Expression
```

## FAQ

**Something doesn't work.** Run `hoveraim doctor`. Each ✗ line says what to do.

**Does the Logger read osu!'s memory?** No. Every 2 seconds it checks whether a process named `osu!` is running,
by name only, the way Task Manager lists it. It never opens osu!'s process or reads its memory. tosu, which
`hoveraim record` uses, is a separate program you choose to run.

**Is it allowed?** It only smooths your own input, like other OTD smoothing filters, and reads nothing from the
game. Check your own community's rules.

**Does it work with osu!lazer?** No, only osu! stable.

**"No synced plays yet".** hoveraim lists what it found and gives the most likely reason on the `Why:` line.

- _No pen logs:_ turn on HoverAim Logger in OTD, Save and Apply, and keep OTD running while you play.
- _None of the plays happened while a pen log was being written:_ OTD or the Logger was off, or the PC clock is
  wrong.
- _The cursor paths didn't line up:_ hoveraim reads osu!'s resolution from `osu!.<your name>.cfg` in your osu!
  folder (`hoveraim doctor` shows it). Check that it's the resolution you played at, and that you didn't change the
  tablet area in OTD between playing and running hoveraim.

**osu! not found.** Run `hoveraim set-osu` and pick the folder with `osu!.db` in it, or pass it for one run with
`--osu "<folder>"`. hoveraim looks on its own in `%LOCALAPPDATA%\osu!` and the registry on Windows, and in common
Wine, Lutris and Bottles folders on Linux.

**Recording without a terminal open (Linux).** Run `hoveraim record` as a systemd user service. Save this as
`~/.config/systemd/user/hoveraim-record.service`, then run `systemctl --user enable --now hoveraim-record`:

```
[Service]
ExecStart=%h/.local/bin/hoveraim record
Restart=on-failure

[Install]
WantedBy=default.target
```

**Where tosu is looked for.** `--tosu PATH` first, then the `HOVERAIM_TOSU` variable, then `tosu` on PATH, then
`/opt/tosu/tosu` (Linux) or `%LOCALAPPDATA%\tosu\tosu.exe` (Windows). A tosu that's already running, such as
osu-winello's, works too. `--no-tosu` only records and never starts tosu.

**Portable OTD.** Give the installer its Plugins folder: see the options under Install. With the zip, run
`install.bat "D:\OTD\userdata\Plugins"` or `sh install.sh "/path/to/Plugins"`. The same works for the uninstall
script.

**Windows says "Windows protected your PC".** That's SmartScreen, because the program isn't signed. Click "More info", then
"Run anyway".

**Tuning slows my PC down.** `tune`, `report` and `progress` use several worker processes at low priority. The
default is `--threads half`. `--threads quarter` leaves more room if you play while it runs, `full` is fastest, and
a number picks an exact count.

**Where files go.**

|                                      | Windows                            | Linux                                                     |
| ------------------------------------ | ---------------------------------- | --------------------------------------------------------- |
| Logs, fits, reports, `settings.json` | `%LOCALAPPDATA%\HoverAim\`         | `~/.local/share/hoveraim/` (or `$XDG_DATA_HOME/hoveraim`) |
| OTD settings and plugins             | `%LOCALAPPDATA%\OpenTabletDriver\` | `~/.config/OpenTabletDriver/`                             |

**The filters don't show up in OTD.** Check that both DLLs are in `Plugins/HoverAim`, then restart OTD completely.

**"HoverAim needs the .NET 8 runtime".** Update OpenTabletDriver to the latest 0.6.x release first: its installer
asks for the .NET runtime it needs, which is the one HoverAim uses too. If the message stays, install the .NET 8
runtime from Microsoft.

## Building from source

You need the .NET 8 SDK and [uv](https://docs.astral.sh/uv/).

```
dotnet build -c Release                                # plugin, simulator, tests
dotnet test tests/HoverAim.Core.Tests
cd analysis && uv run pytest -q                        # tool tests
uv run hoveraim doctor                                 # run the tool from source
uv run python ../packaging/build.py                    # dist/hoveraim-<os>-x64
uv run python ../packaging/plugin_zip.py               # dist/HoverAim-OTD-plugin-<version>.zip
uv run python ../packaging/release_zip.py --os linux   # dist/HoverAim-<version>-linux.zip (or --os windows)
```

Layout: `src/HoverAim.Core` (log format, filter maths), `src/HoverAim.Plugin` (the OTD plugins),
`src/HoverAim.Sim` (runs the filter over a log), `analysis/` (the Python tool), `packaging/` (builds, zips and
install scripts). The log format is described in `docs/log-format.md`.

## License

MIT, see `LICENSE`.
