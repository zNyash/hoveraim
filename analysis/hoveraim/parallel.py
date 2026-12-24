"""How many worker processes to use, and running them at low priority so the PC (and osu!) stay responsive."""
from __future__ import annotations

import multiprocessing as mp
import os
from collections.abc import Callable, Sequence

LOW_PRIORITY = 10  # nice value for workers and the simulator: they get the CPU only when nothing else wants it
THREAD_CHOICES = ("full", "half", "quarter")
DEFAULT_THREADS = "half"


def threads_from(spec: str | int | None, cpus: int | None = None) -> int:
    """'full', 'half', 'quarter' of the logical CPUs, or a number (at most the CPU count). Always at least 1."""
    cpus = max(1, cpus or os.cpu_count() or 1)
    if spec is None:
        spec = DEFAULT_THREADS
    if isinstance(spec, str):
        s = spec.strip().lower()
        if s in THREAD_CHOICES:
            return max(1, cpus // {"full": 1, "half": 2, "quarter": 4}[s])
        try:
            spec = int(s)
        except ValueError:
            raise ValueError(f"threads must be full, half, quarter or a number, not {spec!r}") from None
    if spec < 1:
        raise ValueError(f"threads must be at least 1, not {spec}")
    return min(int(spec), cpus)  # more workers than CPU threads only adds switching


def lower_priority() -> None:
    """Raise this process's nice value to LOW_PRIORITY (never lowers it; children inherit it)."""
    try:
        cur = os.getpriority(os.PRIO_PROCESS, 0)
        if cur < LOW_PRIORITY:
            os.setpriority(os.PRIO_PROCESS, 0, LOW_PRIORITY)
    except (AttributeError, OSError):  # no nice on this platform, or not allowed: run as is
        pass


def context():
    """fork where there is one: workers then share the parent's loaded logs instead of copying them."""
    try:
        return mp.get_context("fork")
    except ValueError:
        return mp.get_context("spawn")


_TASK: tuple[Callable, Sequence] | None = None


def _run_index(i: int):
    fn, items = _TASK  # type: ignore[misc]
    return fn(items[i])


def _init_fork(task) -> None:
    global _TASK
    _TASK = task
    lower_priority()


def pmap(fn: Callable, items: Sequence, threads: int) -> list:
    """[fn(x) for x in items] on `threads` low-priority worker processes, in order. fn must be module-level.
    With fork the items are not copied to the workers; they read the parent's. One thread or one item runs
    here in this process (at its own priority)."""
    items = list(items)
    if threads <= 1 or len(items) <= 1:
        return [fn(x) for x in items]  # nothing to share out: no worker processes at all
    n = min(threads, len(items))
    ctx = context()
    if ctx.get_start_method() == "fork":
        with ctx.Pool(n, initializer=_init_fork, initargs=((fn, items),)) as pool:
            return pool.map(_run_index, range(len(items)), chunksize=1)
    with ctx.Pool(n, initializer=lower_priority) as pool:
        return pool.map(fn, items, chunksize=1)
