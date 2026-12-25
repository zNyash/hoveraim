# HoverAim

An OpenTabletDriver filter for osu! stable that is tuned from your own play.

It records your pen while you play, line it up with your replay and tests the filter on your own momevent.
Then it suggests three presets: responsive, balanced and stable. You just type the values on OTD and play, nothing crazy.
As you keep playing, `hoveraim fit` tunes it again and `hoveraim progress` shows how your aim changes.

## What it is not

It's not an aim assist. The filter only smooths your own pen movement and it never read the game. It doesn't know where circles are and never moves the cursor toward anything.
All the analysis happens after you play from the data (raw input from the tablet) collected by the logger.

## Requirements

- Latest [OpenTabletDriver](https://opentabletdriver.net/) 0.6.x. **Update OTD before installing HoverAim:** the OTD installer asks for the
  .NET runtime it needs, and HoverAim uses that same runtime. An older OTD can leave you with an older .NET, and
  then `hoveraim fit` can't start its simulator or the filter just don't appear on the filters tab.
- osu! stable. osu!lazer is not supported.
- Windows or Linux, x64.
- [tosu](https://github.com/tosuapp/tosu), so failed and quit plays count too (see First setup).

## Install

1. Update OpenTabletDriver to the latest 0.6.x release if you haven't already
   ([download](https://github.com/OpenTabletDriver/OpenTabletDriver/releases)) and let it install .NET if it asks.
2. Download `HoverAim-<version>-windows.zip` or `HoverAim-<version>-linux.zip` from the
   [Releases](../../releases) page and unzip it anywhere.
3. Run the install script in the unzipped folder:
   - Windows: double-click `install.bat`.
   - Linux: `sh install.sh`
4. Restart OpenTabletDriver if the script asks you to.

The script puts the plugin in OTD's `Plugins/HoverAim` folder and installs the `hoveraim` program:

- **Windows:** in `%LOCALAPPDATA%\HoverAim`, added to your PATH, with a **HoverAim** Start menu shortcut that
  opens the hoveraim menu.
- **Linux:** in `~/.local/bin`. If OTD runs as a systemd user service, the script restarts it.

Running the script again upgrades in place. To remove HoverAim, run `uninstall.bat` or `sh uninstall.sh`. It asks
before deleting your logs.

## First setup

1. **Turn on only the Logger.** In OTD, go to Filters, add **HoverAim Logger**, enable it, then Save and Apply.
   Leave **HoverAim Filter** off for now: there's nothing to tune it from yet. The Logger records your pen only
   while osu! is running.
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
5. **Run `hoveraim fit`.** It prints three presets: **responsive** (least lag), **balanced** and **stable**
   (steadiest). Each preset also limits how late the cursor follows the start of a jump (responsive 4 ms,
   balanced 7 ms, stable 10 ms), so jumps don't feel heavy to start.
6. **Turn on HoverAim Filter.** In OTD, enable it, type one preset's four values (Shake smoothing, Speed release,
   Braking weight, Stream steadiness), then Save and Apply. Keep the Logger on, so later fits learn from your new
   plays.

On Windows you can also open **HoverAim** from the Start menu: it shows a numbered menu with the same commands.

## Disk use

Each log is about 2 MB, so 100 logs take roughly 200 MB. The plugin keeps it there on its own:

- It deletes logs that `fit`, `analyze` or `progress` checked and found no play in.
- It keeps at most 100 logs, deleting the oldest first. To change that, set `"max_logs"` in `settings.json` in
  your HoverAim folder (see Where files go, in the FAQ).

To free space yourself, `hoveraim clean` deletes the unused logs and `hoveraim clean --all` deletes every log. Both
show how many files and MB first, and ask. `hoveraim doctor` shows how much space your logs use.

Cleaning doesn't take plays out of your progress history: once `progress` has measured a play, it stays there
after its log is deleted. A deleted log does leave `fit`, which needs the pen data.

The `logs/old/` folder is never cleaned and doesn't count toward the limit. **Upgrading with more than 100 logs?**
The plugin trims to 100 the first time OTD loads it, so run `hoveraim progress` once before that: every play in
your logs is measured and kept. To keep the log files themselves, move them into `logs/old/`.

## What each field does

### Shake smoothing (Hz)

How heavy the cursor feels when you're barely moving. Lower is heavier and steadier but adds lag; higher is lighter
and more raw. Hz is the cutoff for the smoothing: movement that wobbles faster than this many times per second gets
smoothed out.

![Shake smoothing: a shaky pen held still, raw and smoothed](docs/img/shake-smoothing.svg)

### Speed release

How fast smoothing gets out of the way as you speed up. Higher = freer fast movement; lower = heavier fast
movement.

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

Extra weight while you slow down at the end of a jump, so the cursor slides past the circle less. It costs a
little lag at the end of jumps and does little on smooth aim. 0 = off.

![Braking weight: landing with and without braking](docs/img/braking.svg)

### Stream steadiness

Extra sideways stability when your pen moves in a stream-like way (quick back-and-forth, or steady even-speed
motion). Judged only from your own pen movement; it never reads the game. Positions along your movement are kept,
so rhythm and spacing don't change. 0 = off.

![Stream steadiness: sideways wobble smoothed, along the stream kept](docs/img/stream-steadiness.svg)

### Habit correction

Makes braking follow your own habits. `hoveraim fit` runs your jumps through the filter and, for each group of
jump lengths (up to 8 points, at least 300 jumps each), finds the braking multiplier from 0 to 2 at which those jumps
land neither short nor long on average (0 = no braking, 1 = unchanged, 2 = double). It saves that as a curve. This
slider sets how much of the curve is used, from 0 to 1. It only changes how strongly braking smooths as you slow
down, and it does nothing unless Habit correction and Braking weight are both above 0. Both are 0 by default, so
it is off until you turn it on.

![Habit correction: an example curve](docs/img/habit-curve.svg)

### Prediction and Prediction (ms)

Looks a few milliseconds ahead along your own movement, to hide the lag smoothing adds. Off by default. Prediction
(ms) sets how far ahead, from 0 to 10 ms. Too much makes the cursor run past where you stop.

![Prediction: lag with and without prediction](docs/img/prediction.svg)

### Log filtered output

Also writes what the filter sent to the cursor into the log, so hoveraim can compare it with your raw pen. Leave it
on.

### Frequency

How many times per second the filter sends a cursor position (OTD's own setting). 1000 Hz is a good value.

## Presets and progress

- `hoveraim presets` prints the latest fit's presets again. `hoveraim presets --all` lists every fit you've saved.
- `hoveraim progress` writes `progress.html`: how your raw hand and your results changed day by day.
- Started from the menu, `fit` and `progress` open their report in your browser.

## FAQ

**Something doesn't work.** Run `hoveraim doctor`. Each ✗ line says what to do.

**Does the Logger read osu!'s memory?** No. Every 2 seconds it checks whether a process named `osu!` is running, by
name only, like the list in Task Manager. It never opens osu!'s process or reads its memory. tosu, which
`hoveraim record` uses, is a separate program you choose to run.

**Is it allowed?** It only smooths your own input, like other OTD smoothing filters, and reads nothing from the
game. Check your own community's rules.

**Does it work with osu!lazer?** No, only osu! stable.

**"No synced plays yet".** hoveraim lists what it found and gives the most likely reason on the `Why:` line:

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

**Portable OTD.** Give the install script its Plugins folder: `install.bat "D:\OTD\userdata\Plugins"` or
`sh install.sh "/path/to/Plugins"`. The same works for the uninstall script.

**Windows says "Windows protected your PC".** That's SmartScreen: the program isn't signed. Click "More info", then
"Run anyway".

**Fitting slows my PC down.** `fit`, `analyze` and `progress` use several worker processes at low priority. The
default is `--threads half`. `--threads quarter` leaves more room if you play while it runs, `full` is fastest, and
a number picks an exact count.

**Where files go.**

|                                                   | Windows                            | Linux                                                     |
| ------------------------------------------------- | ---------------------------------- | --------------------------------------------------------- |
| Logs, fits, reports, habit curve, `settings.json` | `%LOCALAPPDATA%\HoverAim\`         | `~/.local/share/hoveraim/` (or `$XDG_DATA_HOME/hoveraim`) |
| OTD settings and plugins                          | `%LOCALAPPDATA%\OpenTabletDriver\` | `~/.config/OpenTabletDriver/`                             |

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
install scripts). Design notes are in `docs/`.

## License

MIT, see `LICENSE`.
