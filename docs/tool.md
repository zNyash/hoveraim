# The hoveraim tool

`hoveraim` reads what HoverAim Logger recorded while you played, matches it up with your replays, and then tests the
filter on your own movement to find the settings that fit you. It's optional. The filter works fine without it,
you'd just pick the values yourself (see [what each field does](fields.md)).

Every command has its own help. `hoveraim -h` lists all of them, and `hoveraim tune -h` (or any other command with
`-h` or `--help`) shows that command's options and examples. `hoveraim --version` shows the version.

The old command names still work, by the way: `hoveraim fit` is `hoveraim tune`, and `hoveraim analyze` is
`hoveraim report`. They just don't show up in the list anymore.

## Adding or removing the tool

The tool gets installed separately from the plugin. To add it, run the [installer](install.md#the-installer) again
and pick `2  Add the hoveraim tool` (or answer `y` the first time you install). To remove it, run the installer, pick
`3  Uninstall…`, then `1  The hoveraim tool only`. The plugin stays, and it asks if you want to keep your logs,
tunes and settings. Once you have the tool, every update keeps it and updates it together with the plugin. If you
want to do all this without the questions, the options are in [install.md](install.md#skipping-the-questions-options).

## Updates

The tool checks for a new HoverAim release by itself, once a day at most, the first time you run a command or open
the menu. If there's a new one, it tells you before the command runs:

```
HoverAim 0.2.3 is out (you have 0.2.2): https://github.com/zNyash/hoveraim/releases/tag/v0.2.3
Update now? [Y/n]
```

Enter means yes. It basically runs the installer copy it kept in your HoverAim folder with `--update`, so the
plugin and the tool both get updated, the same way running the install line again would. Then it says
`Updated to 0.2.3. Run that again.` and you just run your command again. On Windows the update opens in a new
window and the tool closes right away, because Windows can't replace the tool while it's running. Answer `n` and
your command just runs like normal. It asks again the next day.

It never asks while osu! is running or while `hoveraim record` runs, since an update restarts OTD. It also doesn't
ask when there's no terminal to answer in (scripts), and if you're offline it just says nothing and carries on.
`hoveraim doctor` always checks, and shows if you're on the newest version.

If you only have the plugin and not the tool, nothing checks for you. Just run the install line again from time
to time.

To turn the check off, put `"auto_update": false` in `settings.json` in your HoverAim folder, or set
`HOVERAIM_NO_UPDATE_CHECK=1` in your environment.

## How you use it, basically

1. **Record while you play.** Keep HoverAim Logger on in OTD, and run `hoveraim record` in a terminal while you
   play, so your failed and quit plays count too.
2. **Tune.** After a session (or a few), run `hoveraim tune`. It shows you three presets and writes a report,
   which opens in your browser on its own.
3. **Apply.** `hoveraim apply balanced` puts that preset into OpenTabletDriver for you, and makes a backup first.
4. **Check the report.** `hoveraim report` and `hoveraim progress` show how you aim and how that changes over
   time.

The tool remembers each play once it's read it (in `cache/analysis` in your HoverAim folder), so `tune`, `report`
and `progress` only read new or changed plays. A log that's still being written counts as changed, so that play
gets read again. Plays you haven't used for 30 days get dropped from it on their own. Deleting the `cache` folder
is always safe, it just makes the next run slower.

Keep the Logger on after you apply a preset. That way the next tunes learn from your new plays too.

`tune`, `report` and `progress` open the report they wrote in your default browser by themselves. They only do
that when you run them in a terminal, never from scripts. Don't want that? Add `--no-open`, or set
`HOVERAIM_NO_OPEN=1` in your environment to turn it off for good. The path is always printed either way.

Don't feel like typing commands? Just run `hoveraim` with nothing after it, or on Windows open **HoverAim** from
the Start menu, and pick from [the numbered menu](#menu).

## The Logger

HoverAim Logger is the second filter in the plugin. It lets your pen through untouched and writes down what it
saw in a log file. It doesn't move your cursor at all.

- **What it records:** the raw position reports from your tablet, exactly as OTD gets them. If HoverAim Filter is
  on and its **Log filtered output** box is ticked, the filter's output goes in the same log too, so hoveraim can
  compare the two. Each log also saves your tablet and your OTD settings at that time.
- **When:** only while osu! is open. Every 2 seconds it checks if a program called `osu!` is running, just by the
  name. It never opens osu! or reads its memory. It stops writing about 10 seconds after osu! closes. And a new file
  starts every time the pen was away for 5 seconds or more.
- **Where the logs go:** `%LOCALAPPDATA%\HoverAim\logs` on Windows, `~/.local/share/hoveraim/logs` on Linux (or
  `$XDG_DATA_HOME/hoveraim/logs`). Each file is named after the time it started, like `2026-12-26_201502.haim`.
  If you want to know what's inside, see [log-format.md](log-format.md).
- **Cleanup:** when `tune`, `report` or `progress` checks a log and finds no play in it, it marks that log to be
  deleted. The Logger deletes those the first time it opens a log after OTD starts, and every time it starts a new
  file. It also keeps 100 logs at most, deleting the oldest first. It never touches the file it's writing right
  now, or the `logs/old/` folder.
- **Disk space:** each log is about 3 MB, so 100 logs take around 300 MB. To keep more or fewer, set `"max_logs"`
  in `settings.json` in your HoverAim folder (the folder above `logs`). `hoveraim doctor` shows how much space your
  logs take, and [`hoveraim clean`](#clean) frees space right now.

Deleting a log doesn't remove its play from your progress history. Once `progress` measured a play, it stays
there. `tune` does lose it though, because it needs the actual pen data. If you have more than 100 logs from before
cleanup existed, run `hoveraim progress` once first so every play's results get saved, or move the logs you want to
keep into `logs/old/`.

## Commands

### tune

Tests the filter on your logged plays and finds three presets:

- **responsive:** the least lag.
- **balanced:** in between. A good one to start with.
- **stable:** the steadiest cursor.

Each preset has a limit on how much lag it can add, and inside that limit the steadiest setting wins. The limits
also make sure the start of a jump doesn't lag more than 4, 7 or 10 ms, so jumps don't feel heavy to start. Run it
after you've played a while with the Logger on. The more plays, the better the presets.

**How it decides Braking weight and Stream steadiness.** These two have to prove they help you, otherwise they
stay off:

- Each preset gets tuned twice, once with braking free and once with it locked at 0. Braking only stays on if it
  makes your stop distance or your overshoot on jumps at least 2% better.
- Stream steadiness only stays on if it makes your stream wobble at least 2% better (or if the preset would go over
  its lag limit without it).

The notes under the table tell you what happened, like "Braking off: it improved landing by only 1.2% (needs 2%)."
or "Stream steadiness on: it lowered stream wobble 6.3%."

Useful options:

- `--no-braking` tunes with Braking weight locked at 0. Use it if you already know you don't want braking. It's
  also faster, since each preset gets searched once instead of twice.
- `--no-stream-steadiness` tunes with Stream steadiness locked at 0.
- `--preset NAME` tunes only that preset (`responsive`, `balanced` or `stable`). Repeat it for more than one. The
  other presets keep their values from your earlier tunes.
- `--fresh` tunes again even if nothing changed, and reads every play again instead of using the cache.
- `--threads N` sets how many workers it uses: `full`, `half` (the default), `quarter`, or a number. They run at low
  priority, so osu! comes first. Use `quarter` if you're playing while it runs.
- `--osu FOLDER` uses this osu! folder for just this run (see [set-osu](#set-osu)).

Examples:

```sh
hoveraim tune
hoveraim tune --preset balanced --no-braking
hoveraim tune --threads quarter
```

**Nothing changed? Then it doesn't tune again.** Every tune remembers what it was made from (your plays, their
logs, the options and the tool version). If you run `hoveraim tune` again and none of that changed, it just says
`Nothing changed since your tune of <date>: showing it again (use --fresh for a new run).`, writes the report and
shows the same presets right away, without running the simulator. Want a new run anyway? Use `--fresh`.

What you'll see: a progress line that updates in place, like
`balanced  ████████░░░░  62%  pass 2/3 · Shake smoothing  ~4:10 left`, and a `✓ balanced  3:42` line when each
step finishes. Then a table with the four slider values of each preset and what they measured on your plays (added
lag, shake on circles, stream wobble, stop distance, overshoot), the notes, where the report got saved, how long
each step took, and a line like `To use one: hoveraim apply balanced (or responsive, stable)`. Every tune gets
saved, so [presets](#presets) can show it again later. Ctrl+C stops it and nothing gets saved.

If it can't find any plays to use, it tells you why on a `Why:` line (see the [FAQ](faq.md#it-says-no-synced-plays-yet)).

### apply

Puts a tuned preset into OpenTabletDriver, so you don't have to type the values yourself. Only the four sliders
change (Shake smoothing, Speed release, Braking weight, Stream steadiness), in every tablet profile that has
HoverAim Filter. Prediction, Enable and all your other settings stay the same.

HoverAim Filter needs to be in your OTD profile first. In OTD's Filters tab, tick HoverAim Filter, press Save, and
then run apply. If it's not there, apply tells you and doesn't change anything.

What happens, in order:

1. **A backup.** OTD's `settings.json` gets copied right next to itself as
   `settings.hoveraim-backup-<date>_<time>.json`, in OTD's folder (`%LOCALAPPDATA%\OpenTabletDriver` on Windows,
   `~/.config/OpenTabletDriver` on Linux). It keeps 10 HoverAim backups at most. Your settings from before your
   very first apply are the last ones to go.
2. **The new values get written** to `settings.json`, and apply shows them for each tablet.
3. **OTD starts using them.** First it tries OTD's console client, which hands the file to the running OTD without
   a restart ("applied live"). If that doesn't work, it restarts OTD's background part instead. On Linux that's the
   systemd user service if OTD runs as one, otherwise the OTD daemon. On Windows it asks the daemon to close, ends
   it if it didn't close after 5 seconds, and starts it again (unless OTD's window already started a new one). If
   OTD isn't running at all, it just uses the new values when it starts.

If OTD's window is open, apply warns you that the window still shows the old values. Close and reopen it before you
press Save there, or Save writes the old values back.

Useful options:

- `--undo` goes back one apply. It puts back your settings from before the last apply. Run it again to go back
  further, one apply at a time.
- `--fit FILE` takes the preset from one specific saved tune (a `.json` in the `fits` folder in your HoverAim folder)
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

Tunes from before tune started testing braking never checked if braking actually helps you. So if you apply a
preset from one of those, it sets Braking weight to 0 and tells you. Run `hoveraim tune` again to find out.

If something breaks after the new values were written, apply tells you where your old settings are, and that
`hoveraim apply --undo` puts them back.

### report

Writes the HTML report of your plays again from your logs, without tuning. The preset cards in it come from your
latest tunes. Use it after more plays to see how you're aiming now.

The report answers stuff like: do you overshoot or fall short, where in the circle do you hit, do you drift to the
side in streams, how close to the tablet do you hold the pen, and where does your hand go. There's a Details
section at the end listing the plays it left out and why.

The tablet picture has three view buttons:

- **Where your hand goes:** where the pen was while you played, with your play area on it. Other areas you
  played on are dashed, and named by how they differ from your main one, like `82.2 × 54.5 mm, 1.5 mm lower (26
  plays)`. Areas that are within 0.5 mm of each other count as one.
- **Aim by spot:** the part of your area the osu! playfield sits on (not the whole area, since the playfield
  doesn't fill your screen), cut into 3 × 3 spots. Each spot shows how far you go on jumps to circles there, in mm
  (minus is stopping short, plus is overshooting), with a little arrow for where you land on average.
- **Suggested area:** your area, plus one pink dashed box with the size your jumps suggest and where it should sit.
  If you stop short more on one side, it says to move the area away from that side, like
  `Move your area 1.3 mm down (OTD: X 103.7, Y 59.8): you stop short on the top row by 1.3 mm more than on the
  bottom.` It only says that when it's clear enough, otherwise it says your placement looks fine.
  [How it works](how-it-works.md#where-your-area-should-sit) has the details.

Useful options: `--out FILE` saves it somewhere else, `--fresh` reads every play again instead of using the cache,
and `--threads` and `--osu` work the same as for tune.

Examples:

```sh
hoveraim report
hoveraim report --out ~/report.html
```

What you'll see: a line like `42 plays used, 3 flagged, 5 skipped. Report: <path>`, and the report opens in your
browser (`--no-open` stops that).

### presets

Shows your saved presets again, without tuning. It's the same table and notes `tune` showed, plus the apply line.
Each preset comes from the newest tune that has it, so after `tune --preset balanced` the other two still come from
your earlier tune.

Useful option: `--all` shows one line per saved tune, oldest first, with each preset's four values. Pretty handy to
see how your presets changed over time.

Examples:

```sh
hoveraim presets
hoveraim presets --all
```

### progress

Writes `progress.html`, a report of how your raw hand and your results changed day by day: streams per day, jumps
per day, results per day, maps you played more than once, and every single play. It also reads the logs in
`logs/old/`.

Each play gets measured once and then remembered, so later runs are quick, and a play stays in your history even
after its log gets deleted.

Example:

```sh
hoveraim progress
```

What you'll see: a line like `120 plays: 8 new, 112 from the cache (...). Progress report: <path>`.

### record

osu! only saves a replay when you finish a map, so the plays you fail or quit would just be missed. `hoveraim
record` grabs them from [tosu](https://github.com/tosuapp/tosu) while you play, so they count too. Keep it running
in a terminal while you play. Ctrl+C stops it.

It starts tosu if there's none running, and closes it afterwards if it was the one that started it. A tosu that's
already running works too, like the one osu-winello starts with osu!. It only reads what tosu shares, and saves it
as `plays/tosu-<date>.jsonl` in your HoverAim folder.

Where it looks for tosu: `--tosu FILE` first, then the `HOVERAIM_TOSU` variable, then `tosu` on your PATH, then
`/opt/tosu/tosu` (Linux) or `%LOCALAPPDATA%\tosu\tosu.exe` (Windows).

Useful option: `--no-tosu` never starts tosu. It only records, and waits for a tosu you start yourself.

Examples:

```sh
hoveraim record
hoveraim record --no-tosu
```

What you'll see: `starting tosu (...)` if it started one, `connected to ws://127.0.0.1:24050/websocket/v2`, and
`recording to <folder> (Ctrl+C to stop)`. To record without keeping a terminal open on Linux, check the
[FAQ](faq.md#can-i-record-without-a-terminal-open-linux).

### doctor

Checks your setup and tells you what to fix. Run it after installing, and any time something doesn't work.

It checks: OTD's settings file, that the plugin is installed, that HoverAim Logger and HoverAim Filter are on, your
osu! folder and the resolution osu! runs at, that the simulator tune uses can start, your logs and how much space
they take, tosu, and if there's a newer HoverAim out.

Example:

```sh
hoveraim doctor
```

What you'll see: one line per check. ✓ means it's fine, ! is a warning, and ✗ comes with what you need to do.

### set-osu

Remembers your osu! folder, the one with `osu!.db` in it. Usually hoveraim finds it by itself (in
`%LOCALAPPDATA%\osu!` and the registry on Windows, and in the usual Wine, Lutris and Bottles folders on Linux). Use
this when it can't find it, or when it picks the wrong one. If you don't give it a folder, a window opens so you can
pick it.

Examples:

```sh
hoveraim set-osu
hoveraim set-osu "/path/to/osu!"
```

To use another folder for just one run, pass `--osu "<folder>"` to tune, report or progress.

### clean

Deletes logs to free up space. It shows you how many files and how many MB first, and asks. By default it only
deletes unused logs, the ones `tune`, `report` or `progress` checked and found no play in. The Logger deletes those
on its own too, this just does it right now.

Useful options:

- `--all` deletes every log in the logs folder, not just the unused ones. The plays in them are gone from tune and
  report, but progress keeps the ones it already measured. `logs/old/` doesn't get touched.
- `--yes` doesn't ask first (for scripts).

It always skips the log OTD might still be writing.

Examples:

```sh
hoveraim clean
hoveraim clean --all
```

### menu

The numbered menu. It's what you get when you double-click hoveraim, open **HoverAim** from the Windows Start menu,
or run `hoveraim` with nothing after it.

At the top it shows when you last tuned (and which preset is applied), how many logs you have and how many of them
no tune checked yet, and if OpenTabletDriver is running. Under that are the commands, in the same groups as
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

Each option runs the same command as typing it, with the default options. After a tune it asks if you want to apply
a preset right away (`[b]alanced / [r]esponsive / [s]table / [n]o`). Reports open in your browser by themselves. An
error or Ctrl+C never closes the window, just press Enter and the menu comes back.

### completion

Prints a tab completion script for `bash`, `zsh`, `fish` or `powershell`. On Linux the installer already sets it up
for fish and bash. For zsh and PowerShell, see [tab completion](install.md#tab-completion).

Examples:

```sh
hoveraim completion fish > ~/.config/fish/completions/hoveraim.fish
eval "$(hoveraim completion zsh)"   # in ~/.zshrc
```
