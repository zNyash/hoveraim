"""Making OpenTabletDriver use a settings file `hoveraim apply` just wrote.

First OTD's console client (`loadsettings <file>`), which hands the file to the running daemon. When there is no
client or it fails: restart the daemon so it reads the file. On Linux that is the systemd user unit when it is
active, else the daemon process of this user (SIGTERM, then started again with the same command). On Windows only
OpenTabletDriver.Daemon.exe is ever touched: asked to close (taskkill without /F), terminated after 5 s, and
started again unless OTD's window has started a new one meanwhile.

Every system call goes through a Runner, so tests pass a fake one and never touch real processes.
"""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path, PureWindowsPath

from .otd_apply import ApplyError

CLIENT_TIMEOUT_S = 15.0
STOP_WAIT_S = 5.0
FORCE_WAIT_S = 1.0
REAPPEAR_WAIT_S = 2.0
POLL_S = 0.25
UNIT = "opentabletdriver.service"
LINUX_CLIENT = "/usr/lib/opentabletdriver/OpenTabletDriver.Console"
DAEMON_NAMES = {"otd-daemon", "opentabletdriver.daemon", "opentabletdriver.daemon.dll", "opentabletdriver.daemon.exe"}
UX_PREFIXES = ("opentabletdriver.ux", "otd-gui")


@dataclass
class Proc:
    pid: int
    name: str
    exe: str | None
    cmd: list[str] | None = None  # the command line, when it can be read (Linux)


def _base(s: str | None) -> str:
    if not s:
        return ""
    return PureWindowsPath(s).name.lower() if "\\" in s else Path(s).name.lower()


HOSTS = {"dotnet", "dotnet.exe", "sh", "bash", "dash"}  # programs that run OTD's .dll or its wrapper script


def _names(p: Proc) -> list[str]:
    """The names that say what the process is: its own name, its program file, argv[0], and argv[1] only when
    argv[0] is dotnet or a shell running it (never an editor or pager that merely names an OTD file)."""
    cmd = p.cmd or []
    names = [_base(p.name), _base(p.exe)] + ([_base(cmd[0])] if cmd else [])
    if len(cmd) > 1 and (_base(cmd[0]) in HOSTS or _base(p.exe) in HOSTS):
        names.append(_base(cmd[1]))
    return names


def is_daemon(p: Proc) -> bool:
    return any(n in DAEMON_NAMES for n in _names(p))


def is_ux(p: Proc) -> bool:
    return any(n.startswith(UX_PREFIXES) for n in _names(p))


# ---------- the real system ----------

def _no_window() -> dict:
    return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if sys.platform.startswith("win") else {}


def _run(args: list[str], timeout: float | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL,
                          **_no_window())


def _linux_processes() -> list[Proc]:
    out, uid = [], os.getuid()
    for d in Path("/proc").iterdir() if Path("/proc").is_dir() else []:
        if not d.name.isdigit():
            continue
        try:
            if d.stat().st_uid != uid:
                continue
            name = (d / "comm").read_text().strip()
            cmd = [a for a in (d / "cmdline").read_bytes().decode(errors="replace").split("\0") if a]
        except OSError:
            continue
        try:
            exe = os.readlink(d / "exe")
        except OSError:
            exe = None
        out.append(Proc(int(d.name), name, exe, cmd or None))
    return out


def _windows_processes() -> list[Proc]:
    import json
    ps = ("Get-Process -Name OpenTabletDriver.Daemon,OpenTabletDriver.UX.Wpf -ErrorAction SilentlyContinue | "
          "Select-Object Id,ProcessName,Path | ConvertTo-Json")
    try:
        r = _run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], timeout=15)
        data = json.loads(r.stdout) if r.stdout.strip() else []
    except (OSError, subprocess.SubprocessError, ValueError):
        return []
    if isinstance(data, dict):
        data = [data]
    return [Proc(int(d["Id"]), str(d.get("ProcessName") or ""), d.get("Path")) for d in data
            if isinstance(d, dict) and "Id" in d]


def _processes() -> list[Proc]:
    return _windows_processes() if sys.platform.startswith("win") else _linux_processes()


def _kill(pid: int, force: bool) -> None:
    try:
        if sys.platform.startswith("win"):
            os.kill(pid, signal.SIGTERM)  # TerminateProcess: only ever used as the forced step on Windows
        else:
            os.kill(pid, signal.SIGKILL if force else signal.SIGTERM)
    except (ProcessLookupError, PermissionError, OSError):
        pass


def _spawn(cmd: list[str]) -> None:
    kw: dict = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL,
                "close_fds": True}
    if sys.platform.startswith("win"):
        kw["creationflags"] = (getattr(subprocess, "DETACHED_PROCESS", 0x8)
                               | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200)
                               | getattr(subprocess, "CREATE_NO_WINDOW", 0))
        kw["cwd"] = str(PureWindowsPath(cmd[0]).parent)
    else:
        kw["start_new_session"] = True
    subprocess.Popen(cmd, **kw)


def _which(name: str) -> str | None:
    import shutil
    return shutil.which(name)


@dataclass
class Runner:
    """The system calls apply_live makes. kill(pid, force): SIGTERM/SIGKILL on Linux, TerminateProcess on Windows
    (the polite close there is taskkill through run)."""
    run: Callable[..., subprocess.CompletedProcess] = _run
    which: Callable[[str], str | None] = _which
    processes: Callable[[], list[Proc]] = _processes
    kill: Callable[[int, bool], None] = _kill
    spawn: Callable[[list[str]], None] = _spawn
    sleep: Callable[[float], None] = time.sleep
    platform: str = field(default_factory=lambda: sys.platform)
    exists: Callable[[str], bool] = os.path.exists
    env: Mapping[str, str] = field(default_factory=lambda: os.environ)


DEFAULT = Runner()


def _win(r: Runner) -> bool:
    return r.platform.startswith("win")


def find_daemons(r: Runner | None = None) -> list[Proc]:
    r = r or DEFAULT
    return [p for p in r.processes() if is_daemon(p)]


def daemon_running(r: Runner | None = None) -> bool:
    try:
        return bool(find_daemons(r))
    except Exception:  # noqa: BLE001  a status line, never worth a crash
        return False


def ux_running(r: Runner | None = None) -> bool:
    """OpenTabletDriver's window (OpenTabletDriver.UX*, otd-gui) is open."""
    r = r or DEFAULT
    try:
        return any(is_ux(p) for p in r.processes())
    except Exception:  # noqa: BLE001
        return False


def console_client(r: Runner | None = None, daemons: list[Proc] | None = None) -> list[str] | None:
    """The command that runs OTD's console client, or None. Linux: `otd` on PATH, else the package's
    OpenTabletDriver.Console. Windows: OpenTabletDriver.Console.exe beside the running daemon, else in
    %LOCALAPPDATA%\\OpenTabletDriver or %ProgramFiles%\\OpenTabletDriver."""
    r = r or DEFAULT
    if not _win(r):
        found = r.which("otd")
        if found:
            return [found]
        return [LINUX_CLIENT] if r.exists(LINUX_CLIENT) else None
    if daemons is None:
        daemons = find_daemons(r)
    dirs = [str(PureWindowsPath(d.exe).parent) for d in daemons if d.exe]
    for var in ("LOCALAPPDATA", "ProgramFiles"):
        if r.env.get(var):
            dirs.append(str(PureWindowsPath(r.env[var]) / "OpenTabletDriver"))
    for d in dirs:
        c = str(PureWindowsPath(d) / "OpenTabletDriver.Console.exe")
        if r.exists(c):
            return [c]
    return None


def _ok(r: Runner, args: list[str], timeout: float) -> subprocess.CompletedProcess | None:
    try:
        res = r.run(args, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return None
    return res if res.returncode == 0 else None


def _systemd_active(r: Runner) -> bool:
    if _win(r) or not r.which("systemctl"):
        return False
    res = _ok(r, ["systemctl", "--user", "is-active", UNIT], 10)
    return bool(res and res.stdout.strip() == "active")


def _wait_gone(r: Runner, pids: set[int], seconds: float) -> bool:
    for _ in range(max(1, int(round(seconds / POLL_S)))):
        if not pids & {p.pid for p in find_daemons(r)}:
            return True
        r.sleep(POLL_S)
    return not pids & {p.pid for p in find_daemons(r)}


def _restart_daemon(r: Runner, daemons: list[Proc]) -> None:
    cmd = daemons[0].cmd or ([daemons[0].exe] if daemons[0].exe else None)
    if not cmd:
        raise ApplyError("OpenTabletDriver's daemon is running, but its program file can't be found to start it "
                         "again. Restart OpenTabletDriver yourself to use the new values.")
    pids = {d.pid for d in daemons}
    for d in daemons:
        if _win(r):
            try:
                r.run(["taskkill", "/PID", str(d.pid)], timeout=10)  # a polite close, never /F
            except (OSError, subprocess.SubprocessError):
                pass
        else:
            r.kill(d.pid, False)
    if not _wait_gone(r, pids, STOP_WAIT_S):
        for d in daemons:
            if d.pid in {p.pid for p in find_daemons(r)}:
                r.kill(d.pid, True)
        if not _wait_gone(r, pids, FORCE_WAIT_S):
            raise ApplyError("OpenTabletDriver's daemon didn't stop. Restart OpenTabletDriver yourself to use the "
                             "new values.")
    if _win(r):
        r.sleep(REAPPEAR_WAIT_S)
        if find_daemons(r):  # OTD's window started a daemon of its own: leave it, it reads the new file
            return
    r.spawn(list(cmd))


def apply_live(settings: Path, r: Runner | None = None) -> str:
    """Makes the running OTD use `settings`. Returns "applied live", "restarted the OTD service",
    "restarted the OTD daemon" or "not running"; ApplyError when every route failed."""
    r = r or DEFAULT
    daemons = find_daemons(r)
    active = _systemd_active(r)
    if not daemons and not active:
        return "not running"
    client = console_client(r, daemons)
    if client and _ok(r, client + ["loadsettings", str(settings)], CLIENT_TIMEOUT_S):
        return "applied live"
    if active:  # the daemon belongs to the unit: never kill it and start one outside systemd
        if _ok(r, ["systemctl", "--user", "restart", UNIT], 30):
            return "restarted the OTD service"
        raise ApplyError("Couldn't restart the OpenTabletDriver service. The new values are written to the settings "
                         f"file; restart the service yourself to use them: systemctl --user restart {UNIT}")
    if daemons:
        _restart_daemon(r, daemons)
        return "restarted the OTD daemon"
    raise ApplyError("Couldn't make OpenTabletDriver load the new values (its console client and a restart both "
                     "failed). The file is written: restart OpenTabletDriver yourself to use them.")
