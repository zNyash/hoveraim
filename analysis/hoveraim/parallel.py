"""How many worker processes to use, and running them at low priority so the PC (and osu!) stay responsive."""
from __future__ import annotations

import multiprocessing as mp
import os
from collections.abc import Callable, Sequence

from .paths import LOW_NICE as LOW_PRIORITY  # noqa: F401  nice value for workers and the simulator
from .paths import lower_priority as _lower_priority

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
    """Low priority for this process and its children: nice LOW_PRIORITY on Linux (never lowers it),
    below-normal priority class on Windows."""
    _lower_priority()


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
