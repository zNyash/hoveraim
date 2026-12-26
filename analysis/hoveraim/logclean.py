"""Log housekeeping: which logs hold no play (unused.txt, read by the plugin), and hoveraim clean.

The plugin (HoverAim Logger) deletes the logs listed in logs/unused.txt and keeps at most max_logs (settings.json,
default 100) on its own. This side only marks logs that report/tune/progress fully checked and found no play in,
and lets the player delete unused logs, or every log, after asking. A log OTD may still be writing is never touched.
"""
from __future__ import annotations

import os
import time
from collections.abc import Callable, Iterable
from pathlib import Path

UNUSED = "unused.txt"
DEFAULT_MAX_LOGS = 100
ACTIVE_S = 60.0


def max_logs(settings: dict) -> int:
    """max_logs from HoverAim's settings; 100 when missing or not a whole number above 0 (same rule as the plugin)."""
    v = settings.get("max_logs") if isinstance(settings, dict) else None
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 1 else DEFAULT_MAX_LOGS


def _logs(logs_dir) -> list[Path]:
    try:
        return sorted(Path(logs_dir).glob("*.haim")) if Path(logs_dir).is_dir() else []
    except OSError:
        return []


def active_log(logs_dir, now: float | None = None) -> Path | None:
    """The log OTD may still be writing: the newest one, if it changed in the last 60 s."""
    now = time.time() if now is None else now
    best, best_m = None, None
    for p in _logs(logs_dir):
        try:
            m = p.stat().st_mtime
        except OSError:
            continue
        if best_m is None or m > best_m:
            best, best_m = p, m
    return best if best_m is not None and now - best_m < ACTIVE_S else None


def read_unused(logs_dir) -> list[str]:
    try:
        lines = (Path(logs_dir) / UNUSED).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    out = []
    for line in (x.strip() for x in lines):
        if line.endswith(".haim") and "/" not in line and "\\" not in line and not line.startswith("..") \
                and line not in out:
            out.append(line)
    return out


def _write_unused(logs_dir, names: list[str]) -> None:
    f = Path(logs_dir) / UNUSED
    tmp = f.with_name(UNUSED + ".tmp")
    tmp.write_text("".join(n + "\n" for n in names), encoding="utf-8")
    os.replace(tmp, f)


def mark_unused(logs_dir, names: Iterable[str]) -> list[str]:
    """Adds log file names to unused.txt (no duplicates). Returns the names newly added. Never raises."""
    try:
        have = read_unused(logs_dir)
        new = [n for n in dict.fromkeys(names) if n not in have]
        if new:
            Path(logs_dir).mkdir(parents=True, exist_ok=True)
            _write_unused(logs_dir, have + new)
        return new
    except OSError:
        return []


def clean_plan(logs_dir, all: bool) -> list[Path]:  # noqa: A002  (the spec's name)
    """The logs `hoveraim clean` would delete: unused ones (or every log in logs/, not logs/old/), never the active one."""
    active = active_log(logs_dir)
    if all:
        files = _logs(logs_dir)
    else:
        files = [Path(logs_dir) / n for n in read_unused(logs_dir)]
        files = [p for p in files if p.is_file()]
    return [p for p in files if p != active]


def _size(paths: list[Path]) -> int:
    total = 0
    for p in paths:
        try:
            total += p.stat().st_size
        except OSError:
            pass
    return total


def mb(n_bytes: int) -> str:
    return f"{n_bytes / 1e6:.1f} MB" if n_bytes < 10e6 else f"{n_bytes / 1e6:.0f} MB"


def run_clean(logs_dir, all_logs: bool, yes: bool, input_fn: Callable[[str], str] = input) -> int:
    """hoveraim clean [--all] [--yes]: shows what would go, asks, deletes. Returns 0."""
    logs_dir = Path(logs_dir)
    plan = clean_plan(logs_dir, all_logs)
    active = active_log(logs_dir)
    if active is not None:
        print(f"Skipping {active.name}: OpenTabletDriver may still be writing it.")
    if not plan:
        if all_logs:
            print(f"No logs to delete in {logs_dir}.")
        else:
            print("No unused logs. A log is marked unused when hoveraim report, tune or progress finds no play in it.")
        return 0
    what = "logs" if all_logs else "unused logs"
    n = len(plan)
    print(f"{n} {what if n != 1 else what[:-1]}, {mb(_size(plan))}, in {logs_dir}.")
    if all_logs:
        print("Every play in them leaves tune and report. progress keeps the plays it has already measured "
              "(logs/old/ is not touched).")
    if not yes:
        try:
            answer = input_fn("Delete them? [y/N] ")
        except (EOFError, KeyboardInterrupt):
            answer = ""
        if answer.strip().lower() not in ("y", "yes"):
            print("Nothing deleted.")
            return 0
    freed, gone = 0, []
    for p in plan:
        try:
            size = p.stat().st_size
            p.unlink()
        except OSError as e:
            print(f"Could not delete {p.name}: {e}")
            continue
        freed += size
        gone.append(p.name)
    try:
        if (logs_dir / UNUSED).exists():
            _write_unused(logs_dir, [x for x in read_unused(logs_dir) if x not in gone and (logs_dir / x).exists()])
    except OSError:
        pass
    print(f"Deleted {len(gone)} log{'s' if len(gone) != 1 else ''}, freed {mb(freed)}.")
    return 0


def disk_use(logs_dir) -> tuple[int, int]:
    """(number of logs in logs/, their total bytes)."""
    files = _logs(logs_dir)
    return len(files), _size(files)
