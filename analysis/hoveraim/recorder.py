"""Records osu! play state from tosu's websocket, so failed/quit plays can be synced to pen logs too.

Reads only what tosu already publishes (it polls osu!'s memory itself); this adds no load to osu!.
Writes plays/tosu-YYYY-MM-DD.jsonl in the HoverAim data folder: every message while playing, plus each state change.
`run_record` starts tosu first when nothing answers on its port, and stops it again on exit (only a tosu it started).
"""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import signal
import socket
import subprocess
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from . import paths

PLAY = 2
DEFAULT_URL = "ws://127.0.0.1:24050/websocket/v2"
DEFAULT_DIR = paths.data_dir() / "plays"
DEFAULT_TOSU_LOG = paths.data_dir() / "tosu.log"
FALLBACK_TOSU = Path(paths.default_tosu())
TOSU_ENV = paths.TOSU_ENV


def _get(d, *keys, default=None):
    for k in keys:
        if not isinstance(d, dict) or k not in d:
            return default
        d = d[k]
    return d


def _results(msg: dict) -> dict:
    """tosu's end-of-play numbers, each left out when tosu doesn't send it."""
    out = {}
    hits = _get(msg, "play", "hits")
    if isinstance(hits, dict) and all(k in hits for k in ("300", "100", "50", "0")):
        out["hits"] = [int(hits[k] or 0) for k in ("300", "100", "50", "0")]
    for key, path in (("acc", ("play", "accuracy")), ("ur", ("play", "unstableRate"))):
        v = _get(msg, *path)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            out[key] = float(v)
    combo = _get(msg, "play", "combo", "max")
    if isinstance(combo, (int, float)) and not isinstance(combo, bool):
        out["combo"] = int(combo)
    return out


def reduce_message(msg: dict, wall: float) -> dict:
    return {
        "t": wall,
        "state": int(_get(msg, "state", "number", default=-1)),
        "md5": _get(msg, "beatmap", "checksum", default="") or "",
        "live": float(_get(msg, "beatmap", "time", "live", default=0) or 0),
        "mods": int(_get(msg, "play", "mods", "number", default=0) or 0),
        "rate": float(_get(msg, "play", "mods", "rate", default=1.0) or 1.0),
        "failed": bool(_get(msg, "play", "failed", default=False)),
        "paused": bool(_get(msg, "game", "paused", default=False)),
        "mode": int(_get(msg, "play", "mode", "number", default=_get(msg, "beatmap", "mode", "number", default=0)) or 0),
        "player": _get(msg, "play", "playerName", default="") or "",
        **_results(msg),
    }


class PlayWriter:
    def __init__(self, directory: Path):
        self.dir = Path(directory)
        self._f = None
        self._day = None
        self._last_state = None

    def write(self, rec: dict) -> None:
        changed = rec["state"] != self._last_state
        self._last_state = rec["state"]
        if rec["state"] != PLAY and not changed:
            return
        day = datetime.fromtimestamp(rec["t"], timezone.utc).strftime("%Y-%m-%d")
        if day != self._day:
            self.close()
            self.dir.mkdir(parents=True, exist_ok=True)
            self._f = open(self.dir / f"tosu-{day}.jsonl", "a", encoding="utf-8")
            self._day = day
        self._f.write(json.dumps(rec, separators=(",", ":")) + "\n")
        if changed:
            self._f.flush()

    def close(self) -> None:
        if self._f:
            self._f.close()
            self._f = None
            self._day = None


async def record(url: str = DEFAULT_URL, directory: Path = DEFAULT_DIR, retry_s: float = 5.0) -> None:
    import websockets

    writer = PlayWriter(directory)
    try:
        while True:
            try:
                async with websockets.connect(url, max_size=None, ping_interval=None) as ws:
                    print(f"connected to {url}", flush=True)
                    async for raw in ws:
                        wall = time.time()
                        try:
                            writer.write(reduce_message(json.loads(raw), wall))
                        except (ValueError, TypeError):
                            continue
            except (OSError, Exception) as e:  # noqa: BLE001  tosu not running / restarted
                writer.close()
                writer._last_state = None
                print(f"tosu not reachable ({type(e).__name__}); retrying in {retry_s:.0f} s", flush=True)
                await asyncio.sleep(retry_s)
    finally:
        writer.close()


# --- starting tosu ------------------------------------------------------------------------------------------

def host_port(url: str) -> tuple[str, int]:
    from urllib.parse import urlparse

    u = urlparse(url)
    return u.hostname or "127.0.0.1", u.port or (443 if u.scheme in ("wss", "https") else 80)


def port_open(host: str, port: int, timeout: float = 0.5) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _runnable(p: Path) -> bool:
    return p.is_file() and os.access(p, os.X_OK)


def find_tosu(explicit: Path | None = None, *, env=None, which=shutil.which,
              fallback: Path = FALLBACK_TOSU) -> Path | None:
    """--tosu, then $HOVERAIM_TOSU, then `tosu` on PATH, then the usual install place (/opt/tosu/tosu, or
    %LOCALAPPDATA%\\tosu\\tosu.exe on Windows). A given --tosu is never skipped."""
    if explicit is not None:
        return Path(explicit) if _runnable(Path(explicit)) else None
    candidates = [Path(p) for p in paths.tosu_candidates(env=env, which=which)][:-1] + [Path(fallback)]
    return next((p for p in candidates if _runnable(p)), None)


def start_tosu(exe: Path, log_path: Path) -> subprocess.Popen:
    """tosu keeps its config next to itself, so it runs from its own folder. Its output goes to the log file."""
    exe = Path(exe).resolve()
    log_path = Path(log_path)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with open(log_path, "ab") as log:
        # own session: Ctrl+C reaches only the recorder, which then stops tosu itself
        return subprocess.Popen([str(exe)], cwd=exe.parent, stdin=subprocess.DEVNULL, stdout=log,
                                stderr=subprocess.STDOUT, start_new_session=True)


def wait_for_port(host: str, port: int, proc: subprocess.Popen, timeout: float) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if proc.poll() is not None:
            return False
        if port_open(host, port, timeout=0.3):
            return True
        time.sleep(0.1)
    return False


def stop_tosu(proc: subprocess.Popen, grace_s: float = 3.0) -> None:
    if proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(grace_s)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()


async def _record_while_alive(rec, proc: subprocess.Popen | None) -> int | None:
    """Runs the recorder; returns tosu's exit code if the tosu we started dies first, else None."""
    task = asyncio.ensure_future(rec)
    try:
        while True:
            done, _ = await asyncio.wait({task}, timeout=0.25)
            if done:
                task.result()
                return None
            if proc is not None and proc.poll() is not None:
                return proc.returncode
    finally:
        if not task.done():
            task.cancel()
            try:
                await task
            except BaseException:  # noqa: BLE001  cancelled on the way out
                pass


def run_record(url: str = DEFAULT_URL, directory: Path = DEFAULT_DIR, *, launch: bool = True,
               tosu: Path | None = None, log_path: Path | None = None, wait_s: float = 20.0,
               recorder=None, env=None, which=shutil.which, fallback: Path = FALLBACK_TOSU) -> int:
    """hoveraim record: start tosu if nothing answers on its port (unless launch=False), then record until Ctrl+C.
    With no tosu to start (and no --tosu), it waits for one that something else starts, e.g. osu-winello."""
    recorder = recorder or record
    log_path = Path(log_path) if log_path else DEFAULT_TOSU_LOG
    host, port = host_port(url)
    proc = None
    if launch and not port_open(host, port):
        exe = find_tosu(tosu, env=env, which=which, fallback=fallback)
        if exe is None and tosu is not None:
            print(f"tosu not found at --tosu {tosu}; pass the tosu executable, or leave --tosu out", flush=True)
            return 1
        if exe is None:
            # osu-winello and others start tosu along with osu!: wait for it (record's own retry loop)
            print(f"tosu not installed (looked in ${TOSU_ENV}, PATH, {fallback}); waiting for a running tosu "
                  f"(e.g. started with osu! by osu-winello) on {host}:{port} …", flush=True)
        else:
            print(f"starting tosu ({exe}), log: {log_path}", flush=True)
            proc = start_tosu(exe, log_path)

    restore = None
    if threading.current_thread() is threading.main_thread():
        def _on_term(signum, frame):  # treat like Ctrl+C, so asyncio unwinds cleanly and tosu gets stopped
            signal.raise_signal(signal.SIGINT)
        # SIGHUP only exists on Linux/macOS; SIGBREAK (Ctrl+Break, closing the console) only on Windows
        sigs = [getattr(signal, n) for n in ("SIGTERM", "SIGHUP", "SIGBREAK") if hasattr(signal, n)]
        restore = [(s, signal.getsignal(s)) for s in sigs]
        for s in sigs:
            signal.signal(s, _on_term)
    try:
        if proc is not None and not wait_for_port(host, port, proc, wait_s):
            if proc.poll() is not None:
                print(f"tosu exited (code {proc.returncode}) before opening port {port}; see {log_path}", flush=True)
            else:
                print(f"tosu did not open port {port} within {wait_s:.0f} s; see {log_path}", flush=True)
            return 1
        print(f"recording to {directory} (Ctrl+C to stop)", flush=True)
        died = asyncio.run(_record_while_alive(recorder(url, directory), proc))
        if died is not None:
            print(f"tosu exited (code {died}) while recording; see {log_path}", flush=True)
            return 1
        return 0
    except KeyboardInterrupt:
        return 0
    finally:
        if proc is not None:
            stop_tosu(proc)
        if restore is not None:
            for s, h in restore:
                signal.signal(s, h)
