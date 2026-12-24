"""Asking the player for their osu! folder when it isn't found: the OS's own folder picker, or a typed path.

No tkinter (it is left out of the bundled hoveraim file). On Windows the picker is .NET's FolderBrowserDialog run by
PowerShell; on Linux whichever of zenity, kdialog or yad is installed. Without one (or without a display) the player
pastes the path instead. picker_command only builds the command, so tests can check it on any OS.
"""
from __future__ import annotations

import base64
import shutil
import subprocess
import sys
from collections.abc import Callable, Mapping
from pathlib import Path

from . import paths

TITLE = "Choose your osu! folder (the one with osu!.exe in it)"
CREATE_NO_WINDOW = 0x08000000
LINUX_PICKERS = ("zenity", "kdialog", "yad")
MAX_TRIES = 3
NOT_FOUND = "Couldn't find your osu! folder"
WINDOW_HINT = "pick it in the window that opens (the folder with osu!.exe)"
TYPED_PROMPT = "Paste the path to your osu! folder (or press Enter to cancel): "


def _ps_quote(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"


def windows_script(title: str, start: str) -> str:
    """PowerShell that shows the folder picker in front of everything and prints the chosen folder as base64 UTF-8
    (plain ASCII, so no console code page can mangle it). Prints nothing when cancelled."""
    return "; ".join([
        "$ErrorActionPreference = 'Stop'",
        "Add-Type -AssemblyName System.Windows.Forms",
        "[System.Windows.Forms.Application]::EnableVisualStyles()",
        "$owner = New-Object System.Windows.Forms.Form",
        "$owner.TopMost = $true",
        "$d = New-Object System.Windows.Forms.FolderBrowserDialog",
        f"$d.Description = {_ps_quote(title)}",
        "$d.ShowNewFolderButton = $false",
        f"if (Test-Path -LiteralPath {_ps_quote(start)}) {{ $d.SelectedPath = {_ps_quote(start)} }}",
        "if ($d.ShowDialog($owner) -eq [System.Windows.Forms.DialogResult]::OK) "
        "{ [Console]::Out.Write([Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($d.SelectedPath))) }",
        "$owner.Dispose()",
    ])


def picker_command(*, platform: str | None = None, env: Mapping[str, str] | None = None,
                   which: Callable[[str], str | None] = shutil.which, title: str = TITLE,
                   start: str | None = None) -> list[str] | None:
    """The command that opens a folder picker on this OS, or None when there is none to use."""
    import os
    env = os.environ if env is None else env
    if paths.is_windows(platform):
        start = start or env.get("LOCALAPPDATA") or env.get("USERPROFILE") or ""
        exe = which("powershell.exe") or which("powershell")
        if not exe:
            root = env.get("SystemRoot") or env.get("SYSTEMROOT") or r"C:\Windows"
            exe = root.rstrip("\\") + r"\System32\WindowsPowerShell\v1.0\powershell.exe"
        encoded = base64.b64encode(windows_script(title, start).encode("utf-16-le")).decode("ascii")
        return [exe, "-NoProfile", "-NonInteractive", "-STA", "-ExecutionPolicy", "Bypass", "-EncodedCommand", encoded]
    if not (env.get("DISPLAY") or env.get("WAYLAND_DISPLAY")):
        return None  # no desktop to show a window on (ssh, a bare console)
    start = start or env.get("HOME") or str(Path.home())
    for tool in LINUX_PICKERS:
        exe = which(tool)
        if not exe:
            continue
        if tool == "zenity":
            return [exe, "--file-selection", "--directory", f"--title={title}", f"--filename={start.rstrip('/')}/"]
        if tool == "kdialog":
            return [exe, "--getexistingdirectory", start, "--title", title]
        return [exe, "--file", "--directory", f"--title={title}", f"--filename={start.rstrip('/')}/"]
    return None


def decode_output(stdout: str, platform: str | None = None) -> str:
    text = (stdout or "").strip()
    if paths.is_windows(platform) and text:
        try:
            return base64.b64decode(text, validate=True).decode("utf-8")
        except ValueError:
            return text
    return text.splitlines()[0].strip() if text else ""


def run_picker(cmd: list[str], *, platform: str | None = None, run=subprocess.run) -> tuple[str, str | None]:
    """("picked", folder), ("cancelled", None) or ("failed", None) when the picker didn't work at all."""
    kw = {"creationflags": CREATE_NO_WINDOW} if paths.is_windows(platform) else {}
    try:
        p = run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", **kw)
    except (OSError, ValueError, subprocess.SubprocessError):
        return "failed", None
    if p.returncode == 0:
        chosen = decode_output(p.stdout, platform)
        return ("picked", chosen) if chosen else ("cancelled", None)
    if p.returncode == 1 and not paths.is_windows(platform):  # zenity, kdialog and yad answer 1 for Cancel; PowerShell 1 = error
        return "cancelled", None
    return "failed", None


_run_picker = run_picker


def _say(text: str = "") -> None:
    try:
        print(text, flush=True)
    except UnicodeEncodeError:  # a console that can't show the dash or the path
        enc = getattr(sys.stdout, "encoding", None) or "ascii"
        print(text.encode(enc, "replace").decode(enc), flush=True)


def _clean_typed(answer: str) -> str:
    a = answer.strip()
    if len(a) >= 2 and a[0] == a[-1] and a[0] in "\"'":  # Windows "Copy as path" adds quotes
        a = a[1:-1].strip()
    return str(Path(a).expanduser()) if a else ""


_DEFAULT = object()


def ask_osu_dir(*, reason: str = NOT_FOUND, command=_DEFAULT, run_picker: Callable = None, input_fn=input,
                env: Mapping[str, str] | None = None, platform: str | None = None,
                max_tries: int = MAX_TRIES) -> Path | None:
    """Asks for the osu! folder (picker window, else a typed path), checks it holds osu!.db and remembers it.
    Returns the folder, or None when the player cancelled or gave up."""
    if command is _DEFAULT:
        command = picker_command(platform=platform, env=env)
    if run_picker is None:
        def run_picker(cmd):
            return _run_picker(cmd, platform=platform)
    told = False
    for attempt in range(max_tries):
        chosen = None
        if command:
            if attempt == 0:
                _say(f"{reason} — {WINDOW_HINT}")
            status, chosen = run_picker(command)
            if status == "cancelled":
                return None
            if status == "failed":
                command = None  # the window didn't open: ask for the path instead
        if not command:
            if not told:
                _say(f"{reason}.")
                told = True
            try:
                chosen = _clean_typed(input_fn(TYPED_PROMPT))
            except (EOFError, KeyboardInterrupt):
                _say()
                return None
            if not chosen:
                return None
        found = paths.osu_dir_from_choice(chosen)
        if found is not None:
            paths.save_osu_dir(found, env=env, platform=platform)
            _say(f"Saved: {found} (change it with --osu or hoveraim set-osu)")
            return found
        _say(f"No osu!.db in {chosen} (or the folder above it): that isn't your osu! folder. "
             "It's the folder with osu!.exe, Songs and Replays in it.")
        if attempt == max_tries - 1:
            break
        if command:
            try:
                again = input_fn("Pick again? [Y/n] ").strip().lower()
            except (EOFError, KeyboardInterrupt):
                _say()
                return None
            if again.startswith("n"):
                return None
    _say(f"Gave up after {max_tries} tries.")
    return None
