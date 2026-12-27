"""Searching for the slider values: objective, search passes, sampling, the preset picks and `fit_presets`."""
from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .analyze import Play
from .evaluator import make_evaluator
from .progress_line import Progress
from .score import OFF_PREFIX, Metrics
from .settings import LAG_KEYS, PRESETS, SEARCH, STEADY_KEYS

# Searched on a log scale (a step from 2 to 3 Hz matters as much as one from 12 to 18 Hz), with extra steps so the
# last pass moves by about 13% at most.
LOG_SEARCH = {"ShakeSmoothingHz"}
EXTRA_STEPS = {"ShakeSmoothingHz": 2}


def tune_input_key(plays, options: dict, version: str) -> str:
    """Everything a tune's result depends on: the tool version, each play's files (the same key the analysis
    cache uses, with how each play was synced) and the options that change the result (presets chosen,
    --no-braking, --no-stream-steadiness, the simulator's files and defaults). Same key, same tune."""
    import hashlib

    from .analysis_cache import play_cache_key
    keys = []
    for p in plays:
        tosu, replay = getattr(p, "tosu", None), getattr(p, "replay", None)
        if tosu is not None:
            src, md5 = tosu, tosu.md5
        else:
            src, md5 = getattr(p, "replay_path", None) or repr(p), (replay.beatmap_md5 if replay is not None else "")
        sync = getattr(p, "sync", None)
        # how the play was matched up too: another osu! resolution gives another playfield, so another tune
        extra = repr([getattr(sync, k, None) for k in ("pf", "offset_s", "speed", "drift")])
        keys.append(play_cache_key(src, getattr(getattr(p, "log", None), "paths", []), md5, version, extra))
    text = json.dumps([version, sorted(keys), sorted((str(k), repr(v)) for k, v in options.items())])
    return hashlib.sha256(text.encode()).hexdigest()


# ---------- fitting ----------

def objective(m: Metrics, budget: tuple[float, ...] = PRESETS["balanced"]) -> float:
    """Steadiness only, lower is better; inf over the lag budget. Each of STEADY_KEYS counts as a fraction of
    its value with smoothing off (off_* keys), so a 0.2 mm wobble and a 10 osu!px stop distance weigh the
    same. Lag only decides what is allowed (budget: one limit per LAG_KEYS entry; a lag that could not be
    measured counts as over it); stream_shape_mm (lag along the path) is reported, not scored."""
    if not m:
        return np.inf
    for k, limit in zip(LAG_KEYS, budget):
        lag = m.get(k, 0.0)  # a key the evaluator doesn't give is not limited; a lag it couldn't measure is
        if not np.isfinite(lag) or lag > limit:
            return np.inf
    total = 0.0
    for k in STEADY_KEYS:
        v = m.get(k, float("nan"))
        if not np.isfinite(v):
            continue
        ref = m.get(OFF_PREFIX + k, float("nan"))
        total += v / ref if np.isfinite(ref) and ref > 0 else v
    return total


@dataclass
class _Memo:
    """One shared cache: no setting is simulated twice. many() runs the new ones side by side."""
    evaluate: Callable[[dict], Metrics]
    cache: dict[str, Metrics] = field(default_factory=dict)

    def __call__(self, params: dict) -> Metrics:
        return self.many([params])[0]

    def many(self, plist: list[dict]) -> list[Metrics]:
        keys = [json.dumps(p, sort_keys=True) for p in plist]
        todo: dict[str, dict] = {}
        for k, p in zip(keys, plist):
            if k not in self.cache and k not in todo:
                todo[k] = p
        if todo:
            batch = getattr(self.evaluate, "many", None)
            res = batch(list(todo.values())) if batch else [self.evaluate(p) for p in todo.values()]
            self.cache.update(zip(todo, res))
        return [self.cache[k] for k in keys]


def _memo(evaluate: Callable[[dict], Metrics]) -> _Memo:
    return evaluate if isinstance(evaluate, _Memo) else _Memo(evaluate)


def _candidates(name: str, lo: float, hi: float, steps: int) -> np.ndarray:
    n = steps + EXTRA_STEPS.get(name, 0)
    if name in LOG_SEARCH and lo > 0:
        return np.geomspace(lo, hi, n)
    return np.linspace(lo, hi, n)


def _narrow(name: str, cur: float, lo: float, hi: float, bounds: dict | None = None) -> tuple[float, float]:
    """The next pass's range: centred on the best value, half as wide (in log terms for LOG_SEARCH), inside
    bounds (default SEARCH)."""
    blo, bhi = (bounds or SEARCH)[name]
    if name in LOG_SEARCH and lo > 0 and cur > 0:
        f = (hi / lo) ** 0.25
        return max(blo, cur / f), min(bhi, cur * f)
    return max(blo, cur - (hi - lo) / 4), min(bhi, cur + (hi - lo) / 4)


def _own_settings(p: dict, base: dict) -> dict:
    """The sliders the search found, with the settings it never changes taken from base."""
    return dict(p, PredictionEnabled=base.get("PredictionEnabled", False),
                PredictionMs=base.get("PredictionMs", 0.0))


def _locked(p: dict, search: dict) -> dict:
    """p with every slider whose range in `search` is a single value set to that value."""
    return dict(p, **{k: float(lo) for k, (lo, hi) in search.items() if lo == hi})


def _search(evaluate: _Memo, base: dict, budget: tuple[float, float],
            passes: int, steps: int, start: dict | None = None,
            progress: Progress | None = None, top: list | None = None,
            search: dict | None = None) -> tuple[dict | None, Metrics]:
    """Coordinate search over `search` (default SEARCH) within one lag budget, from `start` (default base).
    A slider whose range is a single value is locked there. (None, {}) if no candidate met the budget. A
    coordinate's candidates only differ in that slider, so they are evaluated together and then compared in
    order, exactly as one at a time.
    top: if given, gets (objective, settings) of every evaluated setting within the budget."""
    search = SEARCH if search is None else search
    cur = _locked(dict(start if start is not None else base), search)
    best_metrics = evaluate(cur)
    best_score = objective(best_metrics, budget)
    found = np.isfinite(best_score)
    if top is not None and found:
        top.append((best_score, _own_settings(cur, base)))
    ranges = dict(search)
    for i in range(passes):
        for name, (lo, hi) in ranges.items():
            if lo == hi:
                continue  # locked
            if progress is not None:
                progress.step(f"pass {i + 1}/{passes}, {name}")
            cands = [dict(cur, **{name: float(v)}) for v in _candidates(name, lo, hi, steps)]
            for cand, m in zip(cands, evaluate.many(cands)):
                sc = objective(m, budget)
                if top is not None and np.isfinite(sc):
                    top.append((sc, _own_settings(cand, base)))
                if sc < best_score:
                    best_score, best_metrics, cur, found = sc, m, cand, True
        ranges = {k: (lo, hi) if lo == hi else _narrow(k, cur[k], lo, hi, search) for k, (lo, hi) in ranges.items()}
    if not found:
        return None, {}
    return _own_settings(cur, base), best_metrics


def lightest(base: dict) -> dict:
    """The least smoothing the search may use: a start that meets tight budgets when base does not (one slider
    at a time from a heavy base may never get there)."""
    return dict(base, ShakeSmoothingHz=SEARCH["ShakeSmoothingHz"][1], SpeedRelease=SEARCH["SpeedRelease"][1],
                BrakingWeight=SEARCH["BrakingWeight"][0], StreamSteadiness=SEARCH["StreamSteadiness"][0])


SAMPLE_SIZE = 28
SAMPLE_ABOVE = 40  # more good plays than this: search on a sample, confirm on all
SAMPLE_MAX_PER_MAP = 2
CONFIRM_TOP = 3  # best settings per preset (on the sample) a preset falls back on when its best fails on all plays


def _map_key(p) -> str:
    rep = getattr(p, "replay", None)
    if rep is not None and getattr(rep, "beatmap_md5", None):
        return rep.beatmap_md5
    tp = getattr(p, "tosu", None)
    if tp is not None and getattr(tp, "md5", None):
        return tp.md5
    bm = p.beatmap
    return f"{bm.title}|{bm.version}|{len(bm.objects)}"


def _play_features(p) -> tuple[float, float, float]:
    """(stream share, jump count, length in s) of the part of the map the play covers. Stream share: share of
    consecutive notes at most 120 ms apart; jumps as PlayPre counts them."""
    lo, hi = p.song_range
    objs = [o for o in p.beatmap.objects if lo <= o.time_ms <= hi]
    if len(objs) < 2:
        return 0.0, 0.0, max(0.0, (hi - lo) / 1000.0)
    t = np.array([o.time_ms for o in objs])
    xy = np.array([[o.x, o.y] for o in objs])
    gap = np.diff(t)
    dist = np.linalg.norm(np.diff(xy, axis=0), axis=1)
    not_slider = np.array([o.kind != "slider" for o in objs[:-1]])
    jumps = int(np.sum(not_slider & (dist > 4 * p.beatmap.radius_osupx) & (gap > 120)))
    return float(np.mean(gap <= 120)), float(jumps), (hi - lo) / 1000.0


def pick_sample(plays: list, n: int = SAMPLE_SIZE, max_per_map: int = SAMPLE_MAX_PER_MAP) -> list[int]:
    """Indices of up to n plays that cover the data: the longest play and the ones with the most and least
    streams and the most jumps first, then each next play the one farthest (in ranked stream share, jump count
    and length) from those already picked. Plays of a map not yet picked come first; at most max_per_map plays
    per map. Deterministic: the same plays give the same sample. Sorted."""
    k = len(plays)
    if k == 0:
        return []
    f = np.array([_play_features(p) for p in plays], float)
    ranks = np.empty_like(f)
    for j in range(f.shape[1]):
        r = np.empty(k)
        r[np.argsort(f[:, j], kind="stable")] = np.arange(k)
        ranks[:, j] = r / max(k - 1, 1)
    maps = [_map_key(p) for p in plays]
    count: dict[str, int] = {}
    chosen: list[int] = []

    def take(i):
        chosen.append(i)
        count[maps[i]] = count.get(maps[i], 0) + 1

    for i in (int(np.argmax(f[:, 2])), int(np.argmax(f[:, 0])), int(np.argmin(f[:, 0])), int(np.argmax(f[:, 1]))):
        if len(chosen) < n and i not in chosen and count.get(maps[i], 0) == 0:
            take(i)
    while len(chosen) < n:
        left = [i for i in range(k) if i not in chosen and count.get(maps[i], 0) < max_per_map]
        if not left:
            break
        fresh = [i for i in left if count.get(maps[i], 0) == 0]
        pool = fresh or left
        if chosen:
            d = np.min(np.linalg.norm(ranks[pool][:, None, :] - ranks[chosen][None, :, :], axis=2), axis=1)
            take(pool[int(np.argmax(d))])  # argmax: the first on ties
        else:
            take(pool[0])
    return sorted(chosen)


LAG_SCALE_RANGE = (0.5, 2.0)


def _lag_scale(all_ms: list[Metrics], sample_ms: list[Metrics]) -> dict[str, float]:
    """Per lag measure: (sum on all plays) / (sum on the sample) over the same settings; 1 where unmeasured."""
    out = {}
    for k in LAG_KEYS:
        a = [m.get(k, np.nan) for m in all_ms]
        s = [m.get(k, np.nan) for m in sample_ms]
        ok = [i for i in range(len(a)) if np.isfinite(a[i]) and np.isfinite(s[i])]
        sa, ss = sum(a[i] for i in ok), sum(s[i] for i in ok)
        out[k] = float(np.clip(sa / ss, *LAG_SCALE_RANGE)) if ok and sa > 0 and ss > 0 else 1.0
    return out


def _best_distinct(top: list, k: int) -> list[dict]:
    out, seen = [], set()
    for _, p in sorted(top, key=lambda sp: sp[0]):
        key = json.dumps(p, sort_keys=True)
        if key not in seen:
            seen.add(key)
            out.append(p)
        if len(out) == k:
            break
    return out


MIN_LANDING_GAIN = 0.02  # braking stays only if it brings stop distance or overshoot down by at least this share
MIN_WOBBLE_GAIN = 0.02   # stream steadiness stays only if it brings stream wobble down by at least this share


def _within(m: Metrics, budget) -> bool:
    return bool(m) and bool(np.isfinite(objective(m, budget)))


def _measure(m: Metrics, k: str) -> float:
    v = m.get(k, float("nan"))
    return float(v) if isinstance(v, (int, float)) and np.isfinite(v) else float("nan")


def _gain(with_: Metrics, without: Metrics, k: str) -> float:
    """The share by which `with_` lowers measure k against `without` (NaN when either is unmeasured)."""
    a, b = _measure(with_, k), _measure(without, k)
    return 1.0 - a / b if np.isfinite(a) and np.isfinite(b) and b > 0 else float("nan")


def _lowers(with_: Metrics, without: Metrics, k: str, min_gain: float) -> bool:
    a, b = _measure(with_, k), _measure(without, k)
    return bool(np.isfinite(a) and np.isfinite(b) and b > 0 and a <= (1.0 - min_gain) * b)


def _pct(g: float) -> str:
    return f"{g * 100:.1f}%"


def _choose_braking(a: tuple, b: tuple, budget) -> tuple[tuple, list[str]]:
    """a: the search with braking free, b: the same with braking locked at 0 (all-plays metrics). Braking stays
    only if it brings stop distance or overshoot down by MIN_LANDING_GAIN; the pick and its note."""
    (pa, ma), (pb, mb) = a, b
    fa, fb = pa is not None and _within(ma, budget), pb is not None and _within(mb, budget)
    if not fa and not fb:
        return (None, {}), []
    if not fb:
        return a, (["Braking on: without it no setting met this budget."] if pa["BrakingWeight"] > 0 else [])
    if not fa:
        return b, []
    if not pa["BrakingWeight"] > 0:  # the search itself left braking off: both are braking-free settings
        return (a if objective(ma, budget) < objective(mb, budget) else b), []
    gs, go = _gain(ma, mb, "stop_error_osupx"), _gain(ma, mb, "jump_overshoot_mm")
    kept = [(g, what) for g, what, k in ((gs, "stop distance", "stop_error_osupx"),
                                         (go, "overshoot", "jump_overshoot_mm"))
            if _lowers(ma, mb, k, MIN_LANDING_GAIN)]
    if kept:
        g, what = max(kept, key=lambda gw: gw[0])
        return a, [f"Braking on: it brought {what} down {_pct(g)}."]
    gains = [g for g in (gs, go) if np.isfinite(g)]
    if not gains:
        return b, ["Braking off: its effect on landing could not be measured."]
    return b, [f"Braking off: it improved landing by only {_pct(max(gains))} (needs 2%)."]


def _stream_test(pick: tuple, budget, full: _Memo) -> tuple[tuple, list[str]]:
    """Stream steadiness stays only if it brings stream wobble down by MIN_WOBBLE_GAIN, or if the setting without
    it goes over the lag budget. The setting without it is measured on all plays."""
    p, m = pick
    if p is None or not p.get("StreamSteadiness", 0.0) > 0:
        return pick, []
    z = dict(p, StreamSteadiness=0.0)
    mz = full(z)
    if not _within(mz, budget):
        return pick, ["Stream steadiness on: without it this preset goes over its lag budget."]
    g = _gain(m, mz, "stream_wobble_mm")
    if _lowers(m, mz, "stream_wobble_mm", MIN_WOBBLE_GAIN):
        return pick, [f"Stream steadiness on: it lowered stream wobble {_pct(g)}."]
    if not np.isfinite(g):
        return (z, mz), ["Stream steadiness off: its effect on stream wobble could not be measured."]
    return (z, mz), [f"Stream steadiness off: it lowered stream wobble by only {_pct(g)} (needs 2%)."]


def _confirm(tops: list[list], extra: list[list[dict]], budget, full: _Memo) -> list[tuple]:
    """Each search's best setting (found on the sample) measured on all plays, all in one batch. One over the
    budget there falls back, in a second batch, on its search's next best few and `extra` (per search: tighter
    presets' final settings and the lightest setting, locked as that search is); the steadiest one within the
    budget wins. Returns (params | None, all-plays metrics) per search."""
    cands = [_best_distinct(top, CONFIRM_TOP) for top in tops]
    firsts = full.many([c[0] for c in cands if c])
    out: list = [None] * len(tops)
    it = iter(firsts)
    for i, c in enumerate(cands):
        if c:
            m = next(it)
            if _within(m, budget):
                out[i] = (c[0], m)
    pools = {i: _best_distinct([(0, p) for p in cands[i] + extra[i]], 10 ** 6) for i in range(len(tops))
             if out[i] is None}
    flat = [p for i in pools for p in pools[i]]
    ms = dict(zip([json.dumps(p, sort_keys=True) for p in flat], full.many(flat)))
    for i, pool in pools.items():
        ok = [p for p in pool if _within(ms[json.dumps(p, sort_keys=True)], budget)]
        if ok:
            p = min(ok, key=lambda p: objective(ms[json.dumps(p, sort_keys=True)], budget))
            out[i] = (p, ms[json.dumps(p, sort_keys=True)])
        else:
            out[i] = (None, {})
    return out


def fit_presets(plays: list[Play], base: dict, evaluate: Callable[[dict], Metrics] | None = None,
                sim_path: Path | None = None, passes: int = 3, steps: int = 5,
                threads: int = 1, progress: Progress | None = None, sample_size: int = SAMPLE_SIZE,
                sample_above: float = SAMPLE_ABOVE, *, no_braking: bool = False, no_stream: bool = False,
                only: list[str] | None = None,
                notes: dict[str, list[str]] | None = None) -> dict[str, tuple[dict | None, Metrics]]:
    """Best setting within each preset's lag budget. One shared cache: no setting is simulated twice.
    Never changes prediction. progress: phases are named after the presets.

    Sliders must earn their place: each preset is searched twice, with braking free and with it locked at 0, and
    keeps braking only if it brings stop distance or overshoot down by MIN_LANDING_GAIN; stream steadiness then
    stays only if it brings stream wobble down by MIN_WOBBLE_GAIN (or the preset goes over budget without it).
    no_braking: only the braking-free search runs. no_stream: stream steadiness locked at 0. only: the presets to
    fit (in PRESETS order; the result holds only these). notes: filled with each preset's note lines (why braking
    and stream steadiness are on or off).

    With more than sample_above plays (and an evaluator that can score a subset), the searches run on
    pick_sample(plays) (lag calibrated to all plays) and their best settings are then checked on all plays;
    one over its budget there falls back on its next best few. Metrics returned are always all-plays metrics.
    Presets are fitted tightest budget first, each starting from the tighter presets' final settings, and a
    looser preset takes a tighter one's final setting (with its notes) when that scores better within its budget."""
    unknown = sorted(set(only or []) - set(PRESETS))
    if unknown:
        raise ValueError(f"unknown preset {', '.join(unknown)} (choose from {', '.join(PRESETS)})")
    names = list(PRESETS) if only is None else [n for n in PRESETS if n in set(only)]
    own = evaluate is None
    progress = progress if progress is not None else Progress(out=None)
    ev = make_evaluator(plays, sim_path, threads, progress) if own else evaluate
    search_a = dict(SEARCH)
    if no_stream:
        search_a["StreamSteadiness"] = (0.0, 0.0)
    search_b = dict(search_a, BrakingWeight=(0.0, 0.0))
    variants = [search_b] if no_braking else [search_a, search_b]
    try:
        full = _memo(ev)
        sample = None
        if len(plays) > sample_above and hasattr(ev, "subset"):
            sample = pick_sample(plays, sample_size)
        run = _memo(ev.subset(sample)) if sample is not None else full
        n_search = len(sample) if sample is not None else len(plays)
        scale = {k: 1.0 for k in LAG_KEYS}
        if sample is not None:
            # Lag on the sample runs a few % apart from lag on all plays, by about the same factor at any
            # setting. Measured on two settings, the sample search then aims at each budget on all plays.
            progress.phase("calibrate sample", plays=len(plays))
            refs = [_locked(dict(base), variants[0]), _locked(lightest(base), variants[0])]
            scale = _lag_scale(full.many(refs), run.many(refs))
        final: dict[str, tuple[dict | None, Metrics]] = {}
        final_notes: dict[str, list[str]] = {}
        # Tightest budget first. A setting that met a tighter budget meets every looser one, so each search
        # starts from the best of base, the lightest setting and the tighter presets' final settings.
        for name, budget in sorted(((n, PRESETS[n]) for n in names), key=lambda kv: kv[1]):
            progress.phase(name, plays=n_search)
            progress.plan(sum(passes * sum(lo != hi for lo, hi in search.values()) for search in variants))
            sb = tuple(b / scale[k] for k, b in zip(LAG_KEYS, budget))
            tighter = [p for p, _ in final.values() if p is not None]
            found, tops, extra = [], [], []
            for search in variants:
                seeds = [_locked(dict(base), search), _locked(lightest(base), search)] + \
                        [_locked(p, search) for p in tighter]
                scored = run.many(seeds)
                start = seeds[min(range(len(seeds)), key=lambda i: objective(scored[i], sb))]
                top: list = []
                found.append(_search(run, base, sb, passes, steps, start, progress, top, search))
                tops.append(top)
                extra.append([_locked(p, search) for p in tighter]
                             + [_own_settings(_locked(lightest(base), search), base)])
            if sample is not None:
                progress.phase("confirm on all plays", plays=len(plays))
                found = _confirm(tops, extra, budget, full)
            if no_braking:
                pick, ns = found[0], ["Braking off (--no-braking)."]
            else:
                pick, ns = _choose_braking(found[0], found[1], budget)
            if no_stream:
                ns.append("Stream steadiness off (--no-stream-steadiness).")
            else:
                pick, more = _stream_test(pick, budget, full)
                ns += more
            best, best_notes = pick, ns
            best_score = objective(pick[1], budget) if pick[0] is not None else np.inf
            for n, (p, m) in final.items():  # a looser preset is never shakier than a tighter one
                if p is not None and objective(m, budget) < best_score:
                    best, best_notes, best_score = (p, m), list(final_notes[n]), objective(m, budget)
            final[name] = best
            final_notes[name] = best_notes if best[0] is not None else []
        if notes is not None:
            notes.update({n: list(final_notes[n]) for n in names})
        return {name: final[name] for name in names}
    except BaseException:
        if own:
            ev.terminate()  # Ctrl+C or an error: don't wait for the workers
        raise
    finally:
        if own:
            ev.close()


def fit(plays: list[Play], base: dict, evaluate: Callable[[dict], Metrics] | None = None,
        sim_path: Path | None = None, passes: int = 3, steps: int = 5,
        threads: int = 1) -> tuple[dict, Metrics, Metrics]:
    """The balanced preset alone. Returns (params, before, after); params = base if nothing met the budget."""
    own = evaluate is None
    ev = make_evaluator(plays, sim_path, threads) if own else evaluate
    try:
        run = _memo(ev)
        before = run(dict(base))
        params, after = _search(run, base, PRESETS["balanced"], passes, steps)
        return (params, before, after) if params is not None else (dict(base), before, before)
    except BaseException:
        if own:
            ev.terminate()  # Ctrl+C or an error: don't wait for the workers
        raise
    finally:
        if own:
            ev.close()
