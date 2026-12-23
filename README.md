# HoverAim

A personal OpenTabletDriver filter for osu!, tuned from logged play.

- `src/HoverAim.Core` – log format, session logging, filter maths (no OTD dependency)
- `src/HoverAim.Plugin` – OTD plugins: **HoverAim Logger**, **HoverAim Filter**
- `src/HoverAim.Sim` – runs the filter over a log (used by the analysis)
- `analysis/` – Python: sync logs to osu! stable replays, measure aim, fit filter values, HTML report

Design: `docs/superpowers/specs/2026-12-23-hoveraim-filter-design.md`. Log format: `docs/log-format.md`.
