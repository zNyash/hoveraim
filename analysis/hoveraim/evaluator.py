"""Running a set of plays through the simulator, many parameter sets at a time, in worker processes."""
from __future__ import annotations

import os
import shutil
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .analyze import Play
from .haimlog import read_haim
from .parallel import context, lower_priority
from .paths import process_priority
from .progress_line import Progress
from .pen import forget_pen
from .score import OFF_PREFIX, Metrics, PlayPre, _LogPre, _mean_metrics, score
from .settings import LAG_KEYS, PASSTHROUGH, STEADY_KEYS
from .sim import SimServer, default_sim


@dataclass
class _Group:
    """Plays that share log files: simulated together, each file once per parameter set."""
    plays: list[int]
    files: list[Path]
    t0: float
    t1: float
    cost: float = 0.0


def _file_span(path: Path) -> tuple[float, float] | None:
    try:
        lg = read_haim(path)
    except (ValueError, OSError):
        return None
    return lg.span if len(lg.raw) else None


def _groups(plays: list[Play]) -> list[_Group]:
    """Per log track: the same --from/--to as always (all its plays, ±1 s), but each play only needs the files
    whose pen samples reach into it, so plays on separate files can be simulated apart."""
    by_log: dict[Path, list[int]] = {}
    for i, p in enumerate(plays):
        by_log.setdefault(p.log.path, []).append(i)
    out = []
    for idxs in by_log.values():
        ps = [plays[i] for i in idxs]
        w = [p.sync.wall_of_song(list(p.song_range)) for p in ps]
        t0, t1 = min(a for a, _ in w) - 1.0, max(b for _, b in w) + 1.0
        paths = list(ps[0].log.paths)
        spans = [_file_span(fp) for fp in paths]
        need = [{k for k, sp in enumerate(spans) if sp is None or (sp[0] <= b and sp[1] >= a)} for a, b in w]
        comps: list[tuple[list[int], set[int]]] = []
        for i, files in zip(idxs, need):
            hit = [c for c in comps if c[1] & files]
            merged = ([i] + [j for c in hit for j in c[0]], files.union(*[c[1] for c in hit]))
            comps = [c for c in comps if not (c[1] & files)] + [merged]
        for members, files in comps:
            fl = [paths[k] for k in sorted(files)]
            cost = sum((min(sp[1], t1) - max(sp[0], t0)) if sp else t1 - t0 for sp in (spans[k] for k in sorted(files)))
            out.append(_Group(sorted(members), fl, t0, t1, cost))
    return out


_W: dict = {}


def _worker_init(pres: list[PlayPre], groups: list[_Group], sim_path: Path, out_dir: Path) -> None:
    lower_priority()
    _W.update(pres=pres, groups=groups, sim_path=sim_path, out_dir=out_dir, sim=None, ran=set())


def _worker_sim() -> SimServer:
    if _W.get("sim") is None:
        _W["sim"] = SimServer(_W["sim_path"], _W["out_dir"])
    return _W["sim"]


def _worker_run(gi: int, params: dict, only: list[int] | None = None) -> list[Metrics]:
    """Simulates group gi with params and scores its plays (only those in `only`, when given)."""
    g: _Group = _W["groups"][gi]
    _W["ran"].add(gi)
    sim = _worker_sim()
    params = {k: v for k, v in params.items() if not k.startswith("_")}  # "_" keys are not filter settings
    parts = [sim.run(fp, params, g.t0, g.t1) for fp in g.files]
    t = np.concatenate([pt for pt, _ in parts]) if parts else np.zeros(0)
    units = np.concatenate([pu for _, pu in parts]) if parts else np.zeros((0, 2))
    order = np.argsort(t, kind="stable")
    t, units = t[order], units[order]
    pres = _W["pres"]
    return [score(t, units, pres[i].play, pres[i]) for i in (g.plays if only is None else only)]


def _worker_info() -> dict:
    sim = _W.get("sim")
    pid = sim.proc.pid if sim is not None and sim.proc.poll() is None else None
    return {"pid": os.getpid(), "nice": process_priority(0), "sim_pid": pid,
            "sim_nice": process_priority(pid) if pid else None, "groups_run": sorted(_W["ran"])}


def _worker_main(tasks, results, *init) -> None:
    import signal
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # Ctrl+C is the main process's to handle: it stops us
    _worker_init(*init)
    try:
        while True:
            item = tasks.get()
            if item is None:
                break
            i, fn, args = item
            try:
                results.put((i, True, fn(*args)))
            except Exception as e:  # noqa: BLE001  reported by the main process
                results.put((i, False, f"{type(e).__name__}: {e}"))
    finally:
        if _W.get("sim") is not None:
            _W["sim"].close()


class _Workers:
    """Worker processes with a queue each, so a job can be sent to a chosen worker."""

    def __init__(self, n: int, init: tuple):
        import queue
        self._empty = queue.Empty
        ctx = context()
        self.results = ctx.Queue()
        self.tasks = [ctx.Queue() for _ in range(n)]
        self.procs = [ctx.Process(target=_worker_main, args=(q, self.results, *init), daemon=True) for q in self.tasks]
        for p in self.procs:
            p.start()

    def run(self, jobs: list[tuple[int, Callable, tuple]], on_result: Callable[[int], None] | None = None) -> list:
        """jobs: (worker, fn, args); results in the same order. Raises if a job fails or a worker dies.
        on_result(i): called here, in the parent, as each job's result comes back (for progress)."""
        for i, (w, fn, args) in enumerate(jobs):
            self.tasks[w].put((i, fn, args))
        out: list = [None] * len(jobs)
        left = len(jobs)
        while left:
            try:
                i, ok, val = self.results.get(timeout=1.0)
            except self._empty:
                dead = [p for p in self.procs if not p.is_alive()]
                if dead:
                    raise RuntimeError(f"a fit worker stopped unexpectedly (exit code {dead[0].exitcode})") from None
                continue
            if not ok:
                raise RuntimeError(val)
            out[i] = val
            left -= 1
            if on_result is not None:
                on_result(i)
        return out

    def close(self) -> None:
        for q in self.tasks:
            q.put(None)
        for p in self.procs:
            p.join(timeout=15)
        self.terminate()

    def terminate(self) -> None:
        for p in self.procs:
            if p.is_alive():
                p.terminate()
        for p in self.procs:
            p.join(timeout=5)
            if p.is_alive():
                p.kill()
                p.join()
        for q in self.tasks + [self.results]:
            q.cancel_join_thread()
            q.close()


def _assign(groups: list[_Group], n: int) -> list[list[int]]:
    """Workers for each group. With at least as many groups as workers each group gets one (longest first onto
    the least busy worker), so each simulator only ever reads its own groups' logs; with fewer groups, each
    group is shared by several workers."""
    order = sorted(range(len(groups)), key=lambda g: -groups[g].cost)
    owners: list[list[int]] = [[] for _ in groups]
    if len(groups) >= n:
        load = [0.0] * n
        for g in order:
            w = int(np.argmin(load))
            owners[g].append(w)
            load[w] += max(groups[g].cost, 1e-9)
    else:
        for w in range(n):
            owners[order[w % len(groups)]].append(w)
    return owners


class Evaluator:
    """Scores parameter sets on the plays with the real filter. Each of `threads` low-priority worker
    processes keeps one simulator running for the play groups it owns; independent parameter sets and play
    groups run side by side. Use as a context manager, or close() it; terminate() on an error or Ctrl+C."""

    def __init__(self, plays: list[Play], sim_path: Path | None = None, threads: int = 1,
                 progress: Progress | None = None):
        self.progress = progress if progress is not None else Progress(out=None)
        self.plays = list(plays)
        pres: list[PlayPre | None] = [None] * len(self.plays)
        by_log: dict[int, list[int]] = {}
        for i, p in enumerate(self.plays):
            by_log.setdefault(id(p.log), []).append(i)
        for idx in by_log.values():  # one log at a time: its pen track is dropped once its plays have what they need
            log = self.plays[idx[0]].log
            log_pre = _LogPre(log)
            for i in idx:
                pres[i] = PlayPre(self.plays[i], log_pre)
            forget_pen([log])
        self.groups = _groups(self.plays)
        # results go back in the order score() always used: by track, then by play
        rank: dict[Path, int] = {}
        for p in self.plays:
            rank.setdefault(p.log.path, len(rank))
        self._order = sorted(range(len(self.plays)), key=lambda i: (rank[self.plays[i].log.path], i))
        self._out_dir = Path(tempfile.mkdtemp(prefix="hoveraim-sim-"))
        n = max(1, threads)
        self._n = n
        self._owners_by: dict[tuple | None, list[list[int]]] = {None: _assign(self.groups, n) if self.groups else []}
        sim = Path(default_sim() if sim_path is None else sim_path)
        self._workers: _Workers | None = _Workers(n, (pres, self.groups, sim, self._out_dir))
        self._baseline: dict[int, Metrics] | None = None

    def _owners(self, gis: list[int], key: tuple | None) -> dict[int, list[int]]:
        """Workers for each group run. A subset of the plays gets its own balanced assignment (kept), so a
        sample's groups are spread evenly over the workers; their simulators keep every log they have read."""
        if key not in self._owners_by:
            self._owners_by[key] = _assign([self.groups[g] for g in gis], self._n)
        own = self._owners_by[key]
        return {g: own[j] for j, g in enumerate(gis)} if key is not None else {g: own[g] for g in gis}

    def _run(self, plist: list[dict], plays: frozenset[int] | None = None) -> list[dict[int, Metrics]]:
        """Per parameter set: metrics per play index (only `plays`, when given: only their groups run)."""
        if plays is None:
            gis, key = list(range(len(self.groups))), None
        else:
            gis = [g for g, grp in enumerate(self.groups) if plays.intersection(grp.plays)]
            key = tuple(sorted(plays))
        owners = self._owners(gis, key)
        only = {g: (None if plays is None else [i for i in self.groups[g].plays if i in plays]) for g in gis}
        tasks = [(gi, k) for k in range(len(plist)) for gi in gis]
        tasks.sort(key=lambda gk: -self.groups[gk[0]].cost)  # longest first, so no worker is left with a big one
        jobs = [(owners[gi][k % len(owners[gi])], _worker_run, (gi, plist[k], only[gi])) for gi, k in tasks]
        self.progress.batch(len(plist), len(gis), plays=len(self.plays) if plays is None else len(plays))
        res = self._workers.run(jobs, on_result=lambda i: self.progress.tick(tasks[i][1]))
        per: list[dict[int, Metrics]] = [{} for _ in plist]
        for (gi, k), ms in zip(tasks, res):
            per[k].update(zip(self.groups[gi].plays if only[gi] is None else only[gi], ms))
        return per

    def worker_info(self) -> list[dict]:
        """Per worker: pid, nice, its simulator's pid and nice, and the play groups it has run."""
        return self._workers.run([(w, _worker_info, ()) for w in range(len(self._workers.procs))])

    def many(self, plist: list[dict], plays=None) -> list[Metrics]:
        """Metrics per parameter set, over all plays or only the play indices in `plays`."""
        plist = list(plist)
        if not plist:
            return []
        if self._baseline is None:  # smoothing off: what lag and steadiness are measured against (all plays)
            self.progress.push("baseline", plays=len(self.plays))  # inside the current phase, then back to it
            self._baseline = self._run([dict(plist[0], **PASSTHROUGH)])[0]
            self.progress.pop()
        sub = None if plays is None else frozenset(int(i) for i in plays)
        order = [i for i in self._order if sub is None or i in sub]
        base = [self._baseline[i] for i in order]
        return [self._combine([d[i] for i in order], base) for d in self._run(plist, sub)]

    def subset(self, plays) -> "_SubsetEvaluator":
        """The same workers and simulators, scoring only these plays (indices into self.plays)."""
        return _SubsetEvaluator(self, sorted(int(i) for i in plays))

    def _combine(self, ms: list[Metrics], base: list[Metrics] | None = None) -> Metrics:
        base = (self._baseline or []) if base is None else base
        for m, b in zip(ms, base):
            for k in LAG_KEYS:
                if k in m and k in b:
                    m[k] = m[k] - b[k]
        used = [i for i, m in enumerate(ms) if m]
        out = _mean_metrics([ms[i] for i in used])
        off = _mean_metrics([base[i] for i in used if i < len(base)])
        for k in STEADY_KEYS:
            out[OFF_PREFIX + k] = off.get(k, float("nan"))
        if not np.isfinite(out.get("lag_start_ms", 0.0)):
            out.pop("lag_start_ms")  # no play has a jump start: nothing to limit (objective counts NaN as over)
        return out

    def __call__(self, params: dict) -> Metrics:
        return self.many([params])[0]

    def close(self) -> None:
        """Let the workers finish and stop their simulators."""
        if self._workers is not None:
            w, self._workers = self._workers, None
            w.close()
        shutil.rmtree(self._out_dir, ignore_errors=True)

    def terminate(self) -> None:
        """Stop now (an error or Ctrl+C): workers are killed, their simulators die with them."""
        if self._workers is not None:
            w, self._workers = self._workers, None
            w.terminate()
        shutil.rmtree(self._out_dir, ignore_errors=True)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, *exc):
        self.terminate() if exc_type is not None else self.close()

    def __del__(self):
        try:
            self.terminate()
        except Exception:  # noqa: BLE001
            pass


@dataclass
class _SubsetEvaluator:
    ev: Evaluator
    plays: list[int]

    def many(self, plist: list[dict]) -> list[Metrics]:
        return self.ev.many(plist, plays=self.plays)

    def __call__(self, params: dict) -> Metrics:
        return self.many([params])[0]


def make_evaluator(plays: list[Play], sim_path: Path | None = None, threads: int = 1,
                   progress: Progress | None = None) -> Evaluator:
    return Evaluator(plays, sim_path, threads, progress)
