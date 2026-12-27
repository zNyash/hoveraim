"""Aim measurements: over/underaim per movement, shake, and the informational ideal area."""
from __future__ import annotations

from dataclasses import dataclass, fields, replace

import numpy as np
from scipy.ndimage import uniform_filter1d
from scipy.signal import savgol_filter

from .beatmap import Beatmap
from .haimlog import HaimLog
from .mapping import area_from_header
from .pen import pen_of
from .sync import PlaySync

STREAM_GAP_MS = 120.0
HOLD_WINDOW_MS = 60.0
HOLD_MIN_NEXT_MS = 250.0
HOVER_BUCKET = 2
UNKNOWN_HOVER = 255
OFFSETS_MS = np.arange(-150, 151, 10)
SMOOTH_WINDOW_S = 0.035   # local quadratic fit window for shake
AXIS_WINDOW_S = 0.10      # motion-axis averaging window
STILL_MAX_MM_S = 15.0


@dataclass
class Movement:
    i: int
    kind: str               # stream | spaced_stream | jump | other
    distance_osupx: float
    distance_mm_x: float    # |dx| in tablet mm
    distance_mm_y: float
    gap_ms: float
    along: float            # osu!px, + = overaim
    across: float           # osu!px, perpendicular
    err_x_mm: float         # error on the screen x axis in tablet mm, + = overaim in the movement's x direction
    err_y_mm: float
    hover: float = float("nan")  # pen hover distance at the hit time (NaN if the tablet doesn't report it)
    area_w_mm: float = float("nan")  # tablet area the play was played on (NaN = unknown)
    area_h_mm: float = float("nan")
    err_osu_x: float = float("nan")  # cursor minus target in osu!px on the screen axes (NaN in old caches)
    err_osu_y: float = float("nan")
    radius_osupx: float = float("nan")  # the map's circle radius
    target_x: float = float("nan")  # where the circle was, osu!px on the playfield
    target_y: float = float("nan")
    along_mm: float = float("nan")  # reach error in tablet mm along the jump, + = overaim, - = stopped short
    play: int = -1  # index into AnalysisResult.good_plays (-1 = unknown)

    @property
    def landing_osupx(self) -> float:
        return float(np.hypot(self.along, self.across))


_COLUMN_NAMES = tuple(f.name for f in fields(Movement))
_INT_COLUMNS = ("i", "play")


@dataclass
class MovementTable:
    """Movements as columns: one numpy array per Movement field, same names. A play has hundreds of movements and a
    history hundreds of thousands: as rows they are slow to build and to load from the analysis cache."""
    i: np.ndarray
    kind: np.ndarray
    distance_osupx: np.ndarray
    distance_mm_x: np.ndarray
    distance_mm_y: np.ndarray
    gap_ms: np.ndarray
    along: np.ndarray
    across: np.ndarray
    err_x_mm: np.ndarray
    err_y_mm: np.ndarray
    hover: np.ndarray
    area_w_mm: np.ndarray
    area_h_mm: np.ndarray
    err_osu_x: np.ndarray
    err_osu_y: np.ndarray
    radius_osupx: np.ndarray
    target_x: np.ndarray
    target_y: np.ndarray
    along_mm: np.ndarray
    play: np.ndarray

    @classmethod
    def from_columns(cls, cols: dict) -> "MovementTable":
        out = {}
        for name in _COLUMN_NAMES:
            v = cols[name]
            if name == "kind":
                out[name] = np.array(list(v), dtype=str) if len(v) else np.zeros(0, dtype="<U1")
            else:
                out[name] = np.array(v, dtype=np.int64 if name in _INT_COLUMNS else np.float64)
        return cls(**out)

    @classmethod
    def from_rows(cls, rows) -> "MovementTable":
        rows = list(rows)
        return cls.from_columns({n: [getattr(r, n) for r in rows] for n in _COLUMN_NAMES})

    @classmethod
    def empty(cls) -> "MovementTable":
        return cls.from_columns({n: [] for n in _COLUMN_NAMES})

    @classmethod
    def concat(cls, tables) -> "MovementTable":
        tables = list(tables)
        if not tables:
            return cls.empty()
        return cls(**{n: np.concatenate([getattr(t, n) for t in tables]) for n in _COLUMN_NAMES})

    def __getstate__(self) -> dict:
        # Pickled small (this is what the analysis cache holds): a column with one value in it (the circle radius,
        # the area, the play) is kept as that value, the kinds as codes, the counters in the smallest int that fits.
        n = len(self)
        state: dict = {"n": n}
        for name in _COLUMN_NAMES:
            col = getattr(self, name)
            if name == "kind":
                names, codes = np.unique(col, return_inverse=True)
                state[name] = ("kind", names, codes.astype(np.uint8))
            elif n and np.array_equal(col, np.full_like(col, col[0]), equal_nan=col.dtype.kind == "f"):
                state[name] = ("same", col[:1].copy())
            elif col.dtype == np.int64 and n and -(2**31) <= col.min() and col.max() < 2**31:
                state[name] = ("int32", col.astype(np.int32))
            else:
                state[name] = ("array", col)
        return state

    def __setstate__(self, state: dict) -> None:
        n = state["n"]
        for name in _COLUMN_NAMES:
            how, *data = state[name]
            if how == "kind":
                col = data[0][data[1]] if n else np.zeros(0, dtype="<U1")
            elif how == "same":
                col = np.repeat(data[0], n)
            elif how == "int32":
                col = data[0].astype(np.int64)
            else:
                col = data[0]
            setattr(self, name, col)

    def __len__(self) -> int:
        return len(self.i)

    def _row(self, k: int) -> Movement:
        return Movement(**{n: getattr(self, n)[k].item() for n in _COLUMN_NAMES})

    def __iter__(self):
        cols = [getattr(self, n).tolist() for n in _COLUMN_NAMES]
        for vals in zip(*cols):
            yield Movement(*vals)

    def __getitem__(self, key):
        if isinstance(key, (int, np.integer)):
            return self._row(int(key))
        return MovementTable(**{n: getattr(self, n)[key] for n in _COLUMN_NAMES})

    def of_kind(self, *kinds: str) -> "MovementTable":
        return self[np.isin(self.kind, kinds)]

    def with_play(self, play: int) -> "MovementTable":
        """The same movements, all marked as from this play (a new table; this one is left as it was)."""
        return replace(self, play=np.full(len(self), play, dtype=np.int64))


def as_table(movs) -> MovementTable:
    """A MovementTable, from a table or from a list of Movement rows."""
    return movs if isinstance(movs, MovementTable) else MovementTable.from_rows(movs)


JUMP_MIN_DIAMETERS = 2.0  # a jump is farther than this many circle diameters (and slower than a stream)


def stream_gap_mask(objs) -> np.ndarray:
    """Per consecutive pair k -> k+1: the notes are at most STREAM_GAP_MS apart."""
    times = np.array([o.time_ms for o in objs], float)
    return np.diff(times) <= STREAM_GAP_MS


def jump_mask(objs, radius: float) -> np.ndarray:
    """Per consecutive pair k -> k+1: a jump. The first note is not a slider, the notes are more than
    JUMP_MIN_DIAMETERS circle diameters apart and more than STREAM_GAP_MS in time."""
    if len(objs) < 2:
        return np.zeros(0, bool)
    times = np.array([o.time_ms for o in objs], float)
    xy = np.array([[o.x, o.y] for o in objs], float)
    d = np.diff(xy, axis=0)
    not_slider = np.array([o.kind != "slider" for o in objs[:-1]])
    far = np.hypot(d[:, 0], d[:, 1]) > JUMP_MIN_DIAMETERS * (2 * radius)
    return not_slider & far & (np.diff(times) > STREAM_GAP_MS)


def classify(gap_ms: float, dist: float, diameter: float) -> str:
    if gap_ms <= STREAM_GAP_MS:
        return "stream" if dist <= 1.2 * diameter else "spaced_stream"
    if dist > JUMP_MIN_DIAMETERS * diameter:
        return "jump"
    return "other"


def movements_from(targets: np.ndarray, times: np.ndarray, cursor: np.ndarray, radius: float,
                   mm_per_osupx: np.ndarray, kinds: list[str] | None = None) -> MovementTable:
    """kinds: object kinds; a movement leaving a slider is measured from its head, so it gets kind "slider"
    and stays out of jump statistics."""
    c: dict[str, list] = {n: [] for n in _COLUMN_NAMES}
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
        c["i"].append(i)
        c["kind"].append(kind)
        c["distance_osupx"].append(dist)
        c["distance_mm_x"].append(abs(d[0]) * mm_per_osupx[0])
        c["distance_mm_y"].append(abs(d[1]) * mm_per_osupx[1])
        c["gap_ms"].append(float(times[i] - times[i - 1]))
        c["along"].append(along)
        c["across"].append(across)
        c["err_x_mm"].append(e[0] * sx * mm_per_osupx[0])
        c["err_y_mm"].append(e[1] * sy * mm_per_osupx[1])
        c["hover"].append(float("nan"))
        c["area_w_mm"].append(float("nan"))
        c["area_h_mm"].append(float("nan"))
        c["err_osu_x"].append(float(e[0]))
        c["err_osu_y"].append(float(e[1]))
        c["radius_osupx"].append(float(radius))
        c["target_x"].append(float(targets[i][0]))
        c["target_y"].append(float(targets[i][1]))
        c["along_mm"].append(float(e_mm @ d_mm / n_mm) if n_mm > 0 else float("nan"))
        c["play"].append(-1)
    return MovementTable.from_columns(c)


def _mm_per_osupx(log: HaimLog, sync: PlaySync) -> np.ndarray:
    px_mm = np.array(pen_of(log).area.px_per_mm)
    return sync.pf.scale / px_mm


def cursor_at(log: HaimLog, sync: PlaySync, song_ms: np.ndarray) -> np.ndarray:
    """Raw pen (the hand) in osu!px at the given song times; NaN inside gaps."""
    return pen_of(log).osu_at(sync, song_ms)


def movements(log: HaimLog, sync: PlaySync, bm: Beatmap) -> MovementTable:
    if not bm.objects:
        return MovementTable.empty()
    times = np.array([o.time_ms for o in bm.objects])
    targets = np.array([[o.x, o.y] for o in bm.objects])
    movs = movements_from(targets, times, cursor_at(log, sync, times), bm.radius_osupx, _mm_per_osupx(log, sync),
                          kinds=[o.kind for o in bm.objects])
    if len(movs):
        am = pen_of(log).area
        movs.hover = np.array(hover_at(log, sync.wall_of_song(times[movs.i])), dtype=np.float64)
        movs.area_w_mm = np.full(len(movs), am.tablet_w_mm, dtype=np.float64)
        movs.area_h_mm = np.full(len(movs), am.tablet_h_mm, dtype=np.float64)
    return movs


def _hover_track(log: HaimLog) -> tuple[np.ndarray, np.ndarray]:
    t = log.raw["t"].astype(float)
    hv = log.raw["hover"].astype(float)
    hv[log.raw["hover"] == UNKNOWN_HOVER] = np.nan
    return t, hv


def _hover_lookup(t: np.ndarray, hv: np.ndarray, wall_t: np.ndarray) -> np.ndarray:
    q = np.asarray(wall_t, float)
    if len(t) == 0:
        return np.full(q.shape, np.nan)
    i = np.clip(np.searchsorted(t, q), 1, len(t) - 1)
    j = np.where(np.abs(t[i] - q) < np.abs(t[i - 1] - q), i, i - 1)
    out = hv[j]
    out[np.abs(t[j] - q) > 0.020] = np.nan
    return out


def hover_at(log: HaimLog, wall_t: np.ndarray) -> np.ndarray:
    """Hover distance of the nearest raw report (within 20 ms); NaN if unknown or in a gap."""
    return _hover_lookup(*_hover_track(log), wall_t)


def hover_profile(log: HaimLog, sync: PlaySync, bm: Beatmap) -> dict[str, np.ndarray]:
    """Per movement kind: rows of hover distance from -150 to +150 ms around each note's hit time."""
    if not bm.objects or not (log.raw["hover"] != UNKNOWN_HOVER).any():
        return {}
    times = np.array([o.time_ms for o in bm.objects])
    targets = np.array([[o.x, o.y] for o in bm.objects])
    movs = movements_from(targets, times, targets.copy(), bm.radius_osupx, np.ones(2),
                          kinds=[o.kind for o in bm.objects])
    if not len(movs):
        return {}
    # every row in one lookup: the log is read once, not once per note
    rows = _hover_lookup(*_hover_track(log), sync.wall_of_song(times[movs.i][:, None] + OFFSETS_MS))
    out: dict[str, list[np.ndarray]] = {}
    for kind, row in zip(movs.kind.tolist(), rows):
        if np.isfinite(row).sum() >= len(row) // 2:
            out.setdefault(kind, []).append(row)
    return {k: np.vstack(v) for k, v in out.items()}


def _window(t: np.ndarray, seconds: float, minimum: int = 5) -> int:
    rate = (len(t) - 1) / max(t[-1] - t[0], 1e-9)
    return max(minimum, int(round(seconds * rate)) | 1)


def _smooth(t: np.ndarray, xy: np.ndarray, seconds: float = SMOOTH_WINDOW_S, deriv: int = 0) -> np.ndarray:
    w = _window(t, seconds)
    if len(t) < w:
        return np.full_like(xy, np.nan, dtype=float)
    dt = (t[-1] - t[0]) / max(len(t) - 1, 1)
    return savgol_filter(xy, w, 2, deriv=deriv, delta=dt, axis=0, mode="interp")


def _residual(t: np.ndarray, xy: np.ndarray) -> np.ndarray:
    """Path minus a local quadratic fit (~35 ms): what is left is shake, not the path's shape."""
    return np.asarray(xy, float) - _smooth(t, np.asarray(xy, float))


def _valid(mask: np.ndarray, t: np.ndarray) -> np.ndarray:
    pad = _window(t, SMOOTH_WINDOW_S) // 2
    v = mask.copy()
    v[:pad] = False
    v[len(v) - pad:] = False
    return v


def jitter_rms(t: np.ndarray, xy_mm: np.ndarray, mask: np.ndarray) -> float:
    """RMS of the residual from a local quadratic fit, over masked samples (both axes)."""
    if len(t) < 7 or mask.sum() == 0:
        return float("nan")
    return _jitter_of(_residual(t, xy_mm), t, mask)


def _jitter_of(r: np.ndarray, t: np.ndarray, mask: np.ndarray) -> float:
    """jitter_rms from a residual already computed (one fit over the track, many masks)."""
    if len(t) < 7 or mask.sum() == 0:
        return float("nan")
    v = _valid(mask, t)
    if v.sum() == 0:
        return float("nan")
    return float(np.sqrt(np.mean(np.sum(r[v] ** 2, axis=1))))


def motion_axis_normal(t: np.ndarray, xy: np.ndarray) -> np.ndarray:
    """Unit normal to the local motion axis (sign-free orientation averaged over ~100 ms)."""
    v = _smooth(t, np.asarray(xy, float), deriv=1)
    w = _window(t, AXIS_WINDOW_S)
    mxx, mxy, myy = (uniform_filter1d(a, w, mode="constant", cval=0.0)  # the same box mean as np.convolve(a, 1/w, "same")
                     for a in (v[:, 0] * v[:, 0], v[:, 0] * v[:, 1], v[:, 1] * v[:, 1]))
    th = 0.5 * np.arctan2(2 * mxy, mxx - myy)
    return np.column_stack([-np.sin(th), np.cos(th)])


def across_jitter_rms(t: np.ndarray, xy_mm: np.ndarray, mask: np.ndarray) -> float:
    """Sideways shake only (the direction stream steadiness works on); ignores turns along the path."""
    if len(t) < 7 or mask.sum() == 0:
        return float("nan")
    return _across_of(_residual(t, xy_mm), t, xy_mm, mask)


def _across_of(r: np.ndarray, t: np.ndarray, xy_mm: np.ndarray, mask: np.ndarray) -> float:
    """across_jitter_rms from a residual already computed."""
    if len(t) < 7 or mask.sum() == 0:
        return float("nan")
    return _rms_valid(np.sum(r * motion_axis_normal(t, xy_mm), axis=1), t, mask)


def _rms_valid(r1: np.ndarray, t: np.ndarray, mask: np.ndarray) -> float:
    """RMS of a 1-D residual over the masked samples away from the track's ends."""
    if len(t) < 7 or mask.sum() == 0:
        return float("nan")
    v = _valid(mask, t)
    if v.sum() == 0:
        return float("nan")
    return float(np.sqrt(np.mean(r1[v] ** 2)))


WOBBLE_WINDOW_S = 0.06
WOBBLE_MIN_SAMPLES = 200


def wobble_grid(t: np.ndarray, mask: np.ndarray, window_s: float = WOBBLE_WINDOW_S):
    """The 1 kHz grid stream_wobble_rms measures on, and the mask on it. None if there is too little to measure."""
    t = np.asarray(t, float)
    if len(t) < 7 or not np.any(mask):
        return None
    g = np.arange(t[0], t[-1], 0.001)
    m = np.interp(g, t, np.asarray(mask, float)) > 0.5
    pad = int(round(window_s * 1000))
    m[:pad] = False
    m[len(m) - pad:] = False
    if m.sum() < WOBBLE_MIN_SAMPLES:
        return None
    return g, m


def wobble_on(grid, t: np.ndarray, xy_mm: np.ndarray, window_s: float = WOBBLE_WINDOW_S) -> float:
    """stream_wobble_rms on a grid from wobble_grid (the grid only depends on t and the mask)."""
    if grid is None:
        return float("nan")
    g, m = grid
    t = np.asarray(t, float)
    xy = np.column_stack([np.interp(g, t, np.asarray(xy_mm, float)[:, j]) for j in range(2)])
    r = np.sum((xy - _smooth(g, xy, window_s)) * motion_axis_normal(g, xy), axis=1)
    return float(np.sqrt(np.mean(r[m] ** 2)))


def stream_wobble_rms(t: np.ndarray, xy_mm: np.ndarray, mask: np.ndarray, window_s: float = WOBBLE_WINDOW_S) -> float:
    """Fast sideways wobble: RMS of the sideways residual from a `window_s` smooth, on a 1 kHz grid.

    The 60 ms window keeps what changes faster than ~16 Hz: shake the eye sees in streams, not the path's turns.
    Resampling first lets raw 133 Hz reports and 1 kHz filter output be compared fairly.
    """
    return wobble_on(wobble_grid(t, mask, window_s), t, xy_mm, window_s)


def still_mask(t: np.ndarray, xy_mm: np.ndarray, max_speed: float = STILL_MAX_MM_S) -> np.ndarray:
    """Samples where the (smoothed) pen is nearly still: holds count only these, not braking motion."""
    if len(t) < 7:
        return np.zeros(len(t), bool)
    sp = np.linalg.norm(_smooth(t, np.asarray(xy_mm, float), deriv=1), axis=1)
    return sp < max_speed


def _windows_mask(t: np.ndarray, w0: np.ndarray, w1: np.ndarray) -> np.ndarray:
    """Samples inside any [w0, w1] window (inclusive)."""
    out = np.zeros(len(t), bool)
    if not len(w0) or not len(t):
        return out
    if np.all(t[1:] >= t[:-1]):
        a = np.searchsorted(t, w0, "left")
        b = np.searchsorted(t, w1, "right")
        keep = b > a
        d = np.zeros(len(t) + 1, np.int64)
        np.add.at(d, a[keep], 1)
        np.add.at(d, b[keep], -1)
        return np.cumsum(d[:-1]) > 0
    for lo, hi in zip(w0, w1):
        out |= (t >= lo) & (t <= hi)
    return out


def hold_stream_masks(t: np.ndarray, sync: PlaySync, bm: Beatmap) -> tuple[np.ndarray, np.ndarray]:
    """Samples (by wall time t) inside hold windows (around isolated circles) and inside stream runs."""
    t = np.asarray(t, float)
    objs = bm.objects
    times = np.array([o.time_ms for o in objs]) if objs else np.zeros(0)
    nxt = np.r_[np.diff(times), np.inf] if len(times) else np.zeros(0)
    diameter = 2 * bm.radius_osupx
    hold_at = np.flatnonzero(nxt >= HOLD_MIN_NEXT_MS)
    stream_at = [i for i in range(len(objs) - 1)
                 if classify(nxt[i], float(np.hypot(objs[i + 1].x - objs[i].x, objs[i + 1].y - objs[i].y)),
                             diameter) == "stream"]
    hold = _windows_mask(t, sync.wall_of_song(times[hold_at] - HOLD_WINDOW_MS),
                         sync.wall_of_song(times[hold_at] + HOLD_WINDOW_MS))
    sa = np.array(stream_at, int)
    stream = _windows_mask(t, sync.wall_of_song(times[sa]), sync.wall_of_song(times[sa + 1]))
    return hold, stream


def shake_parts(log: HaimLog) -> dict:
    """The whole-log pieces of shake(): the same for every play on this log, so they can be made once."""
    am = area_from_header(log.header)
    raw = log.raw
    t = raw["t"].astype(float)
    # float32 on purpose: raw["x"] stays float32 here, so these mm differ in the last bits from pen_of(log).mm
    # (float64). Outputs are pinned to the float32 values; changing it would move the shake numbers.
    mm = np.column_stack([raw["x"] / am.units_per_mm_x, raw["y"] / am.units_per_mm_y])
    parts = {"t": t, "still": still_mask(t, mm), "known": raw["hover"] != UNKNOWN_HOVER,
             "bucket": raw["hover"] // HOVER_BUCKET, "r": None, "across": None}
    if len(t) >= 7:
        r = _residual(t, mm)
        parts["r"], parts["across"] = r, np.sum(r * motion_axis_normal(t, mm), axis=1)
    return parts


def shake(log: HaimLog, sync: PlaySync, bm: Beatmap, parts: dict | None = None) -> dict:
    """parts: shake_parts(log), when several plays share the log."""
    pt = parts if parts is not None else shake_parts(log)
    t, r = pt["t"], pt["r"]
    hold, stream = hold_stream_masks(t, sync, bm)
    hold &= pt["still"]
    by_hover = {}
    known, bucket = pt["known"], pt["bucket"]
    either = hold | stream
    for b in np.unique(bucket[known]):
        m = known & (bucket == b) & either
        if m.sum() >= 20:
            by_hover[int(b) * HOVER_BUCKET] = _jitter_of(r, t, m)
    if r is None:
        return {"hold": float("nan"), "stream": float("nan"), "by_hover": by_hover}
    return {"hold": _jitter_of(r, t, hold), "stream": _rms_valid(pt["across"], t, stream), "by_hover": by_hover}


def ideal_area(movs, area_w_mm: float, area_h_mm: float) -> dict:
    """Suggested area from jump over/underaim. Each jump is measured against the area it was played on
    (area_w_mm/area_h_mm are only for jumps that don't know theirs); each area's suggestion is weighted
    by how much jump distance it has. movs: a MovementTable (or a list of Movement)."""
    jumps = as_table(movs).of_kind("jump")
    w = np.where(np.isfinite(jumps.area_w_mm), jumps.area_w_mm, area_w_mm)
    h = np.where(np.isfinite(jumps.area_h_mm), jumps.area_h_mm, area_h_mm)
    keys = list(zip(w.tolist(), h.tolist()))
    groups: dict[tuple[float, float], list[int]] = {}
    for k, key in enumerate(keys):
        groups.setdefault(key, []).append(k)

    def axis(dist, err, size_of):
        """Pooled overaim factor and the distance-weighted suggested size along one axis."""
        sw = swk = sws = 0.0
        for area, idx in groups.items():
            d = dist[idx]
            e = err[idx]
            wt = float(np.sum(d * d))
            if wt <= 0:
                continue
            k = float(np.sum(d * e) / wt)
            sw, swk, sws = sw + wt, swk + wt * k, sws + wt * size_of(area) * (1 + k)
        return (swk / sw, sws / sw) if sw > 0 else (0.0, size_of(keys[-1]) if len(jumps) else 0.0)

    kx, width = axis(jumps.distance_mm_x, jumps.err_x_mm, lambda a: a[0])
    ky, height = axis(jumps.distance_mm_y, jumps.err_y_mm, lambda a: a[1])
    areas = [{"width_mm": a[0], "height_mm": a[1], "n": len(idx)} for a, idx in groups.items()]
    return {"k_x": kx, "k_y": ky, "width_mm": width, "height_mm": height, "n": len(jumps), "areas": areas}