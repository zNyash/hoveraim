"""hoveraim command line.

One table (COMMANDS) drives the grouped help, the typo hints and the shell completion. Old names (ALIASES) still
work but are not listed anywhere.
"""
from __future__ import annotations

import argparse
import difflib
import sys
from pathlib import Path

from . import __version__, paths
from .settings import PRESET_NAMES

DATA = paths.data_dir()
DEFAULT_LOGS = DATA / "logs"
DEFAULT_REPORT = DATA / "report.html"
DEFAULT_PROGRESS = DATA / "progress.html"
DEFAULT_CACHE = DATA / "cache" / "plays"
DEFAULT_PLAYS = DATA / "plays"  # the same folder as analyze.DEFAULT_PLAYS, without importing numpy for -h
OSU_HELP = "your osu! folder, the one with osu!.db in it (default: found on its own)"
SHELLS = ("bash", "zsh", "fish", "powershell")

# (group, command, one-line help), in the order help, the menu and completion show them
COMMANDS: list[tuple[str, str, str]] = [
    ("Tune and see", "tune", "Tune the filter to your plays: three presets, saved and shown in the report"),
    ("Tune and see", "apply", "Put a tuned preset into OpenTabletDriver (with a backup; --undo steps back)"),
    ("Tune and see", "report", "Write the HTML report of your plays (keeps the latest tune's presets)"),
    ("Tune and see", "presets", "Show the saved presets again, without tuning"),
    ("Tune and see", "progress", "Write a report of how your aim and results changed over time"),
    ("Record", "record", "Record play state from tosu while you play, so failed plays count too"),
    ("Setup", "doctor", "Check your setup: OTD, the plugin, osu!, the simulator, logs, tosu"),
    ("Setup", "set-osu", "Remember your osu! folder"),
    ("Setup", "clean", "Delete logs with no play in them (every log with --all), after asking"),
    ("Setup", "menu", "The numbered menu (what double-clicking hoveraim shows)"),
    ("Setup", "completion", "Print a tab-completion script for bash, zsh, fish or PowerShell"),
]
ALIASES = {"fit": "tune", "analyze": "report"}  # old names: they work, they are not listed


def analyze(*args, **kwargs):
    """analyze.analyze, imported when a command needs it (numpy and scipy are slow to load). Tests patch this name."""
    from .analyze import analyze as run
    return run(*args, **kwargs)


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


class _Help(argparse.RawDescriptionHelpFormatter):
    """Keeps the examples as written and adds "(default: …)" to options whose help doesn't say it already."""

    def _get_help_string(self, action):
        h = action.help or ""
        if "default" in h.lower() or not action.option_strings:
            return h
        d = action.default
        if d is None or d is False or d is argparse.SUPPRESS or d == []:
            return h
        return h + " (default: %(default)s)"


def _command_list() -> str:
    w = max(len(n) for _, n, _ in COMMANDS) + 2
    out, group = [], None
    for g, name, text in COMMANDS:
        if g != group:
            out.append(("\n" if group else "") + f"{g}:")
            group = g
        out.append(f"  {name.ljust(w)}{text}")
    return "\n".join(out)


TOP_EPILOG = ('Run "hoveraim COMMAND -h" for a command\'s options and examples. With no command, hoveraim shows '
              "the numbered menu.")


def _examples(*lines: str) -> str:
    return "Examples:\n" + "\n".join(f"  {ln}" for ln in lines)


def build_parser() -> argparse.ArgumentParser:
    """The whole command line (help, completion and tests use it). Each command also answers to its old name."""
    ap = argparse.ArgumentParser(
        prog="hoveraim", usage="hoveraim [-h] [--version] COMMAND [options]", formatter_class=_Help,
        description="Tune the HoverAim filter for OpenTabletDriver to your own osu! plays.\n\n" + _command_list(),
        epilog=TOP_EPILOG)
    ap.add_argument("--version", action="version", version=f"hoveraim {__version__}", help="show the version")
    sub = ap.add_subparsers(dest="cmd", required=True, metavar="COMMAND", help=argparse.SUPPRESS)
    olds = {new: [old] for old, new in ALIASES.items()}
    helps = {name: text for _, name, text in COMMANDS}

    def cmd(name: str, *examples: str) -> argparse.ArgumentParser:
        return sub.add_parser(name, aliases=olds.get(name, []), prog=f"hoveraim {name}", help=helps[name],
                              description=helps[name] + ".",
                              epilog=_examples(*examples), formatter_class=_Help)

    def plays_options(p, out_default, out_help):
        p.add_argument("--osu", type=Path, default=None, metavar="FOLDER", help=OSU_HELP)
        p.add_argument("--logs", type=Path, default=DEFAULT_LOGS, metavar="FOLDER", help="the HoverAim pen logs folder")
        p.add_argument("--plays", type=Path, default=DEFAULT_PLAYS, metavar="FOLDER",
                       help="tosu recordings (hoveraim record)")
        p.add_argument("--out", type=Path, default=out_default, metavar="FILE", help=out_help)
        p.add_argument("--threads", type=_threads, default="half", metavar="N", help=THREADS_HELP)
        p.add_argument("--no-open", action="store_true",
                       help="don't open the report in your browser (HOVERAIM_NO_OPEN=1 does the same)")

    fits_help = f"where every tune is saved (default: {DATA / 'fits'})"
    t = cmd("tune", "hoveraim tune", "hoveraim tune --preset balanced --no-braking")
    plays_options(t, DEFAULT_REPORT, "the HTML report to write")
    t.add_argument("--sim", type=Path, default=None, metavar="FILE", help="the HoverAim.Sim program (default: found on its own)")
    t.add_argument("--fits-dir", type=Path, default=None, metavar="FOLDER", help=fits_help)
    t.add_argument("--no-braking", action="store_true",
                   help="tune with Braking weight locked at 0 (one search per preset instead of two)")
    t.add_argument("--no-stream-steadiness", dest="no_stream", action="store_true",
                   help="tune with Stream steadiness locked at 0")
    t.add_argument("--fresh", action="store_true",
                   help="tune again even when nothing changed, and read every play again (skips the caches)")
    t.add_argument("--preset", action="append", choices=PRESET_NAMES, default=None, metavar="NAME",
                   help="tune only this preset: responsive, balanced or stable (repeat for more; default: all three)")

    a = cmd("apply", "hoveraim apply balanced", "hoveraim apply --undo")
    a.add_argument("preset", nargs="?", choices=PRESET_NAMES, default=None, metavar="PRESET",
                   help="responsive, balanced or stable, from the newest tune that has it")
    a.add_argument("--undo", action="store_true", help="put back OTD's settings from before the last apply")
    a.add_argument("--fit", dest="fit_file", type=Path, default=None, metavar="FILE",
                   help="take the preset from this saved tune (a .json in the tunes folder) instead")
    a.add_argument("--fits-dir", type=Path, default=None, metavar="FOLDER", help=fits_help)
    a.add_argument("--otd-settings", type=Path, default=None, metavar="FILE",
                   help=f"OpenTabletDriver's settings.json (default: {paths.otd_settings()})")

    r = cmd("report", "hoveraim report", "hoveraim report --out ~/report.html")
    plays_options(r, DEFAULT_REPORT, "the HTML report to write")
    r.add_argument("--fits-dir", type=Path, default=None, metavar="FOLDER", help=f"saved tunes, for the preset cards (default: {DATA / 'fits'})")
    r.add_argument("--fresh", action="store_true", help="read every play again instead of using the cache")

    ps = cmd("presets", "hoveraim presets", "hoveraim presets --all")
    ps.add_argument("--all", action="store_true", help="one line per saved tune, oldest first")
    ps.add_argument("--fits-dir", type=Path, default=None, metavar="FOLDER", help=fits_help)

    pg = cmd("progress", "hoveraim progress")
    plays_options(pg, DEFAULT_PROGRESS, "the HTML progress report to write")
    pg.add_argument("--cache", type=Path, default=DEFAULT_CACHE, metavar="FOLDER",
                    help="per-play measures, so each play is measured once")

    rec = cmd("record", "hoveraim record", "hoveraim record --no-tosu")
    rec.add_argument("--url", default=None, help="tosu websocket (default: ws://127.0.0.1:24050/websocket/v2)")
    rec.add_argument("--out", type=Path, default=None, metavar="FOLDER", help="folder for tosu-YYYY-MM-DD.jsonl")
    rec.add_argument("--tosu", type=Path, default=None, metavar="FILE",
                     help=f"tosu executable (default: $HOVERAIM_TOSU, then tosu on PATH, then {paths.default_tosu()})")
    rec.add_argument("--no-tosu", action="store_true", help="never start tosu; only record (wait for it if it's down)")

    cmd("doctor", "hoveraim doctor")
    so = cmd("set-osu", "hoveraim set-osu", 'hoveraim set-osu "/path/to/osu!"')
    so.add_argument("path", nargs="?", type=Path, default=None, metavar="FOLDER",
                    help="your osu! folder, the one with osu!.db in it (with none given, a window opens to pick it)")
    cl = cmd("clean", "hoveraim clean", "hoveraim clean --all")
    cl.add_argument("--all", action="store_true", help="delete every log in the logs folder, not only unused ones")
    cl.add_argument("--yes", action="store_true", help="don't ask first (for scripts)")
    cl.add_argument("--logs", type=Path, default=DEFAULT_LOGS, metavar="FOLDER", help="the HoverAim pen logs folder")
    cmd("menu", "hoveraim menu")
    co = cmd("completion", "hoveraim completion fish > ~/.config/fish/completions/hoveraim.fish",
             'eval "$(hoveraim completion zsh)"   # in ~/.zshrc')
    co.add_argument("shell", choices=SHELLS, metavar="SHELL", help="bash, zsh, fish or powershell")
    return ap


def _unknown_command(word: str) -> int:
    names = [n for _, n, _ in COMMANDS] + list(ALIASES)
    close = difflib.get_close_matches(word, names, n=1, cutoff=0.6)
    hint = f" Did you mean '{ALIASES.get(close[0], close[0])}'?" if close else ""
    print(f"hoveraim: unknown command '{word}'.{hint}\n", file=sys.stderr)
    print("usage: hoveraim [-h] [--version] COMMAND [options]\n\n" + _command_list(), file=sys.stderr)
    return 2


def main(argv: list[str] | None = None) -> int:
    if argv is None:
        argv = sys.argv[1:]
    if not argv and sys.stdin is not None and sys.stdin.isatty():
        from . import menu  # started with nothing to do, e.g. double-clicked: show the numbered menu
        return menu.run_menu()
    if argv and not argv[0].startswith("-") and argv[0] not in {n for _, n, _ in COMMANDS} | set(ALIASES):
        return _unknown_command(argv[0])
    args = build_parser().parse_args(argv)
    args.cmd = ALIASES.get(args.cmd, args.cmd)
    if args.cmd not in ("menu", "completion"):  # the menu checks on its own
        from . import update
        if update.maybe_offer_update(args.cmd) == 0:
            return 0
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
    if args.cmd == "completion":
        from .completion import script
        sys.stdout.write(script(args.shell, build_parser()))
        return 0
    if args.cmd == "apply":
        if not args.undo and args.preset is None:
            print("Name a preset: hoveraim apply balanced (or responsive, stable). To step back: hoveraim apply --undo")
            return 2
        return apply_preset(args.preset, undo=args.undo, fit_file=args.fit_file, settings=args.otd_settings,
                            fits_dir=args.fits_dir)
    if args.cmd == "presets":
        return _presets(args)
    if args.cmd == "record":
        from . import recorder
        return recorder.run_record(args.url or recorder.DEFAULT_URL, args.out or recorder.DEFAULT_DIR,
                                   launch=not args.no_tosu, tosu=args.tosu)
    # report, tune and progress read your plays: find the osu! folder first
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
    if args.cmd == "report":
        return _report(args)
    if args.cmd == "tune":
        return _tune(args)
    return _progress(args)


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


def _tty() -> bool:
    try:
        return bool(sys.stdin is not None and sys.stdin.isatty() and sys.stdout is not None and sys.stdout.isatty())
    except (AttributeError, ValueError, OSError):
        return False


def _open_report(args, out: Path) -> None:
    """Opens the written report in the default browser, only for someone at a terminal: never in scripts or
    pipes, with --no-open or HOVERAIM_NO_OPEN, inside the menu (it opens reports itself), or on Linux without a
    desktop. Called after everything else is printed, so the browser never hides what the command said."""
    import os

    from . import browser, menu
    if getattr(args, "no_open", False) or os.environ.get("HOVERAIM_NO_OPEN", "").strip() not in ("", "0"):
        return
    if menu.running or not _tty():
        return
    if sys.platform.startswith("linux") and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return  # no desktop to show a browser on (ssh, a console)
    browser.open_in_browser(out)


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


def _progress(args) -> int:
    from .playrecord import PlayCache
    from .progress import collect, write_progress

    if args.threads.note:
        print(f"--threads {args.threads.note}.")
    st: dict = {}
    records = collect(args.osu, args.logs, args.plays, PlayCache(args.cache), stats=st, threads=args.threads,
                      analysis_cache=_analysis_cache(args))
    if "res" in st:
        _mark_unused(args.logs, st["res"])
    out = write_progress(records, args.out)
    if not records and "res" in st:
        from .analyze import explain_no_plays
        print(explain_no_plays(st["res"], st.get("cached_failed", 0)))
    print(f"{len(records)} plays: {st['new']} new, {st['cached']} from the cache "
          f"({st['flagged']} could not be synced, {st['skipped']} skipped). Progress report: {out}")
    _open_report(args, out)
    return 0




def _latest_presets_section(fits_dir: Path | None) -> str:
    """The report's preset cards from the saved tunes (each preset from the newest tune that has it); "" if none."""
    from . import history
    latest = history.latest_presets(history.load_fits(fits_dir or history.DEFAULT_FITS))
    if not latest:
        return ""
    from .fit import BASE_DEFAULTS
    from .report import presets_section
    return presets_section(BASE_DEFAULTS, {n: (p, m) for n, (p, m, _, _) in latest.items()}, None,
                           {n: ns for n, (_, _, ns, _) in latest.items()})


def _analysis_cache(args):
    """The per-play cache in DATA/cache/analysis; with --fresh nothing is read from it, but it is still filled."""
    from .analysis_cache import AnalysisCache
    return AnalysisCache(DATA / "cache" / "analysis", read=not getattr(args, "fresh", False))


def _report(args) -> int:
    from .report import write_report
    if args.threads.note:
        print(f"--threads {args.threads.note}.")
    res = analyze(args.osu, args.logs, args.plays, threads=args.threads, cache=_analysis_cache(args))
    _mark_unused(args.logs, res)
    out = write_report(res, args.out, _latest_presets_section(args.fits_dir))
    if not res.good_plays:
        from .analyze import explain_no_plays
        print(explain_no_plays(res))
    print(f"{len(res.good_plays)} plays used, {len(res.plays) - len(res.good_plays)} flagged, "
          f"{len(res.skipped)} skipped. Report: {out}")
    _open_report(args, out)
    return 0


def _notes_text(notes: dict[str, list[str]]) -> str:
    lines = [f"  {name}: {n}" for name, ns in notes.items() for n in ns]
    return ("Notes:\n" + "\n".join(lines)) if lines else ""


def _apply_hint(names: list[str]) -> str:
    """"To use one: hoveraim apply balanced (or responsive, stable)" for the presets that have a setting."""
    if not names:
        return "No preset met its lag budget, so there is nothing to apply."
    first = "balanced" if "balanced" in names else names[0]
    others = [n for n in names if n != first]
    return f"To use one: hoveraim apply {first}" + (f" (or {', '.join(others)})" if others else "")


def _presets(args) -> int:
    from . import history
    from .history import as_presets, latest_presets, load_fits, play_entries, when_label

    fits = load_fits(args.fits_dir or history.DEFAULT_FITS)
    if not fits:
        print("No tunes yet: run hoveraim tune first.")
        return 0
    if args.all:
        for f in fits:
            cells = "  ".join(f"{name} {_preset_values(p)}" for name, (p, _) in as_presets(f).items())
            print(f"{when_label(f)}  {len(play_entries(f))} plays  {cells}")
        return 0
    latest = latest_presets(fits)
    if not latest:
        f = fits[-1]
        print(f"Tune from {when_label(f)} on {len(play_entries(f))} plays:\n")
        print(format_presets(as_presets(f)))
        return 0
    sources = {f["path"]: f for _, _, _, f in latest.values()}
    if len(sources) == 1:
        (f,) = sources.values()
        print(f"Tune from {when_label(f)} on {len(play_entries(f))} plays:\n")
    else:
        print("Each preset comes from the newest tune that has it:")
        for name, (_, _, _, f) in latest.items():
            print(f"  {name}: tune from {when_label(f)} on {len(play_entries(f))} plays")
        print()
    print(format_presets({n: (p, m) for n, (p, m, _, _) in latest.items()}))
    notes = _notes_text({n: ns for n, (_, _, ns, _) in latest.items()})
    if notes:
        print("\n" + notes)
    print("\n" + _apply_hint(list(latest)))
    return 0


def _play_entries(plays) -> list[dict]:
    from .playrecord import play_key
    return [{"key": play_key(p), "logs": [Path(lp).name for lp in p.log.paths]} for p in plays]


def _tune(args) -> int:
    import subprocess

    from .fit import DEFAULT_SIM, DOTNET_HINT, fit_presets, make_evaluator, sim_defaults, sim_start_error
    from .progress_line import Progress, format_timings
    from .report import presets_section, write_report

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
    res = analyze(args.osu, args.logs, args.plays, threads=args.threads, cache=_analysis_cache(args))
    _mark_unused(args.logs, res)
    if not res.good_plays:
        progress.finish()
        from .analyze import explain_no_plays
        print(explain_no_plays(res))
        _open_report(args, write_report(res, args.out))
        return 1
    from . import history
    from .analysis_cache import code_version
    import json

    from .fit import sim_stamp, tune_input_key
    fits_dir = args.fits_dir or history.DEFAULT_FITS
    options = {"only": sorted(set(args.preset or [])), "no_braking": bool(args.no_braking),
               "no_stream": bool(args.no_stream), "sim": sim_stamp(sim),
               "base": json.dumps(base, sort_keys=True, default=str)}
    input_key = tune_input_key(res.good_plays, options, code_version())
    if not args.fresh:
        fits = history.load_fits(fits_dir)
        if fits and fits[-1].get("input_key") == input_key:
            progress.finish()
            return _show_tune_again(res, args, base, fits[-1])
    progress.phase("loading plays", plays=len(res.good_plays))
    notes: dict[str, list[str]] = {}
    # one set of simulators for every preset
    ev = make_evaluator(res.good_plays, sim, args.threads, progress=progress)
    try:
        presets = fit_presets(res.good_plays, base, evaluate=ev, sim_path=sim, threads=args.threads,
                              progress=progress, no_braking=args.no_braking, no_stream=args.no_stream,
                              only=args.preset, notes=notes)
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
    notes = {n: notes.get(n, []) for n in presets}
    out = write_report(res, args.out, presets_section(base, presets, timings, notes))
    print(f"Tuned on {len(res.good_plays)} plays:\n")
    print(format_presets(presets))
    if _notes_text(notes):
        print("\n" + _notes_text(notes))
    print(f"\nReport: {out}")
    print("\nTime per phase:\n" + format_timings(timings))
    from datetime import datetime
    saved = history.save_fit(fits_dir, presets, _play_entries(res.good_plays), out,
                             datetime.now(), timings=timings, notes=notes, input_key=input_key)
    print(f"Tune saved to {saved} (see it again any time with: hoveraim presets)\n")
    print(_apply_hint([n for n, (p, _) in presets.items() if p is not None]))
    _open_report(args, out)
    return 0


def _show_tune_again(res, args, base: dict, fit: dict) -> int:
    """The newest saved tune had exactly these inputs: write the report with its presets and print them again."""
    from .history import as_presets, preset_notes, when_label
    from .report import presets_section, write_report
    presets = as_presets(fit)
    notes = {n: preset_notes(fit).get(n, []) for n in presets}
    print(f"Nothing changed since your tune of {when_label(fit)}: showing it again (use --fresh for a new run).")
    out = write_report(res, args.out, presets_section(base, presets, fit.get("timings"), notes))
    print(f"Tuned on {len(res.good_plays)} plays:\n")
    print(format_presets(presets))
    if _notes_text(notes):
        print("\n" + _notes_text(notes))
    print(f"\nReport: {out}")
    print(f"\nThis tune is saved in {fit['path']} (see it again any time with: hoveraim presets)\n")
    print(_apply_hint([n for n, (p, _) in presets.items() if p is not None]))
    _open_report(args, out)
    return 0


APPLY_ROWS = [("ShakeSmoothingHz", "Shake smoothing", "{:.2f} Hz"), ("SpeedRelease", "Speed release", "{:.2f}"),
              ("BrakingWeight", "Braking weight", "{:.2f}"), ("StreamSteadiness", "Stream steadiness", "{:.2f}")]
APPLIED = {
    "applied live": "OpenTabletDriver is using them now (applied live).",
    "restarted the OTD service": "OpenTabletDriver is using them now (restarted the OTD service).",
    "restarted the OTD daemon": "OpenTabletDriver is using them now (restarted the OTD daemon).",
    "not running": "OpenTabletDriver isn't running; it will use these when it starts.",
}
UX_STALE = "OpenTabletDriver's window still shows the old values: reopen it before pressing Save there."


def _pick_preset(name: str, fit_file: Path | None, fits_dir: Path | None, say) -> tuple[dict, dict] | None:
    """(params, the saved tune it comes from) for `name`, or None after saying why."""
    import json

    from . import history
    if fit_file is not None:
        try:
            fit = json.loads(Path(fit_file).read_text(encoding="utf-8"))
            params = history.as_presets(fit).get(name, (None, {}))[0]
            history.when_label(fit)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            say(f"Can't read the saved tune {fit_file}.")
            return None
        if params is None:
            say(f"The tune {fit_file} has no {name} preset.")
            return None
        fit["path"] = str(fit_file)
        return params, fit
    latest = history.latest_presets(history.load_fits(fits_dir or history.DEFAULT_FITS))
    if name not in latest:
        say(f"No saved tune has the {name} preset. Run: hoveraim tune")
        return None
    params, _, _, fit = latest[name]
    return params, fit


def apply_preset(name: str | None, *, undo: bool = False, fit_file: Path | None = None,
                 settings: Path | None = None, runner=None, out=None, fits_dir: Path | None = None) -> int:
    """Puts a tuned preset into OpenTabletDriver's settings (after a backup) and makes OTD use it; undo=True steps
    back one apply instead. Prints what it did to `out`. Returns the exit code."""
    from datetime import datetime

    from . import history, otd_apply, otd_process
    out = out if out is not None else sys.stdout

    def say(*a):
        print(*a, file=out)
    settings = Path(settings) if settings is not None else paths.otd_settings()
    now = datetime.now()

    def failed(e: BaseException) -> str:
        return str(e) if isinstance(e, otd_apply.ApplyError) else f"Something went wrong: {e}"
    # 1. change the file; a failure here leaves the old file (and no backup) behind
    try:
        if undo:
            restored = otd_apply.undo(settings, now)
            if restored is None:
                say("Nothing to undo: hoveraim hasn't changed OpenTabletDriver's settings since the last undo.")
                return 0
            backup = None
        else:
            picked = _pick_preset(name, fit_file, fits_dir, say)
            if picked is None:
                return 1
            params, fit = picked
            say(f"{name.capitalize()} preset from the tune of {history.when_label(fit)}.")
            entry = (fit.get("presets") or {}).get(name)
            if isinstance(entry, dict) and "notes" not in entry and params.get("BrakingWeight", 0) > 0:
                # a tune from before tunes tested braking never decided it earns its place
                params = dict(params, BrakingWeight=0.0)
                say("That tune was made before tunes tested braking, so Braking weight is set to 0. "
                    "Run hoveraim tune to find out whether braking helps you.")
            backup, _ = otd_apply.write_preset(settings, params, now)
    except (otd_apply.ApplyError, OSError) as e:
        say(failed(e))
        return 1
    # 2. the file is changed: say what is in it, then make OTD use it
    try:
        if undo:
            say("Put back OpenTabletDriver's settings from before the last apply.")
            paths.update_settings(last_apply=None)
        else:
            paths.update_settings(last_apply={"preset": name, "when": now.isoformat(timespec="seconds"),
                                              "fit": str(fit.get("path", ""))})
        say(f"Written to {settings}:")
        for tablet, vals in otd_apply.read_back(settings):
            cells = ", ".join(f"{label} {fmt.format(vals[k]) if isinstance(vals.get(k), (int, float)) else '–'}"
                              for k, label, fmt in APPLY_ROWS)
            say(f"  {tablet}: {cells}")
        how = otd_process.apply_live(settings, runner)
    except (otd_apply.ApplyError, OSError) as e:
        say(failed(e))
        if backup is not None:
            say(f"The new values are in {settings}. Your old settings are in {backup}.\n"
                "To put them back: hoveraim apply --undo")
        else:
            say(f"Your settings from before the last apply are back in {settings}; restart OpenTabletDriver to "
                "use them.")
        return 1
    say(APPLIED[how])
    if how != "not running" and otd_process.ux_running(runner):
        say(UX_STALE)
    if backup is not None:
        say(f"Your old settings are kept in {backup.name}. To step back: hoveraim apply --undo")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
