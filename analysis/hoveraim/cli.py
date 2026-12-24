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
    f = sub.add_parser("fit", help="analyze, then fit filter values and write params.json + report")
    f.add_argument("--osu", type=Path, default=DEFAULT_OSU)
    f.add_argument("--logs", type=Path, default=DEFAULT_LOGS)
    f.add_argument("--plays", type=Path, default=DEFAULT_PLAYS, help="tosu recordings (hoveraim record)")
    f.add_argument("--out", type=Path, default=DEFAULT_REPORT)
    f.add_argument("--params-out", type=Path, default=DEFAULT_PARAMS)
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


def _fit(args) -> int:
    import json

    from .fit import DEFAULT_SIM, fit, fit_habit_curve, sim_defaults
    from .report import fitted_section, write_report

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
    fitted, before, after = fit(res.good_plays, base, sim_path=sim)
    fitted["HabitCurve"] = fit_habit_curve(res.movements)
    args.params_out.parent.mkdir(parents=True, exist_ok=True)
    args.params_out.write_text(json.dumps(fitted, indent=2))
    out = write_report(res, args.out, fitted_section(base, fitted, before, after, args.params_out))
    print(f"Fitted on {len(res.good_plays)} plays. Params: {args.params_out}  Report: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
