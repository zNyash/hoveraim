"""Scoring a simulated play: how much lag the filter added and how steady it left the cursor."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .analyze import Play
from .haimlog import HaimLog
from .mapping import area_from_header, screen_to_osu, tablet_to_screen
from .metrics import (SMOOTH_WINDOW_S, STILL_MAX_MM_S, _across_of, _jitter_of, _residual, _smooth,
                      hold_stream_masks, wobble_grid, wobble_on)

STOP_WINDOW_MS = 80.0
STOP_SPEED_WINDOW_S = 0.020
OFF_PREFIX = "off_"  # metrics[OFF_PREFIX + k]: the same measure with smoothing off (PASSTHROUGH)
FAST_MIN_MM_S = 150.0  # "jump speeds": never call slower movement fast, even if it is the top quartile

Metrics = dict[str, float]


# ---------- scoring ----------

def _is_sorted(a: np.ndarray) -> bool:
    return bool(np.all(a[1:] >= a[:-1]))


def _stop_windows(song_ms: np.ndarray, hit_ms: np.ndarray) -> tuple[np.ndarray, np.ndarray] | None:
    """Index ranges of the ±80 ms windows around each hit (None if song_ms is not sorted)."""
    song_ms = np.asarray(song_ms, float)
    if not _is_sorted(song_ms):
        return None
    hit_ms = np.asarray(hit_ms, float)
    return (np.searchsorted(song_ms, hit_ms - STOP_WINDOW_MS, "left"),
            np.searchsorted(song_ms, hit_ms + STOP_WINDOW_MS, "right"))


def _rest_points(song_ms: np.ndarray, cursor_osu: np.ndarray, hit_ms: np.ndarray,
                 windows: tuple[np.ndarray, np.ndarray] | None = None) -> np.ndarray:
    """For each hit: index where the cursor is slowest within ±80 ms of it (-1 if too few samples)."""
    out = np.full(len(hit_ms), -1, int)
    song_ms = np.asarray(song_ms, float)
    # 20 ms-smoothed speed: a few ms of standing still between tablet reports is not a stop
    v = np.linalg.norm(_smooth(song_ms / 1000.0, cursor_osu, STOP_SPEED_WINDOW_S, deriv=1), axis=1)
    if windows is None:
        windows = _stop_windows(song_ms, hit_ms)
    for i, h in enumerate(hit_ms):
        if windows is not None:
            lo = int(windows[0][i])
            idx = lo + np.flatnonzero(np.isfinite(v[lo:int(windows[1][i])]))
        else:
            idx = np.flatnonzero((song_ms >= h - STOP_WINDOW_MS) & (song_ms <= h + STOP_WINDOW_MS) & np.isfinite(v))
        if len(idx) < 3:
            continue
        out[i] = idx[np.argmin(v[idx])]
    return out


def stop_errors(song_ms: np.ndarray, cursor_osu: np.ndarray, targets: np.ndarray, hit_ms: np.ndarray,
                windows: tuple[np.ndarray, np.ndarray] | None = None, rest: np.ndarray | None = None) -> np.ndarray:
    """For each target: distance from its centre where the cursor is slowest within ±80 ms of the hit time.
    windows: _stop_windows(song_ms, hit_ms), when the same times are scored many times. rest: _rest_points(...)."""
    if rest is None:
        rest = _rest_points(song_ms, cursor_osu, hit_ms, windows)
    out = np.full(len(targets), np.nan)
    for i, (tg, j) in enumerate(zip(targets, rest)):
        if j >= 0:
            out[i] = float(np.linalg.norm(cursor_osu[j] - tg))
    return out


OVERSHOOT_MIN_MM = 1.0  # a "jump" whose output moved less than this before resting has no direction to overshoot in


def overshoots_mm(sim_mm: np.ndarray, rest: np.ndarray, spans: np.ndarray) -> np.ndarray:
    """Per jump: how far (mm) the output went past the point where it came to rest, along the jump.
    rest: index of the rest point (_rest_points, -1 if none); spans: (start, end) index ranges, from halfway
    through the jump to its settle end. NaN where there is no rest point or the output barely moved."""
    out = np.full(len(rest), np.nan)
    for i, (j, (i0, i1)) in enumerate(zip(rest, spans)):
        if j < 0 or not (i0 <= j < i1):
            continue
        d = sim_mm[j] - sim_mm[i0]
        n = float(np.hypot(*d))
        if n < OVERSHOOT_MIN_MM:
            continue
        out[i] = max(0.0, float(np.max((sim_mm[i0:i1] - sim_mm[j]) @ (d / n))))
    return out


RAW_VEL_WINDOW_S = 0.020
SLOW_BAND = (10.0, 60.0)
SLOW_MIN_RUN_S = 0.050
RISING_TOL_MM_S2 = 500.0
JUMP_END_MIN_MM_S = 20.0  # under this the pen is all but stopped: along-path lag is mostly noise
JUMP_END_AFTER_S = 0.050  # the final approach can run past the hit time


def _raw_motion(t, raw_t, raw_mm, raw_v=None):
    """Raw pen position, smoothed velocity, speed and d(speed)/dt, at times t.
    raw_v: the smoothed velocity at raw_t, if already computed."""
    v = _smooth(raw_t, raw_mm, RAW_VEL_WINDOW_S, deriv=1) if raw_v is None else raw_v
    pos = np.column_stack([np.interp(t, raw_t, raw_mm[:, j]) for j in range(2)])
    vel = np.column_stack([np.interp(t, raw_t, v[:, j]) for j in range(2)])
    sp = np.linalg.norm(vel, axis=1)
    acc = np.gradient(sp, t)
    return pos, vel, sp, acc


def _lag(pos, vel, sp, sim_mm, m) -> float:
    return _lag_on(_lag_prep(pos, vel, sp, m), sim_mm)


def _lag_prep(pos, vel, sp, m):
    """The raw-pen side of _lag for one mask (None if too few samples)."""
    if m.sum() < 20:
        return None
    return m, pos[m], vel[m] / sp[m, None], sp[m]


def _lag_on(prep, sim_mm) -> float:
    if prep is None:
        return float("nan")
    m, pos, u, sp = prep
    return float(np.median(np.sum((pos - sim_mm[m]) * u, axis=1) / sp) * 1000.0)


def _fast_mask(sp, acc, min_speed):
    return (sp > min_speed) & (acc >= -RISING_TOL_MM_S2)


def _decel_mask(sp, acc, min_speed):
    """Jump speeds while slowing down: the part of a jump _fast_mask leaves out."""
    return (sp > min_speed) & ~(acc >= -RISING_TOL_MM_S2)


def _jump_end_mask(t, sp, acc, starts, hits, max_speed):
    """The final approach of each jump: from its speed peak to JUMP_END_AFTER_S after its hit time, while the pen
    slows down from max_speed (the fast cut) to JUMP_END_MIN_MM_S. Braking acts here: the filter's own estimate of
    slowing down peaks about 30 ms after the pen's, when the pen is already down to ~40 mm/s. Faster samples are
    left out on purpose: they are most of a jump's slowing-down time, braking barely touches them, and with them
    in the median hid what braking costs (lag_fast_ms already limits smoothing at those speeds).
    starts, hits: wall times of each jump's previous object and of its target (t sorted)."""
    keep = np.zeros(len(t), bool)
    slowing = (sp > JUMP_END_MIN_MM_S) & (sp <= max_speed) & ~(acc >= -RISING_TOL_MM_S2)
    starts, hits = np.asarray(starts, float), np.asarray(hits, float)
    i0s = np.searchsorted(t, starts, "left")
    i1s = np.searchsorted(t, hits, "right")
    i2s = np.searchsorted(t, hits + JUMP_END_AFTER_S, "right")
    for i0, i1, i2 in zip(i0s, i1s, i2s):
        if i1 - i0 < 2:
            continue
        peak = i0 + int(np.argmax(sp[i0:i1]))
        keep[peak:i2] |= slowing[peak:i2]
    return keep


def _slow_mask(t, sp):
    band = (sp > SLOW_BAND[0]) & (sp <= SLOW_BAND[1])
    edges = np.diff(np.concatenate([[0], band.astype(np.int8), [0]]))
    first, end = np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)  # each run of band: [first, end)
    long_enough = t[end - 1] - t[first] >= SLOW_MIN_RUN_S if len(first) else np.zeros(0, bool)
    mark = np.zeros(len(t) + 1, np.int64)
    mark[first[long_enough]] += 1
    mark[end[long_enough]] -= 1
    return np.cumsum(mark[:-1]) > 0


def lag_fast_ms(t, sim_mm, raw_t, raw_mm, min_speed: float) -> float:
    """Added lag at jump speeds while speeding up or steady (braking adds weight on purpose, so it is left out)."""
    pos, vel, sp, acc = _raw_motion(t, raw_t, raw_mm)
    return _lag(pos, vel, sp, sim_mm, _fast_mask(sp, acc, min_speed))


def lag_decel_ms(t, sim_mm, raw_t, raw_mm, starts, hits, max_speed: float) -> float:
    """Added lag on the final approach of jumps (see _jump_end_mask): how far behind the cursor is as a jump ends."""
    pos, vel, sp, acc = _raw_motion(t, raw_t, raw_mm)
    return _lag(pos, vel, sp, sim_mm, _jump_end_mask(t, sp, acc, starts, hits, max_speed))


def lag_slow_ms(t, sim_mm, raw_t, raw_mm) -> float:
    """Added lag during real slow motion: smoothed speed in 10-60 mm/s for at least 50 ms in a row."""
    pos, vel, sp, _ = _raw_motion(t, raw_t, raw_mm)
    return _lag(pos, vel, sp, sim_mm, _slow_mask(t, sp))


class _LogPre:
    """Whole-log raw pen measures (smoothing over the whole log, as score() always did)."""

    def __init__(self, log: HaimLog):
        am = area_from_header(log.header)
        self.upmm = np.array([am.units_per_mm_x, am.units_per_mm_y])
        self.t = log.raw["t"].astype(float)
        self.mm = np.column_stack([log.raw["x"], log.raw["y"]]) / self.upmm
        self.v = _smooth(self.t, self.mm, RAW_VEL_WINDOW_S, deriv=1)
        self.speed = np.linalg.norm(self.v, axis=1)
        # still_mask(raw_t, raw_mm), kept as float for interpolation
        if len(self.t) < 7:
            self.still = np.zeros(len(self.t))
        else:
            sp = np.linalg.norm(_smooth(self.t, self.mm, SMOOTH_WINDOW_S, deriv=1), axis=1)
            self.still = (sp < STILL_MAX_MM_S).astype(float)


@dataclass
class _Grid:
    """What score() needs on one simulator time grid (the same for every parameter set)."""
    t: np.ndarray
    hold: np.ndarray
    stream: np.ndarray
    song_ms: np.ndarray
    wobble: object
    lag_fast: object
    lag_slow: object
    lag_decel: object
    shape: object
    stop_windows: object
    landing: np.ndarray
    starts: object = None  # _starts_prep: jump starts from the raw pen


class PlayPre:
    """Everything score() needs for one play that does not depend on the filter: from the raw pen, the map
    and the sync. Built once per play; the parts that depend on the simulator's time grid are built on the
    first score and kept."""

    def __init__(self, play: Play, log_pre: _LogPre | None = None):
        self.play = play
        log, sync, bm = play.log, play.sync, play.beatmap
        lp = log_pre or _LogPre(log)
        self.am = area_from_header(log.header)
        self.upmm = lp.upmm
        self.w0, self.w1 = sync.wall_of_song(list(play.song_range))
        in_play = (lp.t >= self.w0) & (lp.t <= self.w1)
        self.fast_cut = max(FAST_MIN_MM_S, float(np.percentile(lp.speed[in_play], 75)))
        # only the play's stretch of the raw pen, plus a little: interpolation inside it gives the same values
        lo = max(int(np.searchsorted(lp.t, self.w0, "left")) - 2, 0)
        hi = min(int(np.searchsorted(lp.t, self.w1, "right")) + 2, len(lp.t))
        self.raw_t, self.raw_mm, self.raw_v = lp.t[lo:hi].copy(), lp.mm[lo:hi].copy(), lp.v[lo:hi].copy()
        self.raw_still = lp.still[lo:hi].copy()
        objs = bm.objects
        jumps = [o for p, o in zip(objs, objs[1:])
                 if p.kind != "slider" and np.hypot(o.x - p.x, o.y - p.y) > 4 * bm.radius_osupx and o.time_ms - p.time_ms > 120]
        self.jump_targets = np.array([[o.x, o.y] for o in jumps]).reshape(-1, 2)
        self.jump_ms = np.array([o.time_ms for o in jumps])
        prev = {id(o): p for p, o in zip(objs, objs[1:])}
        jump_from_ms = np.array([prev[id(o)].time_ms for o in jumps])
        nxt = {id(p): o for p, o in zip(objs, objs[1:])}
        # landing span (overshoot): halfway through the jump to 80 ms after the hit, or 20 ms before the next note
        self.landing_ms = np.array([[(prev[id(o)].time_ms + o.time_ms) / 2,
                                     min(o.time_ms + STOP_WINDOW_MS, nxt[id(o)].time_ms - 20.0) if id(o) in nxt
                                     else o.time_ms + STOP_WINDOW_MS] for o in jumps]).reshape(-1, 2)
        self.jump_from_wall = sync.wall_of_song(jump_from_ms) if len(jumps) else np.zeros(0)
        self.jump_wall = sync.wall_of_song(self.jump_ms) if len(jumps) else np.zeros(0)
        self.jump_in_play = (self.jump_wall >= self.w0) & (self.jump_wall <= self.w1)
        hits = [o.time_ms for p, o in zip(objs, objs[1:]) if p.kind != "slider" and o.time_ms - p.time_ms <= 120]
        self.hit_wall = sync.wall_of_song(hits) if hits else None
        self._grids: list[_Grid] = []

    def grid(self, t: np.ndarray) -> _Grid:
        for g in self._grids:
            if len(g.t) == len(t) and np.array_equal(g.t, t):
                return g
        g = self._make_grid(t)
        self._grids = (self._grids + [g])[-2:]
        return g

    def _make_grid(self, t: np.ndarray) -> _Grid:
        sync, bm = self.play.sync, self.play.beatmap
        hold, stream = hold_stream_masks(t, sync, bm)
        hold &= np.interp(t, self.raw_t, self.raw_still) > 0.5
        song_ms = (t - sync.start_wall - sync.offset_s) / (1 + sync.drift) * sync.speed * 1000.0
        pos, vel, sp, acc = _raw_motion(t, self.raw_t, self.raw_mm, self.raw_v)
        return _Grid(t.copy(), hold, stream, song_ms, wobble_grid(t, stream),
                     _lag_prep(pos, vel, sp, _fast_mask(sp, acc, self.fast_cut)),
                     _lag_prep(pos, vel, sp, _slow_mask(t, sp)),
                     _lag_prep(pos, vel, sp, _jump_end_mask(t, sp, acc, self.jump_from_wall, self.jump_wall,
                                                          self.fast_cut)),
                     self._shape_prep(t), _stop_windows(song_ms, self.jump_ms),
                     np.searchsorted(song_ms, self.landing_ms, "left").reshape(-1, 2),
                     _starts_prep(self.raw_t, self.raw_mm, t[0], t[-1]))

    def _shape_prep(self, t):
        if self.hit_wall is None:
            return None
        wt = self.hit_wall
        ok = (wt >= t[0]) & (wt <= t[-1])
        if not ok.any():
            return None
        wt = wt[ok]
        pos = np.column_stack([np.interp(wt, self.raw_t, self.raw_mm[:, j]) for j in range(2)])
        vel = np.column_stack([np.interp(wt, self.raw_t, self.raw_v[:, j]) for j in range(2)])
        sp = np.linalg.norm(vel, axis=1)
        moving = sp > 1.0
        if not moving.any():
            return None
        return wt[moving], pos[moving], vel[moving] / sp[moving, None]


def score(sim_t: np.ndarray, sim_units: np.ndarray, play: Play, pre: PlayPre | None = None) -> Metrics:
    """What one play measures with the filter output (sim_t, sim_units). pre: PlayPre(play), kept between calls."""
    pre = pre if pre is not None else PlayPre(play)
    m = (sim_t >= pre.w0) & (sim_t <= pre.w1)
    t, units = sim_t[m], sim_units[m]
    if len(t) < 100:
        return {}
    g = pre.grid(t)
    mm = units / pre.upmm
    r = _residual(t, mm)
    cursor = screen_to_osu(play.sync.pf, tablet_to_screen(pre.am, units))
    rest = _rest_points(g.song_ms, cursor, pre.jump_ms, g.stop_windows)
    errs = stop_errors(g.song_ms, cursor, pre.jump_targets, pre.jump_ms, rest=rest)
    over = overshoots_mm(mm, rest, g.landing)
    return {
        "jitter_hold_mm": _jitter_of(r, t, g.hold),
        "jitter_stream_mm": _across_of(r, t, mm, g.stream),
        "stream_wobble_mm": wobble_on(g.wobble, t, mm),
        "stream_shape_mm": _shape_on(g.shape, t, mm),
        "lag_fast_ms": _lag_on(g.lag_fast, mm),
        "lag_slow_ms": _lag_on(g.lag_slow, mm),
        "lag_decel_ms": _lag_on(g.lag_decel, mm),
        "lag_start_ms": _start_lag(g.starts, t, mm),
        "stop_error_osupx": float(np.nanmedian(errs)) if np.isfinite(errs).any() else float("nan"),
        "jump_overshoot_mm": float(np.nanmean(over)) if np.isfinite(over).any() else float("nan"),
    }


START_REST_S, START_REST_MM, START_AWAY_S, START_AWAY_MM, START_AT_MM = 0.060, 0.3, 0.120, 6.0, 0.5
START_LOOK_S, START_SKIP_S = 0.200, 0.150


def _starts_prep(raw_t, raw_mm, t0, t1):
    """Movements leaving rest (jump starts), for _start_lag. A start is raw sample i with every raw position in
    the 60 ms before it within 0.3 mm of it, and the position 120 ms later more than 6 mm away, inside t0..t1;
    the search skips 150 ms after one. Per start: raw times from i over 200 ms, unit direction u, and the raw
    seconds until the pen is 0.5 mm along u. Window lengths come from the raw sample spacing. None: no start."""
    n = len(raw_t)
    if n < 3:
        return None
    dt = float(np.median(np.diff(raw_t)))
    if not dt > 0:
        return None
    w_rest = max(int(round(START_REST_S / dt)), 2)
    w_away = int(round(START_AWAY_S / dt))
    w_end = int(round(START_LOOK_S / dt))
    if n < w_rest + 1 + w_end:
        return None
    win = np.lib.stride_tricks.sliding_window_view(raw_mm, (w_rest + 1, 2))[:, 0]   # rows: i-w_rest .. i
    span = np.max(np.linalg.norm(win - win[:, -1:], axis=2), axis=1)
    idx = np.arange(w_rest, n)
    ok = span < START_REST_MM
    far = np.zeros(len(idx), bool)
    lim = idx + w_end < n
    far[lim] = np.linalg.norm(raw_mm[idx[lim] + w_away] - raw_mm[idx[lim]], axis=1) > START_AWAY_MM
    cand = idx[ok & far & (raw_t[np.minimum(idx + w_end, n - 1)] <= t1) & (raw_t[idx] >= t0)]
    out, last_t = [], -np.inf
    for i in cand:
        if raw_t[i] - last_t < START_SKIP_S:
            continue
        u = raw_mm[i + w_away] - raw_mm[i]
        u = u / np.linalg.norm(u)
        rp = (raw_mm[i:i + w_end] - raw_mm[i]) @ u
        k = int(np.argmax(rp >= START_AT_MM))
        if rp[k] < START_AT_MM:
            continue
        out.append((raw_t[i:i + w_end].copy(), u, float(raw_t[i + k] - raw_t[i])))
        last_t = raw_t[i]
    return out or None


def _start_lag(prep, t, sim_mm) -> float:
    """Median over jump starts of (cursor reaches 0.5 mm) - (pen reaches 0.5 mm), in ms, each counted from its
    own position at the start, along the start's direction; the cursor is read at the raw sample times. NaN
    with no start, or none the cursor follows 0.5 mm within 200 ms."""
    if not prep:
        return float("nan")
    d = []
    for ts, u, raw_k in prep:
        c = np.column_stack([np.interp(ts, t, sim_mm[:, j]) for j in range(2)])
        cp = (c - c[0]) @ u
        k = int(np.argmax(cp >= START_AT_MM))
        if cp[k] >= START_AT_MM:
            d.append((ts[k] - ts[0] - raw_k) * 1000.0)
    return float(np.median(d)) if d else float("nan")


def _shape_on(prep, t, sim_mm) -> float:
    """Median along-path distance (mm) between filter output and the hand at stream note times: rounding-off."""
    if prep is None:
        return float("nan")
    wt, pos, u = prep
    sim = np.column_stack([np.interp(wt, t, sim_mm[:, j]) for j in range(2)])
    return float(np.median(np.abs(np.sum((pos - sim) * u, axis=1))))


def _mean_metrics(ms: list[Metrics]) -> Metrics:
    keys = {k for m in ms for k in m}
    out = {}
    for k in keys:
        v = [m[k] for m in ms if k in m and np.isfinite(m[k])]
        out[k] = float(np.mean(v)) if v else float("nan")
    return out
