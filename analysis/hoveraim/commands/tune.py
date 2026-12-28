"""hoveraim tune: simulate the filter over your plays and save three presets."""
from __future__ import annotations

from pathlib import Path

from .presets import _apply_hint, _notes_text, format_presets


def print_tune(n_plays: int, presets: dict, notes: dict, report: Path, saved_line,
               timings: list | None = None) -> None:
    """What a tune prints, new or shown again: the table, the notes, where the report is, the time per phase
    (only for a tune just made), where the tune is saved, and how to apply a preset."""
    from ..progress_line import format_timings
    print(f"Tuned on {n_plays} plays:\n")
    print(format_presets(presets))
    if _notes_text(notes):
        print("\n" + _notes_text(notes))
    print(f"\nReport: {report}")
    if timings is not None:
        print("\nTime per phase:\n" + format_timings(timings))
    print(saved_line() if callable(saved_line) else saved_line)  # a callable saves the tune only now, after the table
    print(_apply_hint([n for n, (p, _) in presets.items() if p is not None]))


def tune(args) -> int:
    import subprocess
    from datetime import datetime

    from .. import cli, history
    from .. import fit as fit_mod
    from ..progress_line import Progress
    from ..report import presets_section, write_report

    sim = args.sim or fit_mod.default_sim()
    if not sim.exists():
        print(f"HoverAim.Sim not found at {sim}. Build it: dotnet build -c Release (or set HOVERAIM_SIM)")
        return 1
    try:
        base = fit_mod.sim_defaults(sim)
    except subprocess.CalledProcessError as e:
        print(fit_mod.sim_start_error(e.stderr or "") or f"HoverAim.Sim failed to start (exit code {e.returncode}): "
              f"{(e.stderr or '').strip()[-300:]}")
        return 1
    except OSError as e:
        print(f"HoverAim.Sim could not start ({e}). {fit_mod.DOTNET_HINT}")
        return 1
    note = f", {args.threads.note}" if getattr(args.threads, "note", "") else ""
    print(f"Using {args.threads} worker{'s' if args.threads != 1 else ''} at low priority (--threads{note}).")
    progress = Progress()
    progress.phase("analyze")
    res = cli.analyze(args.osu, args.logs, args.plays, threads=args.threads, cache=cli._analysis_cache(args))
    cli._mark_unused(args.logs, res)
    if not res.good_plays:
        progress.finish()
        from ..analyze import explain_no_plays
        print(explain_no_plays(res))
        cli._open_report(args, write_report(res, args.out))
        return 1
    if res.untrusted_logs:
        progress.finish()  # so the notice gets a line of its own
        cli._print_untrusted_notice(res)
    import json

    from ..analysis_cache import code_version
    fits_dir = args.fits_dir or history.DEFAULT_FITS
    options = {"only": sorted(set(args.preset or [])), "no_braking": bool(args.no_braking),
               "no_stream": bool(args.no_stream), "sim": fit_mod.sim_stamp(sim),
               "base": json.dumps(base, sort_keys=True, default=str)}
    input_key = fit_mod.tune_input_key(res.good_plays, options, code_version())
    if not args.fresh:
        fits = history.load_fits(fits_dir)
        if fits and fits[-1].get("input_key") == input_key:
            progress.finish()
            return show_tune_again(res, args, base, fits[-1])
    progress.phase("loading plays", plays=len(res.good_plays))
    notes: dict[str, list[str]] = {}
    # one set of simulators for every preset
    ev = fit_mod.make_evaluator(res.good_plays, sim, args.threads, progress=progress)
    try:
        presets = fit_mod.fit_presets(res.good_plays, base, evaluate=ev, sim_path=sim, threads=args.threads,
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
    def save() -> str:
        saved = history.save_fit(fits_dir, presets, cli._play_entries(res.good_plays), out,
                                 datetime.now(), timings=timings, notes=notes, input_key=input_key)
        return f"Tune saved to {saved} (see it again any time with: hoveraim presets)\n"
    print_tune(len(res.good_plays), presets, notes, out, save, timings)
    cli._open_report(args, out)
    return 0


def show_tune_again(res, args, base: dict, fit: dict) -> int:
    """The newest saved tune had exactly these inputs: write the report with its presets and print them again."""
    from .. import cli
    from ..history import as_presets, preset_notes, when_label
    from ..report import presets_section, write_report
    presets = as_presets(fit)
    notes = {n: preset_notes(fit).get(n, []) for n in presets}
    print(f"Nothing changed since your tune of {when_label(fit)}: showing it again (use --fresh for a new run).")
    out = write_report(res, args.out, presets_section(base, presets, fit.get("timings"), notes))
    print_tune(len(res.good_plays), presets, notes, out,
               f"\nThis tune is saved in {fit['path']} (see it again any time with: hoveraim presets)\n")
    cli._open_report(args, out)
    return 0
