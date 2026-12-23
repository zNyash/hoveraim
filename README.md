# HoverAim

A personal OpenTabletDriver filter for osu!, tuned from logged play.

- `src/HoverAim.Core` – log format, session logging, filter maths (no OTD dependency)
- `src/HoverAim.Plugin` – OTD plugins: **HoverAim Logger**, **HoverAim Filter**
- `src/HoverAim.Sim` – runs the filter over a log (used by the analysis)
- `analysis/` – Python: sync logs to osu! stable replays, measure aim, fit filter values, HTML report

Design: `docs/superpowers/specs/2026-12-23-hoveraim-filter-design.md`. Log format: `docs/log-format.md`.

## Recording failed plays (tosu)

osu! stable only saves replays for finished maps. To analyse failed/quit plays too, run tosu while playing and the recorder alongside it:

```bash
scripts/install-recorder.sh            # systemd user service, idles until tosu is up
# or, one-off: cd analysis && uv run hoveraim record
```

It reads tosu's websocket (`ws://127.0.0.1:24050/websocket/v2`) and writes `~/.local/share/hoveraim/plays/tosu-YYYY-MM-DD.jsonl`. `hoveraim analyze` uses these for plays that have no `Data/r` replay. Analysis only: the filter never sees any of it.
