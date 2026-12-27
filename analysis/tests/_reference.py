"""Copies of the slow implementations before the speed-ups: the fast ones must give the same numbers."""
from dataclasses import replace

import numpy as np

from hoveraim.analyze import Play
from hoveraim.beatmap import Beatmap
from hoveraim.haimlog import HaimLog
from hoveraim.mapping import area_from_header, screen_to_osu, tablet_to_screen
from hoveraim.metrics import (HOLD_MIN_NEXT_MS, HOLD_WINDOW_MS, HOVER_BUCKET, OFFSETS_MS, UNKNOWN_HOVER, _smooth,
    WOBBLE_MIN_SAMPLES, WOBBLE_WINDOW_S, _residual, _valid, classify, motion_axis_normal, movements_from, still_mask)
from hoveraim.sync import (GAP_S, SNAP_SCALE, PlaySync, _fit_translation, _free_residual, _robust_playfield)
from hoveraim.tosu import OK_MEDIAN_RADII, SEARCH_S  # noqa: F401
from hoveraim.mapping import screen_to_osu as _s2o  # noqa: F401

STOP_WINDOW_MS = 80.0
STOP_SPEED_WINDOW_S = 0.020
RAW_VEL_WINDOW_S = 0.020
SLOW_BAND = (10.0, 60.0)
SLOW_MIN_RUN_S = 0.050
RISING_TOL_MM_S2 = 500.0
FAST_MIN_MM_S = 150.0
Metrics = dict[str, float]


def _sample(t: np.ndarray, xy: np.ndarray, q: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Linear interpolation; mask is False where the nearest report is more than GAP_S away."""
    x = np.interp(q, t, xy[:, 0])
    y = np.interp(q, t, xy[:, 1])
    i = np.clip(np.searchsorted(t, q), 1, len(t) - 1)
    near = np.minimum(np.abs(t[i] - q), np.abs(t[i - 1] - q))
    ok = (near <= GAP_S) & (q >= t[0]) & (q <= t[-1])
    return np.column_stack([x, y]), ok


def hover_at(log: HaimLog, wall_t: np.ndarray) -> np.ndarray:
    """Hover distance of the nearest raw report (within 20 ms); NaN if unknown or in a gap."""
    t = log.raw["t"].astype(float)
    hv = log.raw["hover"].astype(float)
    hv[log.raw["hover"] == UNKNOWN_HOVER] = np.nan
    q = np.asarray(wall_t, float)
    if len(t) == 0:
        return np.full(q.shape, np.nan)
    i = np.clip(np.searchsorted(t, q), 1, len(t) - 1)
    j = np.where(np.abs(t[i] - q) < np.abs(t[i - 1] - q), i, i - 1)
    out = hv[j]
    out[np.abs(t[j] - q) > 0.020] = np.nan
    return out


def hover_profile(log: HaimLog, sync: PlaySync, bm: Beatmap) -> dict[str, np.ndarray]:
    """Per movement kind: rows of hover distance from -150 to +150 ms around each note's hit time."""
    if not bm.objects or not (log.raw["hover"] != UNKNOWN_HOVER).any():
        return {}
    times = np.array([o.time_ms for o in bm.objects])
    targets = np.array([[o.x, o.y] for o in bm.objects])
    movs = movements_from(targets, times, targets.copy(), bm.radius_osupx, np.ones(2),
                          kinds=[o.kind for o in bm.objects])
    out: dict[str, list[np.ndarray]] = {}
    for m in movs:
        row = hover_at(log, sync.wall_of_song(times[m.i] + OFFSETS_MS))
        if np.isfinite(row).sum() >= len(row) // 2:
            out.setdefault(m.kind, []).append(row)
    return {k: np.vstack(v) for k, v in out.items()}


def hold_stream_masks(t: np.ndarray, sync: PlaySync, bm: Beatmap) -> tuple[np.ndarray, np.ndarray]:
    """Samples (by wall time t) inside hold windows (around isolated circles) and inside stream runs."""
    times = np.array([o.time_ms for o in bm.objects]) if bm.objects else np.zeros(0)
    hold = np.zeros(len(t), bool)
    stream = np.zeros(len(t), bool)
    diameter = 2 * bm.radius_osupx
    for i, o in enumerate(bm.objects):
        nxt = times[i + 1] - times[i] if i + 1 < len(times) else np.inf
        if nxt >= HOLD_MIN_NEXT_MS:
            w0, w1 = sync.wall_of_song([o.time_ms - HOLD_WINDOW_MS, o.time_ms + HOLD_WINDOW_MS])
            hold |= (t >= w0) & (t <= w1)
        if i + 1 < len(times):
            n = bm.objects[i + 1]
            if classify(nxt, float(np.hypot(n.x - o.x, n.y - o.y)), diameter) == "stream":
                w0, w1 = sync.wall_of_song([o.time_ms, n.time_ms])
                stream |= (t >= w0) & (t <= w1)
    return hold, stream


def shake(log: HaimLog, sync: PlaySync, bm: Beatmap) -> dict:
    am = area_from_header(log.header)
    raw = log.raw
    t = raw["t"].astype(float)
    mm = np.column_stack([raw["x"] / am.units_per_mm_x, raw["y"] / am.units_per_mm_y])
    hold, stream = hold_stream_masks(t, sync, bm)
    hold &= still_mask(t, mm)
    by_hover = {}
    known = raw["hover"] != 255
    for b in np.unique(raw["hover"][known] // HOVER_BUCKET):
        m = known & (raw["hover"] // HOVER_BUCKET == b) & (hold | stream)
        if m.sum() >= 20:
            by_hover[int(b) * HOVER_BUCKET] = jitter_rms(t, mm, m)
    return {"hold": jitter_rms(t, mm, hold), "stream": across_jitter_rms(t, mm, stream), "by_hover": by_hover}


def _pen_osu(log: HaimLog, sync: PlaySync, song_ms: np.ndarray) -> np.ndarray:
    am = area_from_header(log.header)
    t = log.raw["t"].astype(float)
    xy = tablet_to_screen(am, np.column_stack([log.raw["x"], log.raw["y"]]))
    p, ok = _sample(t, xy, sync.wall_of_song(song_ms))
    out = screen_to_osu(sync.pf, p)
    out[~ok] = np.nan
    return out


def fine_sync_objects(log: HaimLog, bm: Beatmap, rough: PlaySync, song_range: tuple[float, float]) -> PlaySync:
    """Without a replay: find the time offset where the pen sits closest to the circles at their hit times."""
    objs = [o for o in bm.objects if song_range[0] <= o.time_ms <= song_range[1]]
    if len(objs) < 20:
        return rough
    times = np.array([o.time_ms for o in objs])
    targets = np.array([[o.x, o.y] for o in objs])

    def med(off):
        s = replace(rough, offset_s=off)
        d = np.linalg.norm(_pen_osu(log, s, times) - targets, axis=1)
        d = d[np.isfinite(d)]
        return float(np.median(d)) if len(d) >= 10 else np.inf

    best = 0.0
    for half, step in ((SEARCH_S, 0.005), (0.006, 0.0005)):
        cands = np.arange(best - half, best + half + step / 2, step)
        best = float(cands[int(np.argmin([med(o) for o in cands]))])
    s = replace(rough, offset_s=best)
    s.residual_osupx = med(best)
    s.ok = bool(s.residual_osupx <= OK_MEDIAN_RADII * bm.radius_osupx)
    return s


def stop_errors(song_ms: np.ndarray, cursor_osu: np.ndarray, targets: np.ndarray, hit_ms: np.ndarray) -> np.ndarray:
    """For each target: distance from its centre where the cursor is slowest within ±80 ms of the hit time."""
    out = np.full(len(targets), np.nan)
    # 20 ms-smoothed speed: a few ms of standing still between tablet reports is not a stop
    v = np.linalg.norm(_smooth(np.asarray(song_ms, float) / 1000.0, cursor_osu, STOP_SPEED_WINDOW_S, deriv=1), axis=1)
    for i, (tg, h) in enumerate(zip(targets, hit_ms)):
        m = (song_ms >= h - STOP_WINDOW_MS) & (song_ms <= h + STOP_WINDOW_MS) & np.isfinite(v)
        if m.sum() < 3:
            continue
        idx = np.flatnonzero(m)
        j = idx[np.argmin(v[idx])]
        out[i] = float(np.linalg.norm(cursor_osu[j] - tg))
    return out


def score(sim_t: np.ndarray, sim_units: np.ndarray, play: Play) -> Metrics:
    log, sync, bm = play.log, play.sync, play.beatmap
    am = area_from_header(log.header)
    upmm = np.array([am.units_per_mm_x, am.units_per_mm_y])
    w0, w1 = sync.wall_of_song(list(play.song_range))
    m = (sim_t >= w0) & (sim_t <= w1)
    t, units = sim_t[m], sim_units[m]
    if len(t) < 100:
        return {}
    mm = units / upmm
    raw_t = log.raw["t"].astype(float)
    raw_mm = np.column_stack([log.raw["x"], log.raw["y"]]) / upmm
    in_play = (raw_t >= w0) & (raw_t <= w1)
    raw_speed = np.linalg.norm(_smooth(raw_t, raw_mm, RAW_VEL_WINDOW_S, deriv=1), axis=1)
    fast_cut = max(FAST_MIN_MM_S, float(np.percentile(raw_speed[in_play], 75)))
    hold, stream = hold_stream_masks(t, sync, bm)
    raw_still = still_mask(raw_t, raw_mm)
    hold &= np.interp(t, raw_t, raw_still.astype(float)) > 0.5

    song_ms = (t - sync.start_wall - sync.offset_s) / (1 + sync.drift) * sync.speed * 1000.0
    cursor = screen_to_osu(sync.pf, tablet_to_screen(am, units))
    objs = bm.objects
    jumps = [o for p, o in zip(objs, objs[1:])
             if p.kind != "slider" and np.hypot(o.x - p.x, o.y - p.y) > 4 * bm.radius_osupx and o.time_ms - p.time_ms > 120]
    errs = stop_errors(song_ms, cursor, np.array([[o.x, o.y] for o in jumps]).reshape(-1, 2),
                       np.array([o.time_ms for o in jumps]))
    return {
        "jitter_hold_mm": jitter_rms(t, mm, hold),
        "jitter_stream_mm": across_jitter_rms(t, mm, stream),
        "stream_wobble_mm": stream_wobble_rms(t, mm, stream),
        "stream_shape_mm": _stream_shape(t, mm, raw_t, raw_mm, sync, bm),
        "lag_fast_ms": lag_fast_ms(t, mm, raw_t, raw_mm, fast_cut),
        "lag_slow_ms": lag_slow_ms(t, mm, raw_t, raw_mm),
        "stop_error_osupx": float(np.nanmedian(errs)) if np.isfinite(errs).any() else float("nan"),
    }


def _raw_motion(t, raw_t, raw_mm):
    """Raw pen position, smoothed velocity, speed and d(speed)/dt, at times t."""
    v = _smooth(raw_t, raw_mm, RAW_VEL_WINDOW_S, deriv=1)
    pos = np.column_stack([np.interp(t, raw_t, raw_mm[:, j]) for j in range(2)])
    vel = np.column_stack([np.interp(t, raw_t, v[:, j]) for j in range(2)])
    sp = np.linalg.norm(vel, axis=1)
    acc = np.gradient(sp, t)
    return pos, vel, sp, acc


def _lag(pos, vel, sp, sim_mm, m) -> float:
    if m.sum() < 20:
        return float("nan")
    u = vel[m] / sp[m, None]
    return float(np.median(np.sum((pos[m] - sim_mm[m]) * u, axis=1) / sp[m]) * 1000.0)


def lag_fast_ms(t, sim_mm, raw_t, raw_mm, min_speed: float) -> float:
    """Added lag at jump speeds while speeding up or steady (braking adds weight on purpose, so it is left out)."""
    pos, vel, sp, acc = _raw_motion(t, raw_t, raw_mm)
    return _lag(pos, vel, sp, sim_mm, (sp > min_speed) & (acc >= -RISING_TOL_MM_S2))


def lag_slow_ms(t, sim_mm, raw_t, raw_mm) -> float:
    """Added lag during real slow motion: smoothed speed in 10-60 mm/s for at least 50 ms in a row."""
    pos, vel, sp, _ = _raw_motion(t, raw_t, raw_mm)
    band = (sp > SLOW_BAND[0]) & (sp <= SLOW_BAND[1])
    keep = np.zeros(len(t), bool)
    i = 0
    while i < len(t):
        if band[i]:
            j = i
            while j < len(t) and band[j]:
                j += 1
            if t[j - 1] - t[i] >= SLOW_MIN_RUN_S:
                keep[i:j] = True
            i = j
        else:
            i += 1
    return _lag(pos, vel, sp, sim_mm, keep)


def _stream_shape(t, sim_mm, raw_t, raw_mm, sync, bm) -> float:
    """Median along-path distance (mm) between filter output and the hand at stream note times: rounding-off."""
    objs = bm.objects
    hits = [o.time_ms for p, o in zip(objs, objs[1:])
            if p.kind != "slider" and o.time_ms - p.time_ms <= 120]
    if not hits:
        return float("nan")
    wt = sync.wall_of_song(hits)
    ok = (wt >= t[0]) & (wt <= t[-1])
    if not ok.any():
        return float("nan")
    wt = wt[ok]
    pos, vel, sp, _ = _raw_motion(wt, raw_t, raw_mm)
    sim = np.column_stack([np.interp(wt, t, sim_mm[:, j]) for j in range(2)])
    moving = sp > 1.0
    if not moving.any():
        return float("nan")
    u = vel[moving] / sp[moving, None]
    return float(np.median(np.abs(np.sum((pos[moving] - sim[moving]) * u, axis=1))))


def jitter_rms(t: np.ndarray, xy_mm: np.ndarray, mask: np.ndarray) -> float:
    """RMS of the residual from a local quadratic fit, over masked samples (both axes)."""
    if len(t) < 7 or mask.sum() == 0:
        return float("nan")
    r = _residual(t, xy_mm)
    v = _valid(mask, t)
    if v.sum() == 0:
        return float("nan")
    return float(np.sqrt(np.mean(np.sum(r[v] ** 2, axis=1))))


def across_jitter_rms(t: np.ndarray, xy_mm: np.ndarray, mask: np.ndarray) -> float:
    """Sideways shake only (the direction stream steadiness works on); ignores turns along the path."""
    if len(t) < 7 or mask.sum() == 0:
        return float("nan")
    r = np.sum(_residual(t, xy_mm) * motion_axis_normal(t, xy_mm), axis=1)
    v = _valid(mask, t)
    if v.sum() == 0:
        return float("nan")
    return float(np.sqrt(np.mean(r[v] ** 2)))


def stream_wobble_rms(t: np.ndarray, xy_mm: np.ndarray, mask: np.ndarray, window_s: float = WOBBLE_WINDOW_S) -> float:
    """Fast sideways wobble: RMS of the sideways residual from a `window_s` smooth, on a 1 kHz grid.

    The 60 ms window keeps what changes faster than ~16 Hz: shake the eye sees in streams, not the path's turns.
    Resampling first lets raw 133 Hz reports and 1 kHz filter output be compared fairly.
    """
    t = np.asarray(t, float)
    if len(t) < 7 or not np.any(mask):
        return float("nan")
    g = np.arange(t[0], t[-1], 0.001)
    xy = np.column_stack([np.interp(g, t, np.asarray(xy_mm, float)[:, j]) for j in range(2)])
    m = np.interp(g, t, np.asarray(mask, float)) > 0.5
    pad = int(round(window_s * 1000))
    m[:pad] = False
    m[len(m) - pad:] = False
    if m.sum() < WOBBLE_MIN_SAMPLES:
        return float("nan")
    r = np.sum((xy - _smooth(g, xy, window_s)) * motion_axis_normal(g, xy), axis=1)
    return float(np.sqrt(np.mean(r[m] ** 2)))


def find_playfield(t, xy, base_q, target, guess, srange):
    """sync.find_playfield before the coarse-to-fine scan: all 801 offsets from -2 to +2 s, every frame."""
    from hoveraim.sync import SEARCH_S as SYNC_SEARCH_S
    cands = np.arange(-SYNC_SEARCH_S, SYNC_SEARCH_S + 0.0025, 0.005)
    res = [_free_residual(t, xy, base_q + o, target, srange)[0] for o in cands]
    off = float(cands[int(np.argmin(res))])
    pf = _robust_playfield(t, xy, base_q + off, target, srange)
    if abs(pf.scale / guess.scale - 1.0) <= SNAP_SCALE:
        pf = _fit_translation(t, xy, base_q + off, target, replace(pf, scale=guess.scale))
    return off, pf


def movements_from_rows(targets, times, cursor, radius, mm_per_osupx, kinds=None):
    """movements_from before MovementTable: one Movement object per row."""
    from hoveraim.metrics import Movement
    out = []
    for i in range(1, len(targets)):
        if not np.all(np.isfinite(cursor[i])):
            continue
        d = targets[i] - targets[i - 1]
        dist = float(np.linalg.norm(d))
        if dist < 1e-6:
            continue
        u = d / dist
        e = cursor[i] - targets[i]
        along = float(e @ u)
        across = float(e[0] * -u[1] + e[1] * u[0])
        sx = np.sign(d[0]) if abs(d[0]) > 1e-9 else 0.0
        sy = np.sign(d[1]) if abs(d[1]) > 1e-9 else 0.0
        kind = "slider" if kinds is not None and kinds[i - 1] == "slider" else \
            classify(float(times[i] - times[i - 1]), dist, 2 * radius)
        d_mm, e_mm = d * mm_per_osupx, e * mm_per_osupx
        n_mm = float(np.linalg.norm(d_mm))
        along_mm = float(e_mm @ d_mm / n_mm) if n_mm > 0 else float("nan")
        out.append(Movement(
            i, kind, dist,
            abs(d[0]) * mm_per_osupx[0], abs(d[1]) * mm_per_osupx[1], float(times[i] - times[i - 1]),
            along, across,
            e[0] * sx * mm_per_osupx[0], e[1] * sy * mm_per_osupx[1],
            err_osu_x=float(e[0]), err_osu_y=float(e[1]), radius_osupx=float(radius),
            target_x=float(targets[i][0]), target_y=float(targets[i][1]), along_mm=along_mm))
    return out
