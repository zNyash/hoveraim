"""hoveraim command line."""
from __future__ import annotations

import argparse
from pathlib import Path

from .analyze import DEFAULT_PLAYS, AnalysisResult, analyze  # noqa: F401  (re-exported)

HOME = Path.home()
DEFAULT_OSU = HOME / "Games" / "osu!"
DEFAULT_LOGS = HOME / ".local" / "share" / "hoveraim" / "logs"
DEFAULT_REPORT = HOME / ".local" / "share" / "hoveraim" / "report.html"
DEFAULT_PARAMS = HOME / ".local" / "share" / "hoveraim" / "params.json"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="hoveraim")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("analyze", help="sync logs to replays and write the HTML report")
    a.add_argument("--osu", type=Path, default=DEFAULT_OSU)
    a.add_argument("--logs", type=Path, default=DEFAULT_LOGS)
    a.add_argument("--plays", type=Path, default=DEFAULT_PLAYS, help="tosu recordings (hoveraim record)")
    a.add_argument("--out", type=Path, default=DEFAULT_REPORT)
    f = sub.add_parser("fit", help="analyze, then find three presets to type into OTD; saves the habit curve")
    f.add_argument("--osu", type=Path, default=DEFAULT_OSU)
    f.add_argument("--logs", type=Path, default=DEFAULT_LOGS)
    f.add_argument("--plays", type=Path, default=DEFAULT_PLAYS, help="tosu recordings (hoveraim record)")
    f.add_argument("--out", type=Path, default=DEFAULT_REPORT)
    f.add_argument("--params-out", type=Path, default=DEFAULT_PARAMS, help="where the habit curve is saved")
    f.add_argument("--sim", type=Path, default=None)
    rec = sub.add_parser("record", help="start tosu if it isn't running, then record play state so failed plays count too")
    rec.add_argument("--url", default=None, help="tosu websocket (default ws://127.0.0.1:24050/websocket/v2)")
    rec.add_argument("--out", type=Path, default=None, help="folder for tosu-YYYY-MM-DD.jsonl")
    rec.add_argument("--tosu", type=Path, default=None,
                     help="tosu executable (default: $HOVERAIM_TOSU, then tosu on PATH, then /opt/tosu/tosu)")
    rec.add_argument("--no-tosu", action="store_true", help="never start tosu; only record (wait for it if it's down)")
    args = ap.parse_args(argv)

    if args.cmd == "analyze":
        from .report import write_report
        res = analyze(args.osu, args.logs, args.plays)
        out = write_report(res, args.out)
        print(f"{len(res.good_plays)} plays used, {len(res.plays) - len(res.good_plays)} flagged, "
              f"{len(res.skipped)} skipped. Report: {out}")
    elif args.cmd == "record":
        from . import recorder
        return recorder.run_record(args.url or recorder.DEFAULT_URL, args.out or recorder.DEFAULT_DIR,
                                   launch=not args.no_tosu, tosu=args.tosu)
    elif args.cmd == "fit":
        return _fit(args)
    return 0


PRESET_ROWS = [("ShakeSmoothingHz", "Shake smoothing (Hz)", "{:.1f}"), ("SpeedRelease", "Speed release", "{:.2f}"),
               ("BrakingWeight", "Braking weight", "{:.2f}"), ("StreamSteadiness", "Stream steadiness", "{:.2f}")]
METRIC_ROWS = [("lag_fast_ms", "Added lag, fast (ms)", "{:.1f}"), ("lag_slow_ms", "Added lag, slow (ms)", "{:.1f}"),
               ("jitter_hold_mm", "Shake on circles (mm)", "{:.4f}"),
               ("stream_wobble_mm", "Stream wobble (mm)", "{:.4f}")]


def format_presets(presets: dict) -> str:
    """Plain-text table: one column per preset, slider values first, then what they measured."""
    names = list(presets)
    w = 24
    lines = ["".ljust(w) + "".join(n.ljust(w) for n in names)]
    for rows, src in ((PRESET_ROWS, 0), (METRIC_ROWS, 1)):
        for key, label, fmt in rows:
            cells = []
            for n in names:
                params, metrics = presets[n]
                if params is None:
                    cells.append("–*".ljust(w))
                    continue
                v = (params, metrics)[src].get(key)
                ok = isinstance(v, (int, float)) and v == v
                cells.append((fmt.format(v) if ok else "–").ljust(w))
            lines.append(label.ljust(w) + "".join(cells))
        if src == 0:
            lines.append("")
    if any(p is None for p, _ in presets.values()):
        lines += ["", "* no setting met this budget"]
    return "\n".join(lines)


def _fit(args) -> int:
    import json

    from .fit import DEFAULT_SIM, fit_habit_curve, fit_presets, sim_defaults
    from .report import presets_section, write_report

    sim = args.sim or DEFAULT_SIM
    if not sim.exists():
        print(f"HoverAim.Sim not found at {sim}. Build it: dotnet build -c Release")
        return 1
    res = analyze(args.osu, args.logs, args.plays)
    if not res.good_plays:
        print("No synced plays yet: play some maps with the HoverAim Logger on, then run again.")
        write_report(res, args.out)
        return 1
    base = sim_defaults(sim)
    presets = fit_presets(res.good_plays, base, sim_path=sim)
    curve = fit_habit_curve(res.movements)
    args.params_out.parent.mkdir(parents=True, exist_ok=True)
    args.params_out.write_text(json.dumps({"HabitCurve": curve}, indent=2))
    out = write_report(res, args.out, presets_section(base, presets, curve, args.params_out))
    print(f"Fitted on {len(res.good_plays)} plays. Pick a preset and type its values into OTD (HoverAim Filter):\n")
    print(format_presets(presets))
    print(f"\nHabit curve saved to {args.params_out} (the filter loads it on its own, next time OTD applies settings). Report: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
