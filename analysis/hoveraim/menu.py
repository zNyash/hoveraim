"""The numbered menu hoveraim shows when it starts with no arguments, e.g. double-clicked on Windows.

Each choice runs the same command as typing it in a terminal, with default arguments. Nothing a command does,
an error, Ctrl+C or a usage exit, closes the window: the menu comes back after "Press Enter".
"""
from __future__ import annotations

import traceback
from pathlib import Path
from typing import Callable

from . import __version__

CHOICES = [
    ("1", "Check setup (doctor)", ["doctor"]),
    ("2", "Record while playing (record)", ["record"]),
    ("3", "Fit presets (fit)", ["fit"]),
    ("4", "Show saved presets (presets)", ["presets"]),
    ("5", "Progress report (progress)", ["progress"]),
    ("6", "Help (all commands)", ["--help"]),
]
QUIT = {"q", "quit", "exit"}


class _Quit(Exception):
    pass


def _report_for(cmd: str) -> Path | None:
    from . import cli
    return {"fit": cli.DEFAULT_REPORT, "progress": cli.DEFAULT_PROGRESS}.get(cmd)


def _mtime(p: Path | None) -> float | None:
    try:
        return p.stat().st_mtime_ns if p else None
    except OSError:
        return None


def _open_in_browser(path: Path) -> None:
    import webbrowser
    try:
        webbrowser.open(path.resolve().as_uri())
    except Exception:  # no browser here: the path was printed already
        pass


def _ask(input_fn, prompt: str) -> str:
    try:
        return input_fn(prompt)
    except (EOFError, KeyboardInterrupt):
        raise _Quit from None


def _print_menu() -> None:
    print(f"\nHoverAim {__version__}")
    for key, label, _ in CHOICES:
        print(f"  {key}  {label}")
    print("  q  Quit")


def _run_one(argv: list[str], dispatch, open_report) -> None:
    report = _report_for(argv[0])
    before = _mtime(report)
    print()
    try:
        rc = dispatch(argv)
    except KeyboardInterrupt:
        print("\nStopped.")
        return
    except SystemExit as e:
        rc = e.code if isinstance(e.code, int) else (0 if e.code is None else 1)
    except Exception as e:
        traceback.print_exc()
        print(f"\nhoveraim {argv[0]} failed: {type(e).__name__}: {e}")
        print("The details are above; please include them if you report this.")
        return
    if rc:
        print(f"\nhoveraim {argv[0]} finished with exit code {rc}.")
    after = _mtime(report)
    if report is not None and after is not None and after != before:
        print(f"\nOpening the report in your browser: {report}")
        open_report(report)


def run_menu(dispatch: Callable[[list[str]], int] | None = None, input_fn: Callable[[str], str] = input,
             open_report: Callable[[Path], None] = _open_in_browser) -> int:
    """Shows the menu until the player quits (q, Ctrl+C or end of input at a prompt). Returns 0."""
    if dispatch is None:
        from .cli import main as dispatch
    choices = {key: argv for key, _, argv in CHOICES}
    try:
        _print_menu()
        while True:
            answer = _ask(input_fn, "Choose: ").strip().lower()
            if answer in QUIT:
                return 0
            if answer not in choices:
                print("Type a number from 1 to 6, or q to quit.")
                continue
            _run_one(list(choices[answer]), dispatch, open_report)
            _ask(input_fn, "\nPress Enter to return to the menu ")
            _print_menu()
    except _Quit:
        print()
        return 0
