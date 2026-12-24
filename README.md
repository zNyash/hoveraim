# HoverAim

A personal OpenTabletDriver filter for osu!, tuned from logged play.

- `src/HoverAim.Core` – log format, session logging, filter maths (no OTD dependency)
- `src/HoverAim.Plugin` – OTD plugins: **HoverAim Logger**, **HoverAim Filter**
- `src/HoverAim.Sim` – runs the filter over a log (used by the analysis)
- `analysis/` – Python: sync logs to osu! stable replays, measure aim, fit filter values, HTML report

Design: `docs/superpowers/specs/2026-12-23-hoveraim-filter-design.md`. Log format: `docs/log-format.md`.

## Tuning

The OTD sliders are the filter's settings: what you see in the UI is what runs.

1. Add **HoverAim Logger** (first) and **HoverAim Filter** in OTD and play some maps.
2. Run `cd analysis && uv run hoveraim fit`. It syncs your logs to your replays, runs the real filter over your
   own pen data and prints three presets: **responsive** (least lag), **balanced** and **stable** (steadiest).
3. Type the preset's four values into the HoverAim Filter in OTD.

Each preset is the steadiest setting (least stream wobble, shake on circles and stop distance, each counted
against smoothing off) whose added lag stays within the preset's budget: one limit for fast moves, one for slow
moves and one for the end of jumps: the final approach to each jump's circle, as the pen slows from jump speed to
20 mm/s, where braking adds its weight. Stop distance barely moves between settings, so in practice the presets
differ in stream wobble and shake. The report also shows landing overshoot (how far past the point where you stop
the cursor swings at the end of a jump); it is shown, not scored.

`fit`, `analyze` and `progress` work on several CPU threads at once. `--threads half` is the default; `--threads quarter`
leaves more room if you play while it runs, `--threads full` is fastest, and `--threads 3` picks an exact number.
The workers and the simulator run at low priority (nice 10), so osu! and the rest of the PC come first either way.
`fit` needs the simulator built (`dotnet build src/HoverAim.Sim -c Release`); rebuild it after updating.

`fit` also saves your habit curve to `~/.local/share/hoveraim/params.json`. The filter loads it on its own the next
time OTD applies settings; it only matters if you raise Habit correction and Braking weight above 0. The report (`report.html`) shows the
same table, plus what each preset measured on your plays.

### Presets and progress

Every `fit` is saved to `~/.local/share/hoveraim/fits/<date>.json`, with a copy of its report next to it.

- `uv run hoveraim presets` prints the latest fit's table again straight away, without fitting.
- `uv run hoveraim presets --all` lists every fit: its date, how many plays it used and each preset's four values.

`uv run hoveraim progress` writes `~/.local/share/hoveraim/progress.html`: how your hand (the raw pen, before the
filter) and your results changed day by day, with filter-setting changes marked, plus maps you played on more than
one day. It reads `logs/` and also `logs/old/`: logs you move there no longer count for `fit`, but they're still
your "before" here. Each play is measured once and cached in `~/.local/share/hoveraim/cache/plays/`, so the first
run is slow and later ones only measure new plays. The unstable rate is labelled by source: "replay estimate" (from
the replay's key presses, an approximation) or "tosu" (the game's own, from `hoveraim record`).

## Recording failed plays (tosu)

osu! stable only saves replays for finished maps. To analyse failed/quit plays too, run the recorder while playing:

```bash
cd analysis && uv run hoveraim record
```

It starts tosu if it isn't already running (looking at `--tosu PATH`, then `$HOVERAIM_TOSU`, then `tosu` on PATH, then `/opt/tosu/tosu`), waits for it, then records until Ctrl+C. tosu runs from its own folder and logs to `~/.local/share/hoveraim/tosu.log`. On exit it stops tosu again, but only if it started it: a tosu you started yourself is left alone. `--no-tosu` only records and never starts tosu.

To record in the background instead, `scripts/install-recorder.sh` installs a systemd user service that runs `hoveraim record --no-tosu`: it idles until you start tosu yourself, then records.

It reads tosu's websocket (`ws://127.0.0.1:24050/websocket/v2`) and writes `~/.local/share/hoveraim/plays/tosu-YYYY-MM-DD.jsonl`. `hoveraim analyze` uses these for plays that have no `Data/r` replay. Analysis only: the filter never sees any of it.
