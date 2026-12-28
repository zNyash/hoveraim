"""Plays recorded from tosu (incl. failed/quit plays) and how to sync them to pen logs without a replay."""
from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np

from .beatmap import Beatmap
from .haimlog import HaimLog
from .mapping import Playfield, screen_to_osu
from .pen import pen_of
from .sync import SNAP_SCALE, PlaySync, _sample, fit_similarity, mismatch_reason

PLAY = 2
RETRY_JUMP_MS = 1000.0
GAP_S = 3.0
SEARCH_S = 0.40
OK_MEDIAN_RADII = 1.0
MIN_CIRCLES = 20


@dataclass
class TosuPlay:
    source: Path
    md5: str
    mods: int
    speed: float
    mode: int
    start_wall: float      # wall time at song time 0
    drift: float
    song_start_ms: float
    song_end_ms: float
    end_wall: float
    failed: bool
    paused: bool
    results: dict = field(default_factory=dict)  # tosu's own end-of-play numbers; {} for older recordings

    @property
    def name(self) -> str:
        return f"{self.source.name}@{self.start_wall:.0f}"

    @property
    def key(self) -> str:
        """Cache key: includes how far the play got, so a play read while still going is a different entry."""
        return f"tosu:{self.name}-{self.song_end_ms:.0f}"


def _runs(rows: list[dict]):
    run: list[dict] = []
    for r in rows:
        if r["state"] != PLAY:
            if run:
                yield run
            run = []
            continue
        if run and (r["md5"] != run[-1]["md5"] or r["live"] < run[-1]["live"] - RETRY_JUMP_MS
                    or r["t"] - run[-1]["t"] > GAP_S + (60.0 if run[-1]["paused"] or r["paused"] else 0.0)):
            yield run
            run = []
        run.append(r)
    if run:
        yield run


def _fit(run: list[dict], speed: float) -> tuple[float, float] | None:
    """Robust line wall = a + (live/speed/1000)*(1+drift) over samples where song time advances."""
    live = np.array([r["live"] for r in run], float)
    t = np.array([r["t"] for r in run], float)
    adv = np.r_[False, np.diff(live) > 0] & ~np.array([r["paused"] for r in run])
    if adv.sum() < 10:
        return None
    x, y = live[adv] / speed / 1000.0, t[adv]
    # piecewise: after a pause the intercept shifts; use the longest stretch without a time jump
    resid = y - x
    breaks = np.flatnonzero(np.abs(np.diff(resid)) > 0.5)
    seg = np.split(np.arange(len(x)), breaks + 1)
    first = seg[0]
    xs, ys = x[first], y[first]
    if len(xs) < 10:
        xs, ys = x, y
    slope, a = np.polyfit(xs, ys, 1)
    r = ys - (a + slope * xs)
    keep = np.abs(r - np.median(r)) < 3 * (np.median(np.abs(r - np.median(r))) + 1e-4)
    slope, a = np.polyfit(xs[keep], ys[keep], 1)
    return float(a), float(slope - 1.0)


def run_results(run: list[dict]) -> dict:
    """Hit counts, accuracy, combo and UR from the last row that has them; {} when none do."""
    last = next((r for r in reversed(run) if "hits" in r), None)
    if last is None:
        return {}
    out: dict = {"counts": [int(c) for c in last["hits"]]}
    if "acc" in last:
        out["accuracy"] = float(last["acc"]) / 100.0
    if "combo" in last:
        out["max_combo"] = int(last["combo"])
    if "ur" in last:
        out["ur"] = float(last["ur"])
    out["ur_source"] = "tosu"
    return out


def read_tosu_plays(paths: list[Path], min_length_ms: float = 5000) -> list[TosuPlay]:
    plays = []
    for path in paths:
        rows = []
        for line in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                rows.append(json.loads(line))
            except ValueError:
                continue
        for run in _runs(rows):
            speed = run[-1].get("rate") or 1.0
            fit = _fit(run, speed)
            if fit is None:
                continue
            live = [r["live"] for r in run]
            if max(live) - min(live) < min_length_ms:
                continue
            a, drift = fit
            plays.append(TosuPlay(Path(path), run[-1]["md5"], run[-1]["mods"], speed, run[-1]["mode"], a, drift,
                                  float(max(min(live), 0.0)), float(max(live)), run[-1]["t"],
                                  any(r["failed"] for r in run), any(r["paused"] for r in run),
                                  run_results(run)))
    return plays


def tosu_sync(start_wall: float, speed: float, drift: float = 0.0, pf: Playfield | None = None) -> PlaySync:
    return PlaySync(None, None, start_wall, speed, 0.0, drift, pf or Playfield(), np.inf, False)


def _pen_screen(log: HaimLog) -> tuple[np.ndarray, np.ndarray]:
    pen = pen_of(log)
    return pen.t, pen.screen


def _pen_osu(log: HaimLog, sync: PlaySync, song_ms: np.ndarray,
             track: tuple[np.ndarray, np.ndarray] | None = None) -> np.ndarray:
    """track: _pen_screen(log), when the caller samples the same log many times (an offset only shifts time)."""
    t, xy = track if track is not None else _pen_screen(log)
    p, ok = _sample(t, xy, sync.wall_of_song(song_ms))
    out = screen_to_osu(sync.pf, p)
    out[~ok] = np.nan
    return out


def _fit_objects(p: np.ndarray, targets: np.ndarray, srange) -> tuple[float, Playfield | None]:
    """(median miss in osu!px, playfield) with the playfield fitted to pen-at-hit-time vs circle centres; the
    circles the pen missed by most are left out of a second fit."""
    ok = np.all(np.isfinite(p), axis=1)
    if ok.sum() < 10:
        return np.inf, None
    p, targets = p[ok], targets[ok]
    pf = fit_similarity(p, targets, srange)
    d = np.linalg.norm(screen_to_osu(pf, p) - targets, axis=1)
    keep = d <= np.percentile(d, 75)
    if keep.sum() >= 10:
        pf = fit_similarity(p[keep], targets[keep], srange)
        d = np.linalg.norm(screen_to_osu(pf, p) - targets, axis=1)
    return float(np.median(d)), pf


def _coarse_search(miss_at: Callable[[float], float]) -> tuple[float, float, bool]:
    """(best offset, its miss, whether it is at the window's end) over ±SEARCH_S. A best at the end means the true
    offset may lie past it."""
    cands = np.arange(-SEARCH_S, SEARCH_S + 0.0025, 0.005)
    misses = [miss_at(o) for o in cands]
    i = int(np.argmin(misses))
    best_is_at_window_end = i in (0, len(cands) - 1)
    return float(cands[i]), misses[i], best_is_at_window_end


def _window_end_failure(rough: PlaySync, best: float, miss: float,
                        srange: tuple[float, float] | None) -> PlaySync:
    s = replace(rough, offset_s=best, residual_osupx=miss, ok=False)
    if np.isfinite(miss):
        s.reason = (f"tosu's start time for this play looks more than {SEARCH_S:g} s off, so the pen couldn't be "
                    "lined up with the circles")
    else:  # no pen at any offset: the likelier cause
        s.reason = mismatch_reason(miss, s.pf, srange)
    return s


def fine_sync_objects(log: HaimLog, bm: Beatmap, rough: PlaySync, song_range: tuple[float, float],
                      srange: tuple[float, float] | None = None) -> PlaySync:
    """Without a replay: find the time offset where the pen sits closest to the circles at their hit times.
    srange given: rough.pf is only a guess, so the playfield is fitted too, its scale kept within srange."""
    objs = [o for o in bm.objects if song_range[0] <= o.time_ms <= song_range[1]]
    if len(objs) < MIN_CIRCLES:
        return replace(rough, reason=f"this play has fewer than {MIN_CIRCLES} circles, too few to line the pen up with")
    times = np.array([o.time_ms for o in objs])
    targets = np.array([[o.x, o.y] for o in objs])
    track = _pen_screen(log)

    def med(off):
        s = replace(rough, offset_s=off)
        d = np.linalg.norm(_pen_osu(log, s, times, track) - targets, axis=1)
        d = d[np.isfinite(d)]
        return float(np.median(d)) if len(d) >= 10 else np.inf

    def screen_at(off):
        p, ok = _sample(*track, replace(rough, offset_s=off).wall_of_song(times))
        p[~ok] = np.nan
        return p

    if srange is None:
        best, miss, at_window_end = _coarse_search(med)
    else:
        best, miss, at_window_end = _coarse_search(lambda o: _fit_objects(screen_at(o), targets, srange)[0])
    if at_window_end:
        return _window_end_failure(rough, best, miss, srange)
    if srange is not None:
        _, pf = _fit_objects(screen_at(best), targets, srange)
        if abs(pf.scale / rough.pf.scale - 1.0) <= SNAP_SCALE:
            pf = replace(pf, scale=rough.pf.scale)
            p = screen_at(best)
            ok = np.all(np.isfinite(p), axis=1)
            d = p[ok] - targets[ok] * pf.scale
            pf = replace(pf, x0=float(np.median(d[:, 0])), y0=float(np.median(d[:, 1])))
        rough = replace(rough, pf=pf)
    cands = np.arange(best - 0.006, best + 0.006 + 0.00025, 0.0005)
    best = float(cands[int(np.argmin([med(o) for o in cands]))])
    s = replace(rough, offset_s=best)
    s.residual_osupx = med(best)
    s.ok = bool(s.residual_osupx <= OK_MEDIAN_RADII * bm.radius_osupx)
    if not s.ok:
        s.reason = mismatch_reason(s.residual_osupx, s.pf, srange)
    return s
