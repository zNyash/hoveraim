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

`fit` also saves your habit curve to `~/.local/share/hoveraim/params.json`. The filter loads it on its own the next
time OTD applies settings; it only matters if you raise Habit correction and Braking weight above 0. The report (`report.html`) shows the
same table, plus what each preset measured on your plays.

## Recording failed plays (tosu)

osu! stable only saves replays for finished maps. To analyse failed/quit plays too, run the recorder while playing:

```bash
cd analysis && uv run hoveraim record
```

It starts tosu if it isn't already running (looking at `--tosu PATH`, then `$HOVERAIM_TOSU`, then `tosu` on PATH, then `/opt/tosu/tosu`), waits for it, then records until Ctrl+C. tosu runs from its own folder and logs to `~/.local/share/hoveraim/tosu.log`. On exit it stops tosu again, but only if it started it: a tosu you started yourself is left alone. `--no-tosu` only records and never starts tosu.

To record in the background instead, `scripts/install-recorder.sh` installs a systemd user service that runs `hoveraim record --no-tosu`: it idles until you start tosu yourself, then records.

It reads tosu's websocket (`ws://127.0.0.1:24050/websocket/v2`) and writes `~/.local/share/hoveraim/plays/tosu-YYYY-MM-DD.jsonl`. `hoveraim analyze` uses these for plays that have no `Data/r` replay. Analysis only: the filter never sees any of it.
