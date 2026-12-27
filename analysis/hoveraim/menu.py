"""The numbered menu hoveraim shows when it starts with no arguments, e.g. double-clicked on Windows.

A status block on top (last tune, logs, whether OpenTabletDriver runs), then the commands in the same groups as
`hoveraim -h`. Each choice runs the same command as typing it in a terminal, with default arguments. After a tune
it offers to apply a preset. Nothing a command does, an error, Ctrl+C or a usage exit, closes the window: the menu
comes back after "Press Enter".
"""
from __future__ import annotations

import os
import traceback
from datetime import datetime
from pathlib import Path
from typing import Callable

from . import __version__

# (group, key, label, argv); "Delete every log" stays reachable as `hoveraim clean --all`
CHOICES = [
    ("Tune and see", "1", "Tune the filter to your plays (tune)", ["tune"]),
    ("Tune and see", "2", "Put a preset into OpenTabletDriver (apply)", ["apply"]),
    ("Tune and see", "3", "Write and open the report (report)", ["report"]),
    ("Tune and see", "4", "Show saved presets (presets)", ["presets"]),
    ("Tune and see", "5", "Progress over time (progress)", ["progress"]),
    ("Record", "6", "Record while playing (record)", ["record"]),
    ("Setup", "7", "Check setup (doctor)", ["doctor"]),
    ("Setup", "8", "Set osu! folder (set-osu)", ["set-osu"]),
    ("Setup", "9", "Delete unused logs (clean)", ["clean"]),
    ("Setup", "0", "Help (all commands)", ["--help"]),
]
QUIT = {"q", "quit", "exit"}
PRESET_ORDER = ("balanced", "responsive", "stable")  # the order the apply prompt offers them in
running = False  # True while the menu is up: commands may then ask the player things (like the osu! folder)


class _Quit(Exception):
    pass


def _report_for(cmd: str) -> Path | None:
    from . import cli
    return {"tune": cli.DEFAULT_REPORT, "report": cli.DEFAULT_REPORT, "progress": cli.DEFAULT_PROGRESS}.get(cmd)


def _mtime(p: Path | None) -> float | None:
    try:
        return p.stat().st_mtime_ns if p else None
    except OSError:
        return None


def _open_in_browser(path: Path) -> None:
    from . import browser
    browser.open_in_browser(path)


def _ask(input_fn, prompt: str) -> str:
    try:
        return input_fn(prompt)
    except (EOFError, KeyboardInterrupt):
        raise _Quit from None


# ---------- status block ----------

def _same_file(a, b) -> bool:
    return bool(a) and bool(b) and os.path.normcase(os.path.abspath(str(a))) == os.path.normcase(os.path.abspath(str(b)))


def _when_text(iso: str) -> str:
    d = datetime.fromisoformat(iso)
    return f"{d.day} {d:%b %Y, %H:%M}"


def status_lines(fits_dir: Path, logs_dir: Path, settings: dict, otd_running: bool) -> list[str]:
    """The two status lines under the menu's title: the last tune (and whether a preset from it is applied), the
    logs (and how much no tune has checked yet) and whether OpenTabletDriver runs."""
    from .history import load_fits, play_entries
    from .logclean import read_unused
    fits = load_fits(fits_dir)
    if fits:
        newest = fits[-1]
        tune = f"Last tune: {_when_text(newest['when'])}"
        last = settings.get("last_apply") if isinstance(settings, dict) else None
        if isinstance(last, dict) and last.get("preset") and _same_file(last.get("fit"), newest.get("path")):
            tune += f" ({last['preset']} applied)"
    else:
        tune = "No tune yet"
    logs = sorted(Path(logs_dir).glob("*.haim")) if Path(logs_dir).is_dir() else []
    checked = set(read_unused(logs_dir)) | {name for f in fits for p in play_entries(f) for name in p["logs"]}
    waiting = 0
    for p in logs:
        if p.name not in checked:
            try:
                waiting += p.stat().st_size
            except OSError:
                pass
    mb = waiting / 1e6
    size = f"{mb:.0f} MB" if mb >= 1 else f"{mb:.1f} MB"
    log_text = f"Logs: {len(logs)}" + (f" ({size} waiting to be checked)" if waiting else "")
    otd = "running" if otd_running else "not running"
    return [f"  {tune}", f"  {log_text}   OpenTabletDriver: {otd}"]


def _status() -> list[str]:
    from . import cli, history, otd_process, paths
    try:
        return status_lines(history.DEFAULT_FITS, cli.DEFAULT_LOGS, paths.load_settings(),
                            otd_process.daemon_running())
    except Exception:  # noqa: BLE001  the status block is never worth a crash
        return []


def _print_menu() -> None:
    print(f"\nHoverAim {__version__}")
    for line in _status():
        print(line)
    print()
    group = None
    for g, key, label, _ in CHOICES:
        if g != group:
            print(g)
            group = g
        print(f"  {key}  {label}")
    print("  q  Quit")


# ---------- running a choice ----------

def _guarded(label: str, fn: Callable[[], int]) -> int | None:
    """Runs fn; an error, Ctrl+C or a usage exit is reported and the menu goes on. Returns its exit code (None if
    it stopped)."""
    try:
        rc = fn()
    except KeyboardInterrupt:
        print("\nStopped.")
        return None
    except SystemExit as e:
        rc = e.code if isinstance(e.code, int) else (0 if e.code is None else 1)
    except Exception as e:
        traceback.print_exc()
        print(f"\nhoveraim {label} failed: {type(e).__name__}: {e}")
        print("The details are above; please include them if you report this.")
        return None
    if rc:
        print(f"\nhoveraim {label} finished with exit code {rc}.")
    return rc


def _run_one(argv: list[str], dispatch, open_report) -> int | None:
    report = _report_for(argv[0])
    before = _mtime(report)
    print()
    rc = _guarded(argv[0], lambda: dispatch(argv))
    if rc is None:
        return None
    after = _mtime(report)
    if report is not None and after is not None and after != before:
        print(f"\nOpening the report in your browser: {report}")
        open_report(report)
    return rc


def _offer(input_fn, question: str, names: list[str]) -> str | None:
    """Asks which of names (by first letter) or no; the name, or None."""
    names = [n for n in PRESET_ORDER if n in names]
    if not names:
        return None
    keys = {n[0]: n for n in names}
    prompt = f"\n{question} " + " / ".join(f"[{n[0]}]{n[1:]}" for n in names) + " / [n]o "
    while True:
        a = _ask(input_fn, prompt).strip().lower()
        if a in ("n", "no", ""):
            return None
        if a in keys or a in names:
            return keys.get(a, a)
        print("Type " + ", ".join(keys) + " or n.")


def _newest_tune_presets() -> list[str]:
    from . import history
    fits = history.load_fits(history.DEFAULT_FITS)
    return [n for n, (p, _) in history.as_presets(fits[-1]).items() if p is not None] if fits else []


def _any_tune_presets() -> list[str]:
    from . import history
    return list(history.latest_presets(history.load_fits(history.DEFAULT_FITS)))


def _apply(input_fn, apply_fn, question: str, names: list[str]) -> None:
    name = _offer(input_fn, question, names)
    if name is not None:
        print()
        _guarded("apply", lambda: apply_fn(name))


def run_menu(dispatch: Callable[[list[str]], int] | None = None, input_fn: Callable[[str], str] = input,
             open_report: Callable[[Path], None] | None = None,
             apply_fn: Callable[..., int] | None = None) -> int:
    """Shows the menu until the player quits (q, Ctrl+C or end of input at a prompt). Returns 0."""
    if dispatch is None:
        from .cli import main as dispatch
    if open_report is None:
        open_report = _open_in_browser  # the commands don't open reports while the menu runs: it does
    if apply_fn is None:
        from .cli import apply_preset as apply_fn
    from . import update
    if update.maybe_offer_update("menu") == 0:
        return 0
    global running
    choices = {key: argv for _, key, _, argv in CHOICES}
    was, running = running, True
    try:
        _print_menu()
        while True:
            answer = _ask(input_fn, "\nChoose: ").strip().lower()
            if answer in QUIT:
                return 0
            if answer not in choices:
                print("Type a number from 0 to 9, or q to quit.")
                continue
            argv = list(choices[answer])
            if argv == ["apply"]:
                names = _any_tune_presets()
                if names:
                    _apply(input_fn, apply_fn, "Which preset?", names)
                else:
                    print("\nNo saved tune yet: choose 1 (hoveraim tune) first.")
            else:
                rc = _run_one(argv, dispatch, open_report)
                if argv == ["tune"] and rc == 0:
                    _apply(input_fn, apply_fn, "Apply a preset now?", _newest_tune_presets())
            _ask(input_fn, "\nPress Enter to return to the menu ")
            _print_menu()
    except _Quit:
        print()
        return 0
    finally:
        running = was
