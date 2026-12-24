# HoverAim

An OpenTabletDriver filter for osu! stable that is tuned from your own play.

HoverAim logs your pen while you play, lines it up with your replays, runs the real filter over your own pen data
offline, and suggests three presets to type into OTD.

**What it is not.** It is not aim assist. It only smooths your own pen motion. It never reads the game, never
knows where the circles are, and never moves the cursor toward anything. The analysis happens offline, after you
play, from your logs and replays. The optional Prediction setting (off by default) only extends your own recent
motion by a few milliseconds.

## Requirements

- OpenTabletDriver 0.6.x, which also gives you the .NET 8 runtime that HoverAim needs.
- osu! stable. osu!lazer is not supported.
- Linux or Windows, x64.
- Optional: [tosu](https://github.com/tosuapp/tosu), so failed and quit plays count too.

## Install

1. Download `HoverAim-OTD-plugin-<version>.zip` from the Releases page. Close OTD, then unzip the two DLLs into:
   - Windows: `%LOCALAPPDATA%\OpenTabletDriver\Plugins\HoverAim\`
   - Linux: `~/.config/OpenTabletDriver/Plugins/HoverAim/`
2. Start OTD again. In Filters, add **HoverAim Logger** first, then **HoverAim Filter**. Enable both, then Save
   and Apply. The Logger must stay on for tuning.
3. Download the `hoveraim` file for your OS: `hoveraim-windows-x64.exe` or `hoveraim-linux-x64`. On Linux,
   make it runnable with `chmod +x hoveraim-linux-x64`. On Windows, double-click it for a numbered menu
   (check setup, set osu! folder, record, fit, presets, progress), or run commands from a terminal. On Linux, run it with no
   arguments in a terminal for the same menu. The examples below call it `hoveraim`; renaming the file to
   `hoveraim.exe` (or `hoveraim`) is optional.

## First session

1. Play a few maps with the Logger on. Finished maps save a replay, and that's what HoverAim syncs to.
2. Run `hoveraim doctor`. It checks OTD's settings, the plugin, both filters, your osu! folder, the bundled
   simulator, your logs and tosu, and prints ✓ or ✗ with what to do for each.

osu! is found on its own (on Windows in `%LOCALAPPDATA%\osu!` or where the registry says; on Linux in common Wine,
Lutris and Bottles folders). If it isn't, hoveraim opens a folder window so you can pick your osu! folder (the one
with `osu!.exe`, `Songs` and `Replays` in it) and remembers it. On Linux that window needs zenity, kdialog or yad;
without one you paste the path instead. To change the folder later, run `hoveraim set-osu` (or choose "Set osu!
folder" in the menu), or `hoveraim set-osu "<your osu! folder>"`. `--osu "<folder>"` still works for one run.

## Recording failed plays: `hoveraim record`

osu! stable only saves replays for finished maps. To count failed and quit plays too, keep this running while you
play:

```
hoveraim record
```

It starts tosu if nothing is running yet. It looks at `--tosu PATH` first, then `HOVERAIM_TOSU`, then `tosu` on
PATH, then `/opt/tosu/tosu` (Linux) or `%LOCALAPPDATA%\tosu\tosu.exe` (Windows). It records until Ctrl+C, then
stops tosu again, but only if it started it. `--no-tosu` only records and never starts tosu. It only reads what
tosu publishes, and the filter never sees any of it.

A tosu started by something else works too, for example the one osu-winello starts along with osu!. If no tosu is
installed, `hoveraim record` waits until one answers on `127.0.0.1:24050` and then records.

## Tuning: `hoveraim fit`

```
hoveraim fit
```

This syncs your logs to your plays, runs the real filter over your pen data, and prints three presets:
**responsive** (least lag), **balanced** and **stable** (steadiest). Type a preset's four values into HoverAim
Filter in OTD (Shake smoothing, Speed release, Braking weight, Stream steadiness), then Save and Apply. What you see
in OTD is what runs.

Each preset is the steadiest setting whose added lag stays within that preset's budget. Steadiest means the least
stream wobble, shake on circles and stop distance. Lag is checked for fast moves, slow moves and the end of jumps.
The report (`report.html`) shows the same table, plus what each preset measured on your plays.

### The habit curve and braking

`fit` also saves your habit curve (`params.json` in the data folder). The filter loads it by itself the next time
OTD applies settings. It only does anything when **Habit correction** and **Braking weight** are above 0: it shapes
braking by how far each jump is. To be honest about it, braking mostly matters on hard stops at the end of jumps. On
smooth aim it changes little.

## Presets and progress

- `hoveraim presets` prints the latest fit's table again, without fitting. `hoveraim presets --all` lists every
  fit you've saved.
- `hoveraim progress` writes `progress.html`: how your raw hand and your results changed day by day. It reads
  `logs/` and also `logs/old/`, so move old logs there to keep them out of `fit` but still in your history.

## CPU use: `--threads`

`fit`, `analyze` and `progress` use several worker processes at low priority, so osu! comes first. `--threads half`
is the default. `quarter` leaves more room if you play while it runs, `full` is fastest, and a number picks an
exact count.

## Where files go

| | Windows | Linux |
|---|---|---|
| Logs, fits, reports, habit curve, remembered osu! folder (`settings.json`) | `%LOCALAPPDATA%\HoverAim\` | `~/.local/share/hoveraim/` (or `$XDG_DATA_HOME/hoveraim`) |
| OTD settings and plugins | `%LOCALAPPDATA%\OpenTabletDriver\` | `~/.config/OpenTabletDriver/` |

## Troubleshooting and FAQ

- **Start with `hoveraim doctor`.** Each ✗ line says what to do.
- **"HoverAim needs the .NET 8 runtime".** Install the .NET 8 runtime from Microsoft. OTD needs it too, so it's
  usually there already.
- **"osu! not found".** Run `hoveraim set-osu` and pick the folder that holds `osu!.db`, or pass it with `--osu`.
- **"No synced plays yet".** hoveraim lists what it found: how many pen logs, replays and `hoveraim record`
  recordings, how many plays were recorded while a pen log was running, and how many of those it could not sync.
  The `Why:` line tells you what to do:
  - *no pen logs*: turn on HoverAim Logger in OTD (Filters), Save and Apply, and keep OTD running while you play.
  - *none of the plays happened while a pen log was being written*: OTD or the Logger was off during those plays,
    or the PC clock is wrong.
  - *the cursor paths didn't line up*: hoveraim reads osu!'s resolution from `osu!.<your name>.cfg` in the osu!
    folder (`hoveraim doctor` shows it) and fits where osu! drew the playfield from there, so other resolutions,
    windowed mode and second monitors work. If it still fails, check that the resolution in that file is the one
    you played at, and that you didn't change the tablet area in OTD between playing and running hoveraim.
  - If `--osu` is wrong, hoveraim shows the path exactly as it got it. A stray `\` (from typing `osu\!` in the
    shell) shows up there; put the path in quotes instead.
- **The filters don't show up in OTD.** Check that both DLLs are in `Plugins/HoverAim`, then restart OTD
  completely.
- **Does it work with osu!lazer?** No, only osu! stable.
- **Is it allowed?** It only smooths your own input, like other OTD smoothing filters, and reads nothing from the
  game. Check your own community's rules.

## Building from source

You need the .NET 8 SDK and [uv](https://docs.astral.sh/uv/).

```
dotnet build -c Release                      # plugin, simulator, tests
dotnet test tests/HoverAim.Core.Tests
cd analysis && uv run pytest -q              # tool tests
uv run hoveraim doctor                       # run the tool from source
uv run python ../packaging/build.py          # dist/hoveraim-<os>-x64
uv run python ../packaging/plugin_zip.py     # dist/HoverAim-OTD-plugin-<version>.zip
```

Layout: `src/HoverAim.Core` (log format, filter maths), `src/HoverAim.Plugin` (the OTD plugins),
`src/HoverAim.Sim` (runs the filter over a log), `analysis/` (the Python tool). Design notes are in `docs/`.

## License

MIT, see `LICENSE`.
