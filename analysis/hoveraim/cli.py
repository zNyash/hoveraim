"""hoveraim command line."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__, paths
from .analyze import DEFAULT_PLAYS, AnalysisResult, analyze  # noqa: F401  (re-exported)

DATA = paths.data_dir()
DEFAULT_LOGS = DATA / "logs"
DEFAULT_REPORT = DATA / "report.html"
DEFAULT_PARAMS = DATA / "params.json"
DEFAULT_PROGRESS = DATA / "progress.html"
DEFAULT_CACHE = DATA / "cache" / "plays"
OSU_HELP = "your osu! folder, the one with osu!.db in it (default: found on its own)"


class Threads(int):
    """A worker count, with a note when the number asked for was more than the PC has."""
    note = ""


def _threads(spec: str) -> Threads:
    import os

    from .parallel import threads_from
    try:
        n = Threads(threads_from(spec))
    except ValueError as e:
        raise argparse.ArgumentTypeError(str(e)) from None
    if spec.strip().isdigit() and int(spec) > n:
        n.note = f"capped at {n}: this PC has {os.cpu_count()} CPU threads"
    return n


THREADS_HELP = ("worker processes: full, half or quarter of your CPU threads, or a number (default: half). "
                "They run at low priority, so osu! and the rest of the PC come first")


def main(argv: list[str] | None = None) -> int:
    if argv is None:
        argv = sys.argv[1:]
    if not argv and sys.stdin is not None and sys.stdin.isatty():
        from . import menu  # started with nothing to do, e.g. double-clicked: show the numbered menu
        return menu.run_menu()
    ap = argparse.ArgumentParser(prog="hoveraim")
    ap.add_argument("--version", action="version", version=f"hoveraim {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("menu", help="the numbered menu (what you get when you double-click hoveraim)")
    sub.add_parser("doctor", help="check your setup: OTD, the plugin, osu!, the simulator, logs, tosu")
    so = sub.add_parser("set-osu", help="remember your osu! folder (with no folder given, a window opens to pick it)")
    so.add_argument("path", nargs="?", type=Path, default=None, help="your osu! folder, the one with osu!.db in it")
    a = sub.add_parser("analyze", help="sync logs to replays and write the HTML report")
    a.add_argument("--osu", type=Path, default=None, help=OSU_HELP)
    a.add_argument("--logs", type=Path, default=DEFAULT_LOGS)
    a.add_argument("--plays", type=Path, default=DEFAULT_PLAYS, help="tosu recordings (hoveraim record)")
    a.add_argument("--out", type=Path, default=DEFAULT_REPORT)
    a.add_argument("--threads", type=_threads, default="half", help=THREADS_HELP)
    f = sub.add_parser("fit", help="analyze, then find three presets to type into OTD; saves the habit curve")
    f.add_argument("--osu", type=Path, default=None, help=OSU_HELP)
    f.add_argument("--logs", type=Path, default=DEFAULT_LOGS)
    f.add_argument("--plays", type=Path, default=DEFAULT_PLAYS, help="tosu recordings (hoveraim record)")
    f.add_argument("--out", type=Path, default=DEFAULT_REPORT)
    f.add_argument("--params-out", type=Path, default=DEFAULT_PARAMS, help="where the habit curve is saved")
    f.add_argument("--sim", type=Path, default=None)
    f.add_argument("--fits-dir", type=Path, default=None, help=f"where every fit is saved (default {DATA / 'fits'})")
    f.add_argument("--threads", type=_threads, default="half", help=THREADS_HELP)
    ps = sub.add_parser("presets", help="show the latest fit's presets again, without fitting")
    ps.add_argument("--all", action="store_true", help="one line per saved fit, oldest first")
    ps.add_argument("--fits-dir", type=Path, default=None, help=f"where fits are saved (default {DATA / 'fits'})")
    pg = sub.add_parser("progress", help="write a report of how your aim and results changed over time")
    pg.add_argument("--osu", type=Path, default=None, help=OSU_HELP)
    pg.add_argument("--logs", type=Path, default=DEFAULT_LOGS, help="pen logs; its old/ folder is read too")
    pg.add_argument("--plays", type=Path, default=DEFAULT_PLAYS, help="tosu recordings (hoveraim record)")
    pg.add_argument("--out", type=Path, default=DEFAULT_PROGRESS)
    pg.add_argument("--cache", type=Path, default=DEFAULT_CACHE, help="per-play measures, so each play is measured once")
    pg.add_argument("--threads", type=_threads, default="half", help=THREADS_HELP)
    rec = sub.add_parser("record", help="start tosu if it isn't running, then record play state so failed plays count too")
    rec.add_argument("--url", default=None, help="tosu websocket (default ws://127.0.0.1:24050/websocket/v2)")
    rec.add_argument("--out", type=Path, default=None, help="folder for tosu-YYYY-MM-DD.jsonl")
    rec.add_argument("--tosu", type=Path, default=None,
                     help=f"tosu executable (default: $HOVERAIM_TOSU, then tosu on PATH, then {paths.default_tosu()})")
    rec.add_argument("--no-tosu", action="store_true", help="never start tosu; only record (wait for it if it's down)")
    cl = sub.add_parser("clean", help="delete logs with no play in them (or every log with --all), after asking")
    cl.add_argument("--all", action="store_true", help="delete every log in the logs folder, not only unused ones")
    cl.add_argument("--yes", action="store_true", help="don't ask first (for scripts)")
    cl.add_argument("--logs", type=Path, default=DEFAULT_LOGS)
    args = ap.parse_args(argv)
    if args.cmd == "menu":
        from . import menu
        return menu.run_menu()
    if args.cmd == "doctor":
        from . import doctor
        return doctor.print_checks(doctor.run_checks())
    if args.cmd == "set-osu":
        return _set_osu(args.path)
    if args.cmd == "clean":
        from .logclean import run_clean
        return run_clean(args.logs, all_logs=args.all, yes=args.yes)
    if args.cmd in ("analyze", "fit", "progress"):
        cands = None
        if args.osu is not None:
            given = args.osu
            args.osu = paths.osu_dir_from_choice(given)
            if args.osu is None:
                # repr: a stray backslash or quote from the shell (--osu ~/osu\!) shows up as typed
                print(f"No osu!.db in the --osu folder {str(given)!r}: that isn't your osu! folder (the one with "
                      "osu!.exe, Songs and Replays in it).")
                cands = []
        else:
            cands = paths.osu_candidates()
            args.osu, _ = paths.locate_osu(None, candidates=cands)
        if args.osu is None and _interactive():
            from . import picker
            args.osu = picker.ask_osu_dir()
        if args.osu is None:
            print(paths.osu_not_found_message(cands) if cands else
                  'Pass your osu! folder with --osu, for example: --osu "/path/to/osu!" (or run hoveraim set-osu)')
            return 1

    if args.cmd == "analyze":
        from .report import write_report
        if args.threads.note:
            print(f"--threads {args.threads.note}.")
        res = analyze(args.osu, args.logs, args.plays, threads=args.threads)
        _mark_unused(args.logs, res)
        out = write_report(res, args.out)
        if not res.good_plays:
            from .analyze import explain_no_plays
            print(explain_no_plays(res))
        print(f"{len(res.good_plays)} plays used, {len(res.plays) - len(res.good_plays)} flagged, "
              f"{len(res.skipped)} skipped. Report: {out}")
    elif args.cmd == "record":
        from . import recorder
        return recorder.run_record(args.url or recorder.DEFAULT_URL, args.out or recorder.DEFAULT_DIR,
                                   launch=not args.no_tosu, tosu=args.tosu)
    elif args.cmd == "fit":
        return _fit(args)
    elif args.cmd == "presets":
        return _presets(args)
    elif args.cmd == "progress":
        return _progress(args)
    return 0


def _mark_unused(logs_dir: Path, res) -> None:
    """Lists the logs analyze found no play in, for the plugin to delete (see logclean)."""
    from .logclean import mark_unused
    names = [p.name for p in getattr(res, "unused_logs", [])]
    if names:
        mark_unused(logs_dir, names)


def _interactive() -> bool:
    """Someone is there to answer: a terminal, or the numbered menu."""
    from . import menu
    if menu.running:
        return True
    try:
        return bool(sys.stdin is not None and sys.stdin.isatty())
    except (AttributeError, ValueError, OSError):
        return False


def _set_osu(path: Path | None) -> int:
    from . import picker
    if path is not None:
        found = paths.osu_dir_from_choice(path)
        if found is None:
            print(f"No osu!.db in {path} (or the folder above it): that isn't your osu! folder. "
                  "It's the folder with osu!.exe, Songs and Replays in it.")
            return 1
        paths.save_osu_dir(found)
        print(f"Saved: {found} (change it with --osu or hoveraim set-osu)")
        return 0
    if not _interactive():
        print('Give the folder: hoveraim set-osu "/path/to/osu!" (the folder with osu!.db in it)')
        return 1
    current = paths.remembered_osu_value()
    if current:
        print(f"Current osu! folder: {current}")
    found = picker.ask_osu_dir(reason="Choose your osu! folder")
    if found is None:
        print("Nothing changed.")
        return 1
    return 0


PRESET_ROWS = [("ShakeSmoothingHz", "Shake smoothing (Hz)", "{:.1f}"), ("SpeedRelease", "Speed release", "{:.2f}"),
               ("BrakingWeight", "Braking weight", "{:.2f}"), ("StreamSteadiness", "Stream steadiness", "{:.2f}")]
METRIC_ROWS = [("lag_fast_ms", "Added lag, fast (ms)", "{:.1f}"), ("lag_slow_ms", "Added lag, slow (ms)", "{:.1f}"),
               ("lag_decel_ms", "Lag at jump end (ms)", "{:.1f}"),
               ("lag_start_ms", "Added lag, starts (ms)", "{:.1f}"),
               ("jitter_hold_mm", "Shake on circles (mm)", "{:.4f}"),
               ("stream_wobble_mm", "Stream wobble (mm)", "{:.4f}"),
               ("stop_error_osupx", "Stop distance (osu!px)", "{:.2f}"),
               ("jump_overshoot_mm", "Landing overshoot (mm)", "{:.2f}")]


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


def _preset_values(params: dict | None) -> str:
    if params is None:
        return "–"
    return "/".join(fmt.format(params[k]) if isinstance(params.get(k), (int, float)) else "–"
                    for k, _, fmt in PRESET_ROWS)


def _presets(args) -> int:
    from .history import DEFAULT_FITS, as_presets, load_fits, play_entries, when_label

    fits = load_fits(args.fits_dir or DEFAULT_FITS)
    if not fits:
        print("No fits yet: run hoveraim fit first.")
        return 0
    if args.all:
        for f in fits:
            cells = "  ".join(f"{name} {_preset_values(p)}" for name, (p, _) in as_presets(f).items())
            print(f"{when_label(f)}  {len(play_entries(f))} plays  {cells}")
        return 0
    f = fits[-1]
    print(f"Fit from {when_label(f)} on {len(play_entries(f))} plays:\n")
    print(format_presets(as_presets(f)))
    return 0


def _progress(args) -> int:
    from .playrecord import PlayCache
    from .progress import collect, write_progress

    if args.threads.note:
        print(f"--threads {args.threads.note}.")
    st: dict = {}
    records = collect(args.osu, args.logs, args.plays, PlayCache(args.cache), stats=st, threads=args.threads)
    if "res" in st:
        _mark_unused(args.logs, st["res"])
    out = write_progress(records, args.out)
    if not records and "res" in st:
        from .analyze import explain_no_plays
        print(explain_no_plays(st["res"], st.get("cached_failed", 0)))
    print(f"{len(records)} plays: {st['new']} new, {st['cached']} from the cache "
          f"({st['flagged']} could not be synced, {st['skipped']} skipped). Progress report: {out}")
    return 0


def _fit(args) -> int:
    import json

    from .fit import (DEFAULT_SIM, fit_habit_curve_sim, fit_presets, habit_fit_params, habit_groups, habit_points,
                      make_evaluator, sim_defaults)
    from .progress_line import Progress, format_timings
    from .report import presets_section, write_report

    import subprocess

    from .fit import DOTNET_HINT, sim_start_error

    sim = args.sim or DEFAULT_SIM
    if not sim.exists():
        print(f"HoverAim.Sim not found at {sim}. Build it: dotnet build -c Release (or set HOVERAIM_SIM)")
        return 1
    try:
        base = sim_defaults(sim)
    except subprocess.CalledProcessError as e:
        print(sim_start_error(e.stderr or "") or f"HoverAim.Sim failed to start (exit code {e.returncode}): "
              f"{(e.stderr or '').strip()[-300:]}")
        return 1
    except OSError as e:
        print(f"HoverAim.Sim could not start ({e}). {DOTNET_HINT}")
        return 1
    note = f", {args.threads.note}" if getattr(args.threads, "note", "") else ""
    print(f"Using {args.threads} worker{'s' if args.threads != 1 else ''} at low priority (--threads{note}).")
    progress = Progress()
    progress.phase("analyze")
    res = analyze(args.osu, args.logs, args.plays, threads=args.threads)
    _mark_unused(args.logs, res)
    if not res.good_plays:
        progress.finish()
        from .analyze import explain_no_plays
        print(explain_no_plays(res))
        write_report(res, args.out)
        return 1
    progress.phase("loading plays", plays=len(res.good_plays))
    # one set of simulators for the presets and the curve
    ev = make_evaluator(res.good_plays, sim, args.threads, progress=progress)
    try:
        presets = fit_presets(res.good_plays, base, evaluate=ev, sim_path=sim, threads=args.threads,
                              progress=progress)
        dists = ev.habit_distances()
        edges = habit_groups(dists)
        medians, counts = habit_points(dists, edges)
        curve = fit_habit_curve_sim(ev, edges, medians, habit_fit_params(base, presets), progress=progress)
    except KeyboardInterrupt:
        ev.terminate()
        progress.finish()
        print("\nStopped: nothing was saved.")
        return 130
    except BaseException:
        ev.terminate()
        progress.finish()
        raise
    finally:
        ev.close()
    progress.finish()
    timings = progress.timings()
    args.params_out.parent.mkdir(parents=True, exist_ok=True)
    args.params_out.write_text(json.dumps({"HabitCurve": curve}, indent=2))
    counts = [int(c) for c in counts] if len(edges) >= 2 else None
    out = write_report(res, args.out, presets_section(base, presets, curve, args.params_out, counts, timings))
    print(f"Fitted on {len(res.good_plays)} plays. Pick a preset and type its values into OTD (HoverAim Filter):\n")
    print(format_presets(presets))
    if counts is None:
        print(f"\nOnly {len(dists)} jumps measured: the habit curve needs at least 300, so it stays flat (x1).")
    else:
        pts = ", ".join(f"{p['TravelMm']:.0f} mm x{p['Multiplier']:.2f}" for p in curve)
        print(f"\nHabit curve from {len(dists)} jumps: {pts}.")
    print(f"Habit curve saved to {args.params_out} (the filter loads it on its own, next time OTD applies settings). "
          f"It does nothing unless Habit correction and Braking weight are above 0 (both are 0 by default). "
          f"Report: {out}")
    print("\nTime per phase:\n" + format_timings(timings))
    from datetime import datetime

    from .history import DEFAULT_FITS, save_fit
    from .playrecord import play_key
    saved = save_fit(args.fits_dir or DEFAULT_FITS, presets, curve, [{"key": play_key(p), "logs": [Path(lp).name for lp in p.log.paths]} for p in res.good_plays], out,
                     datetime.now(), timings=timings)
    print(f"Fit saved to {saved} (see it again any time with: hoveraim presets)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
