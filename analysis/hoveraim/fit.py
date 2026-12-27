"""Fit filter slider values by running the real filter (HoverAim.Sim) over logged plays."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .analyze import Play
from .haimlog import HaimLog, read_haim
from .mapping import area_from_header, screen_to_osu, tablet_to_screen
from .metrics import (SMOOTH_WINDOW_S, STILL_MAX_MM_S, _across_of, _jitter_of, _residual, _smooth,
                      hold_stream_masks, wobble_grid, wobble_on)
from .parallel import context, lower_priority
from .paths import below_normal_kwargs, process_priority
from .progress_line import Progress

# Mirrors HoverAim.Core FilterParams defaults (checked against `HoverAim.Sim --defaults` in tests).
BASE_DEFAULTS = {
    "ShakeSmoothingHz": 6.0, "SpeedRelease": 0.2, "BrakingWeight": 0.0, "BrakingRefAccel": 20000.0,
    "StreamSteadiness": 0.0, "PredictionEnabled": False, "PredictionMs": 0.0, "GapResetMs": 25.0, "OutputHz": 1000.0,
}

SEARCH = {  # name: (low, high). Light enough at the top that "responsive" has settings within its budget.
    "ShakeSmoothingHz": (1.0, 20.0),
    "SpeedRelease": (0.01, 3.0),
    "BrakingWeight": (0.0, 4.0),
    "StreamSteadiness": (0.0, 0.9),
}
# Searched on a log scale (a step from 2 to 3 Hz matters as much as one from 12 to 18 Hz), with extra steps so the
# last pass moves by about 13% at most.
LOG_SEARCH = {"ShakeSmoothingHz"}
EXTRA_STEPS = {"ShakeSmoothingHz": 2}
# Added lag allowed per preset (ms over the glide-only baseline): (fast moves, slow moves, end of jumps,
# jump starts).
# The budget alone decides how heavy a preset may go: within it, the steadiest setting wins. The end-of-jump
# limit is what keeps braking in check: braking only adds lag on the final approach of a jump (see _jump_end_mask).
# Its 2/5/10 ms kept their meaning when that measure moved down to the final approach: on the player's plays it
# reads about 1.7x lag_fast_ms and 0.55x lag_slow_ms at the same smoothing, so it still sits between those limits.
# The jump-start limit (lag_start_ms, how late the cursor follows the pen leaving rest) keeps the start of a jump
# from feeling heavy: no other limit covers the first millimetre of a movement (see _starts_prep).
PRESETS: dict[str, tuple[float, float, float, float]] = {
    "responsive": (1.0, 4.0, 2.0, 4.0),
    "balanced": (2.5, 8.0, 5.0, 7.0),
    "stable": (5.0, 15.0, 10.0, 10.0),
}
STOP_WINDOW_MS = 80.0
STOP_SPEED_WINDOW_S = 0.020
# Smoothing switched off: the filter then only glides between reports. Lag is measured against this,
# so the limits are about what the sliders add (the glide's own ~4 ms is a fixed cost). Steadiness is
# measured against it too: each steadiness measure is scored as a fraction of what it is with smoothing off.
PASSTHROUGH = {"ShakeSmoothingHz": 10000.0, "SpeedRelease": 0.0, "BrakingWeight": 0.0, "StreamSteadiness": 0.0,
               "PredictionEnabled": False, "PredictionMs": 0.0}
LAG_KEYS = ("lag_fast_ms", "lag_slow_ms", "lag_decel_ms", "lag_start_ms")  # in the order of a PRESETS budget
# What the fit makes as small as it can: wobble in streams, shake on circles, how far from the centre you stop.
STEADY_KEYS = ("stream_wobble_mm", "jitter_hold_mm", "stop_error_osupx")
OFF_PREFIX = "off_"  # metrics[OFF_PREFIX + k]: the same measure with smoothing off (PASSTHROUGH)
FAST_MIN_MM_S = 150.0  # "jump speeds": never call slower movement fast, even if it is the top quartile
DOTNET_URL = "https://dotnet.microsoft.com/download/dotnet/8.0"
DOTNET_HINT = f"HoverAim needs the .NET 8 runtime (OpenTabletDriver needs it too): {DOTNET_URL}"
SIM_ENV = "HOVERAIM_SIM"


def sim_stamp(sim: Path) -> list:
    """Name, size and mtime of the simulator and of every .dll and .json next to it (a rebuild changes them)."""
    sim = Path(sim)
    files = {sim}
    try:
        files |= {f for f in sim.parent.iterdir() if f.suffix.lower() in (".dll", ".json")}
    except OSError:
        pass
    out = []
    for f in sorted(files):
        try:
            st = f.stat()
            out.append([f.name, st.st_size, st.st_mtime_ns])
        except OSError:
            out.append([f.name, None, None])
    return out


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


def sim_name(platform: str | None = None) -> str:
    return "HoverAim.Sim.exe" if (platform or sys.platform).startswith("win") else "HoverAim.Sim"


SIM_NAME = sim_name()
REPO_SIM = Path(__file__).resolve().parents[2] / "src" / "HoverAim.Sim" / "bin" / "Release" / "net8.0" / SIM_NAME


def find_sim(repo_sim: Path = REPO_SIM, env=None) -> Path | None:
    """The simulator: inside the ready-to-run hoveraim file (sys._MEIPASS/sim), then the repo's build output,
    then $HOVERAIM_SIM. None when there is none."""
    env = os.environ if env is None else env
    cands = []
    if getattr(sys, "frozen", False) and getattr(sys, "_MEIPASS", None):
        cands.append(Path(sys._MEIPASS) / "sim" / SIM_NAME)
    cands.append(Path(repo_sim))
    if env.get(SIM_ENV):
        cands.append(Path(env[SIM_ENV]))
    for c in cands:
        if c.is_file():
            if os.name == "posix" and not os.access(c, os.X_OK):
                try:  # an unpacked bundle can lose the executable bit
                    c.chmod(c.stat().st_mode | 0o111)
                except OSError:
                    pass
            return c
    return None


def sim_start_error(stderr: str) -> str | None:
    """The .NET runtime message when the simulator's error output says the runtime is missing, else None."""
    t = (stderr or "").lower()
    missing = ("you must install" in t and ".net" in t) or ("framework" in t and ("not found" in t or "was not found" in t))
    return DOTNET_HINT if missing else None


DEFAULT_SIM = find_sim() or REPO_SIM
SIM_DTYPE = np.dtype([("t", "<f8"), ("x", "<f4"), ("y", "<f4")])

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
    return keep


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


# ---------- running the simulator ----------

def run_sim(sim_path: Path, log_path: Path, params: dict, t_from: float, t_to: float) -> tuple[np.ndarray, np.ndarray]:
    """One simulator run in its own process (the fit keeps one SimServer per worker instead)."""
    with tempfile.TemporaryDirectory() as d:
        pp, op = Path(d) / "p.json", Path(d) / "o.bin"
        pp.write_text(json.dumps(params))
        subprocess.run([str(sim_path), "--log", str(log_path), "--params", str(pp), "--from", repr(float(t_from)),
                        "--to", repr(float(t_to)), "--out", str(op)], check=True, capture_output=True,
                       **_sim_popen_kwargs())
        a = np.fromfile(op, dtype=SIM_DTYPE)
    return a["t"], np.column_stack([a["x"], a["y"]]).astype(float)


def _sim_child_setup() -> None:
    """In the simulator process before it starts: low priority, and on Linux it dies with the process that
    started it, so an interrupted fit never leaves simulators behind."""
    lower_priority()
    try:
        import ctypes
        import signal
        ctypes.CDLL(None, use_errno=True).prctl(1, signal.SIGKILL)  # PR_SET_PDEATHSIG
    except Exception:  # noqa: BLE001  not Linux: closing stdin still ends it
        pass


def _sim_preexec():
    return _sim_child_setup if os.name == "posix" else None


def _sim_popen_kwargs() -> dict:
    """Low priority for the simulator: nice and die-with-parent on Linux, below-normal class on Windows."""
    return {"preexec_fn": _sim_preexec()} if os.name == "posix" else below_normal_kwargs()


SIM_TIMEOUT_S = 120.0
REBUILD = "rebuild it: dotnet build src/HoverAim.Sim -c Release"


class SimServer:
    """A long-running `HoverAim.Sim --serve` at low priority: reads each log once, runs many parameter sets."""

    def __init__(self, sim_path: Path, out_dir: Path, timeout_s: float = SIM_TIMEOUT_S):
        self.out_dir = Path(out_dir)
        self.timeout_s = timeout_s
        self.n = 0
        # a bigger first GC generation: the filter allocates a little per report, so fewer, cheaper collections
        env = dict(os.environ, DOTNET_GCgen0size=os.environ.get("DOTNET_GCgen0size", "0x4000000"))
        self.proc = subprocess.Popen([str(sim_path), "--serve"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     text=True, bufsize=1, env=env, **_sim_popen_kwargs())

    def _reply(self, log_path: Path) -> str:
        import select
        try:
            ready, _, _ = select.select([self.proc.stdout], [], [], self.timeout_s)
        except (OSError, ValueError):  # no select on pipes here: wait without a limit
            ready = [self.proc.stdout]
        if not ready:
            self.proc.kill()
            self.proc.wait()
            raise RuntimeError(f"HoverAim.Sim gave no answer in {self.timeout_s:g} s on {log_path}; stopped it")
        reply = self.proc.stdout.readline().strip()
        if reply:
            return reply
        code = self.proc.wait(timeout=10)
        if code == 2:  # its usage error: a simulator from before --serve
            raise RuntimeError(f"HoverAim.Sim does not know --serve (built before it?): {REBUILD}")
        raise RuntimeError(f"HoverAim.Sim exited with code {code} while running {log_path}")

    def run(self, log_path: Path, params: dict, t_from: float, t_to: float) -> tuple[np.ndarray, np.ndarray]:
        self.n += 1
        out = self.out_dir / f"sim-{os.getpid()}-{self.n}.bin"
        req = {"log": str(log_path), "params": params, "from": float(t_from), "to": float(t_to), "out": str(out)}
        try:
            self.proc.stdin.write(json.dumps(req) + "\n")
            self.proc.stdin.flush()
        except (BrokenPipeError, OSError):
            pass  # it has exited: _reply says how
        reply = self._reply(log_path)
        if not reply.startswith("ok"):
            raise RuntimeError(f"HoverAim.Sim could not run {log_path}: {reply.removeprefix('error ').strip()}")
        a = np.fromfile(out, dtype=SIM_DTYPE)
        out.unlink()
        return a["t"], np.column_stack([a["x"], a["y"]]).astype(float)

    def close(self) -> None:
        if self.proc.poll() is None:
            try:
                self.proc.stdin.close()
                self.proc.wait(timeout=5)
            except (OSError, subprocess.TimeoutExpired):
                self.proc.kill()
                self.proc.wait()


def sim_defaults(sim_path: Path = DEFAULT_SIM) -> dict:
    return json.loads(subprocess.run([str(sim_path), "--defaults"], check=True, capture_output=True, text=True).stdout)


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

    def __init__(self, plays: list[Play], sim_path: Path = DEFAULT_SIM, threads: int = 1,
                 progress: Progress | None = None):
        self.progress = progress if progress is not None else Progress(out=None)
        self.plays = list(plays)
        log_pres: dict[int, _LogPre] = {}
        for p in self.plays:
            if id(p.log) not in log_pres:
                log_pres[id(p.log)] = _LogPre(p.log)
        pres = [PlayPre(p, log_pres[id(p.log)]) for p in self.plays]
        del log_pres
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
        self._workers: _Workers | None = _Workers(n, (pres, self.groups, Path(sim_path), self._out_dir))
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


def make_evaluator(plays: list[Play], sim_path: Path = DEFAULT_SIM, threads: int = 1,
                   progress: Progress | None = None) -> Evaluator:
    return Evaluator(plays, sim_path, threads, progress)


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
                sim_path: Path = DEFAULT_SIM, passes: int = 3, steps: int = 5,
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
        sim_path: Path = DEFAULT_SIM, passes: int = 3, steps: int = 5,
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
