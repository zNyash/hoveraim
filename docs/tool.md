# The hoveraim tool

`hoveraim` reads what HoverAim Logger recorded while you played, lines it up with your replays, and tests the
filter on your own movement to find settings that suit you. It's optional: the filter works without it, you'd just
pick the values yourself (see [what each field does](fields.md)).

Every command has its own help: `hoveraim -h` lists them all, and `hoveraim tune -h` (or any other command with
`-h` or `--help`) shows that command's options and examples. `hoveraim --version` prints the version.

The old command names still work: `hoveraim fit` is `hoveraim tune`, and `hoveraim analyze` is `hoveraim report`.
They're just no longer listed.

## Adding or removing the tool

The tool is optional and installed separately from the plugin. To add it, run the
[installer](install.md#the-installer) again and choose `2  Add the hoveraim tool` (or answer `y` on a first
install). To remove it, run the installer and choose `3  Uninstall…`, then `1  The hoveraim tool only`: the plugin
stays, and you're asked whether to keep your logs, tunes and settings. Once installed, every update keeps the tool
and updates it with the plugin. Options for doing this without questions are in
[install.md](install.md#without-questions-options).

## The everyday flow

1. **Record while you play.** Keep HoverAim Logger enabled in OTD, and run `hoveraim record` in a terminal while
   you play, so failed and quit plays count too.
2. **Tune.** After a session (or a few), run `hoveraim tune`. It prints three presets and writes a report you can
   open in your browser.
3. **Apply.** `hoveraim apply balanced` puts that preset into OpenTabletDriver for you, after a backup.
4. **Look at the report.** `hoveraim report` and `hoveraim progress` show how you aim and how it changes over time.

Keep the Logger on after applying a preset. Later tunes then learn from your new plays.

Prefer not to type commands? Run `hoveraim` with nothing after it, or on Windows open **HoverAim** from the Start
menu, and pick from [the numbered menu](#menu).

## The Logger

HoverAim Logger is the second filter in the plugin. It passes your pen through untouched and writes what it saw to
a log file. Nothing here moves your cursor.

- **What it records:** the raw position reports from your tablet, as OTD gets them. When HoverAim Filter is on and
  its **Log filtered output** field is ticked, the filter's output goes into the same log, so hoveraim can compare
  the two. Each log also notes your tablet and your OTD settings at the time.
- **When:** only while osu! is running. Every 2 seconds it checks whether a process named `osu!` is running, by
  name only; it never opens osu! or reads its memory. It stops writing about 10 seconds after osu! closes. A new
  file starts whenever the pen has been away for 5 seconds or more.
- **Where logs go:** `%LOCALAPPDATA%\HoverAim\logs` on Windows, `~/.local/share/hoveraim/logs` on Linux (or
  `$XDG_DATA_HOME/hoveraim/logs`). Each file is named after the time it started, like `2026-12-26_201502.haim`.
  The format is described in [log-format.md](log-format.md).
- **Cleanup:** when `tune`, `report` or `progress` checks a log and finds no play in it, it lists the log for
  deletion. The Logger deletes those when it opens its first log after OTD starts, and each time it starts a new file. It also keeps at most
  100 logs, deleting the oldest first. The file being written is never touched, and neither is the `logs/old/` folder.
- **Disk use:** each log is about 2 MB, so 100 logs take roughly 200 MB. To keep more or fewer, set `"max_logs"`
  in `settings.json` in your HoverAim folder (the folder above `logs`). `hoveraim doctor` shows how much space your
  logs use, and [`hoveraim clean`](#clean) frees space now.

Deleting a log doesn't remove its play from your progress history: once `progress` has measured a play, it stays.
`tune` does lose it, because it needs the pen data. If you have more than 100 logs from before cleanup existed, run
`hoveraim progress` once first so every play's results are kept, or move the logs you want to keep into
`logs/old/`.

## Commands

### tune

Tests the filter on your logged plays and finds three presets:

- **responsive:** the least lag.
- **balanced:** in between. A good place to start.
- **stable:** the steadiest cursor.

Each preset has a lag budget, and within it the steadiest setting wins. The budgets also keep the start of a jump
from lagging more than 4, 7 or 10 ms, so jumps don't feel heavy to start. Run it after you've played a while with
the Logger on; more plays give better presets.

**How it decides Braking weight and Stream steadiness.** These two have to earn their place:

- Each preset is tuned twice, once with braking free and once with it locked at 0. Braking stays on only if it
  brings your stop distance or your overshoot on jumps down by 2% or more.
- Stream steadiness stays on only if it lowers your stream wobble by 2% or more (or if the preset would go over its
  lag budget without it).

The notes under the table say what happened, for example "Braking off: it improved landing by only 1.2% (needs
2%)." or "Stream steadiness on: it lowered stream wobble 6.3%."

Useful options:

- `--no-braking` tunes with Braking weight locked at 0. Use it if you already know you don't want braking. It's
  also faster, since each preset is searched once instead of twice.
- `--no-stream-steadiness` tunes with Stream steadiness locked at 0.
- `--preset NAME` tunes only that preset (`responsive`, `balanced` or `stable`). Repeat it for more than one. The
  others keep their values from your earlier tunes.
- `--threads N` sets how many worker processes to use: `full`, `half` (the default), `quarter`, or a number. They
  run at low priority, so osu! comes first; use `quarter` if you play while it runs.
- `--osu FOLDER` uses this osu! folder for one run (see [set-osu](#set-osu)).

Examples:

```sh
hoveraim tune
hoveraim tune --preset balanced --no-braking
hoveraim tune --threads quarter
```

What you'll see: a progress line that redraws in place, like
`balanced  ████████░░░░  62%  pass 2/3 · Shake smoothing  ~4:10 left`, and a `✓ balanced  3:42` line as each
step ends. Then a table with the four slider values of each preset and what they measured on your plays (added
lag, shake on circles, stream wobble, stop distance, overshoot), the notes, where the report was written, the time
each step took, and a line like `To use one: hoveraim apply balanced (or responsive, stable)`. Each tune is saved,
so [presets](#presets) can show it again. Ctrl+C stops it and saves nothing.

If it finds no plays it can use, it says why on a `Why:` line (see the [FAQ](faq.md#no-synced-plays-yet)).

### apply

Puts a tuned preset into OpenTabletDriver, so you don't have to type the values in. Only the four sliders change
(Shake smoothing, Speed release, Braking weight, Stream steadiness), in every tablet profile that has HoverAim
Filter. Prediction, Enable and every other setting stay as they are.

HoverAim Filter has to be in your OTD profile first: in OTD's Filters tab, tick HoverAim Filter, press Save, then
run apply. If it isn't, apply says so and changes nothing.

What happens, in order:

1. **A backup.** OTD's `settings.json` is copied next to itself as
   `settings.hoveraim-backup-<date>_<time>.json`, in OTD's folder (`%LOCALAPPDATA%\OpenTabletDriver` on Windows,
   `~/.config/OpenTabletDriver` on Linux). At most 10 HoverAim backups are kept. Your settings from before the
   first apply are the last to go.
2. **The new values are written** to `settings.json`, and apply prints them per tablet.
3. **OTD starts using them.** First through OTD's console client, which hands the file to the running OTD without
   a restart ("applied live"). If that doesn't work, it restarts OTD's background part instead: on Linux the systemd
   user service when OTD runs as one, otherwise the OTD daemon; on Windows it asks the daemon to close, ends it if it
   hasn't closed after 5 seconds, and starts it again (unless OTD's window already started a new one). If OTD isn't running, it uses the new values when it starts.

If OTD's window is open, apply warns that the window still shows the old values. Close and reopen it before you
press Save there, or Save would write the old values back.

Useful options:

- `--undo` steps back one apply: it puts back the settings from before the last apply. Run it again to step back
  further, one apply at a time.
- `--fit FILE` takes the preset from one saved tune (a `.json` in the `fits` folder in your HoverAim folder)
  instead of the newest one.

Examples:

```sh
hoveraim apply balanced
hoveraim apply stable
hoveraim apply --undo
```

What you'll see:

```
Balanced preset from the tune of <date>.
Written to /home/you/.config/OpenTabletDriver/settings.json:
  <your tablet>: Shake smoothing 5.20 Hz, Speed release 0.31, Braking weight 0.00, Stream steadiness 0.12
OpenTabletDriver is using them now (applied live).
Your old settings are kept in settings.hoveraim-backup-<date>_<time>.json. To step back: hoveraim apply --undo
```

A tune made before tunes tested braking never checked whether braking helps you, so applying a preset from one
sets Braking weight to 0 and says so. Run `hoveraim tune` again to find out.

If something fails after the new values are written, apply says where your old settings are and that
`hoveraim apply --undo` puts them back.

### report

Writes the HTML report of your plays again from your logs, without tuning. The preset cards in it come from your
latest tunes. Use it after more plays to see how you aim now.

The report answers questions like: do you overshoot or fall short, where in the circle do you hit, do you drift
sideways in streams, how close to the tablet do you hold the pen, and where does your hand go. A Details section
lists plays left out and why.

Useful options: `--out FILE` writes it somewhere else; `--threads` and `--osu` work as for tune.

Examples:

```sh
hoveraim report
hoveraim report --out ~/report.html
```

What you'll see: a line like `42 plays used, 3 flagged, 5 skipped. Report: <path>`. Open the file in your browser.
From the menu, it opens on its own.

### presets

Shows your saved presets again, without tuning: the same table and notes `tune` printed, and the apply line. Each
preset comes from the newest tune that has it, so after `tune --preset balanced` the other two still come from your
earlier tune.

Useful option: `--all` prints one line per saved tune, oldest first, with each preset's four values. Handy to see
how your presets changed.

Examples:

```sh
hoveraim presets
hoveraim presets --all
```

### progress

Writes `progress.html`, a report of how your raw hand and your results changed day by day: streams per day, jumps
per day, results per day, maps you played more than once, and every play. It also reads the logs in `logs/old/`.

Each play is measured once and remembered, so later runs are quick and a play stays in your history after its log
is deleted.

Example:

```sh
hoveraim progress
```

What you'll see: a line like `120 plays: 8 new, 112 from the cache (...). Progress report: <path>`.

### record

osu! only saves a replay when you finish a map, so plays you fail or quit would be missed. `hoveraim record` reads
them from [tosu](https://github.com/tosuapp/tosu) while you play, so they count too. Keep it running in a terminal
while you play; Ctrl+C stops it.

It starts tosu if none is running, and stops it afterwards if it started it. A tosu that's already running, such as
the one osu-winello starts with osu!, works too. It only reads what tosu publishes, and saves it as
`plays/tosu-<date>.jsonl` in your HoverAim folder.

Where tosu is looked for: `--tosu FILE` first, then the `HOVERAIM_TOSU` variable, then `tosu` on PATH, then
`/opt/tosu/tosu` (Linux) or `%LOCALAPPDATA%\tosu\tosu.exe` (Windows).

Useful option: `--no-tosu` never starts tosu; it only records, and waits for a tosu you start yourself.

Examples:

```sh
hoveraim record
hoveraim record --no-tosu
```

What you'll see: `starting tosu (...)` if it started one, `connected to ws://127.0.0.1:24050/websocket/v2`, and
`recording to <folder> (Ctrl+C to stop)`. To record without a terminal open on Linux, see the
[FAQ](faq.md#recording-without-a-terminal-open-linux).

### doctor

Checks your setup and tells you what to fix. Run it after installing, and whenever something doesn't work.

It checks: OTD's settings file, that the plugin is installed, that HoverAim Logger and HoverAim Filter are enabled,
your osu! folder and the resolution osu! runs at, that the simulator tune uses can start, your logs and how much
space they take, and tosu.

Example:

```sh
hoveraim doctor
```

What you'll see: one line per check. ✓ is fine, ! is a warning, and ✗ comes with what to do.

### set-osu

Remembers your osu! folder, the one with `osu!.db` in it. hoveraim usually finds it on its own (in
`%LOCALAPPDATA%\osu!` and the registry on Windows, and in common Wine, Lutris and Bottles folders on Linux). Use
this when it can't, or when it picks the wrong one. With no folder given, a window opens to pick it.

Examples:

```sh
hoveraim set-osu
hoveraim set-osu "/path/to/osu!"
```

To use another folder for one run only, pass `--osu "<folder>"` to tune, report or progress.

### clean

Deletes logs to free space, after showing how many files and MB and asking. By default only unused logs: the ones
`tune`, `report` or `progress` checked and found no play in. The Logger deletes those on its own too; this does it
now.

Useful options:

- `--all` deletes every log in the logs folder, not only unused ones. The plays in them leave tune and report;
  progress keeps the ones it has already measured. `logs/old/` isn't touched.
- `--yes` doesn't ask first (for scripts).

The log OTD may still be writing is always skipped.

Examples:

```sh
hoveraim clean
hoveraim clean --all
```

### menu

The numbered menu: what you get by double-clicking hoveraim, opening **HoverAim** from the Windows Start menu, or
running `hoveraim` with nothing after it.

On top it shows when you last tuned (and which preset is applied), how many logs you have and how much of them no
tune has checked yet, and whether OpenTabletDriver is running. Below are the commands, in the same groups as
`hoveraim -h`. Type a number and press Enter:

```
Tune and see
  1  Tune the filter to your plays (tune)
  2  Put a preset into OpenTabletDriver (apply)
  3  Write and open the report (report)
  4  Show saved presets (presets)
  5  Progress over time (progress)
Record
  6  Record while playing (record)
Setup
  7  Check setup (doctor)
  8  Set osu! folder (set-osu)
  9  Delete unused logs (clean)
  0  Help (all commands)
  q  Quit
```

Each choice runs the same command as typing it, with the default options. After a tune it asks whether to apply a
preset now (`[b]alanced / [r]esponsive / [s]table / [n]o`). Reports open in your browser on their own. An error or
Ctrl+C never closes the window: press Enter and the menu comes back.

### completion

Prints a tab-completion script for `bash`, `zsh`, `fish` or `powershell`. On Linux the installer already sets it
up for fish and bash. See [tab completion](install.md#tab-completion) for zsh and PowerShell.

Examples:

```sh
hoveraim completion fish > ~/.config/fish/completions/hoveraim.fish
eval "$(hoveraim completion zsh)"   # in ~/.zshrc
```
