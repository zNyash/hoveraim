"""Fit filter slider values by running the real filter (HoverAim.Sim) over logged plays."""
from __future__ import annotations

import json
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path

import numpy as np

from .analyze import Play
from .mapping import area_from_header, screen_to_osu, tablet_to_screen
from .metrics import Movement, _smooth, across_jitter_rms, hold_stream_masks, jitter_rms, still_mask, stream_wobble_rms

# Mirrors HoverAim.Core FilterParams defaults (checked against `HoverAim.Sim --defaults` in tests).
BASE_DEFAULTS = {
    "ShakeSmoothingHz": 6.0, "SpeedRelease": 0.2, "BrakingWeight": 0.0, "BrakingRefAccel": 20000.0,
    "StreamSteadiness": 0.0, "HabitStrength": 0.0,
    "HabitCurve": [{"TravelMm": 0.0, "Multiplier": 1.0}, {"TravelMm": 200.0, "Multiplier": 1.0}],
    "PredictionEnabled": False, "PredictionMs": 0.0, "GapResetMs": 25.0, "OutputHz": 1000.0,
}

SEARCH = {  # name: (low, high)
    "ShakeSmoothingHz": (1.0, 8.0),
    "SpeedRelease": (0.01, 1.0),
    "BrakingWeight": (0.0, 4.0),
    "StreamSteadiness": (0.0, 0.9),
}
# Added lag allowed per preset (ms over the glide-only baseline): (fast moves, slow moves).
PRESETS: dict[str, tuple[float, float]] = {
    "responsive": (1.0, 4.0),
    "balanced": (2.5, 8.0),
    "stable": (5.0, 15.0),
}
STOP_WINDOW_MS = 80.0
STOP_SPEED_WINDOW_S = 0.020
# Smoothing switched off: the filter then only glides between reports. Lag is measured against this,
# so the limits are about what the sliders add (the glide's own ~4 ms is a fixed cost).
PASSTHROUGH = {"ShakeSmoothingHz": 10000.0, "SpeedRelease": 0.0, "BrakingWeight": 0.0, "StreamSteadiness": 0.0,
               "PredictionEnabled": False, "PredictionMs": 0.0}
LAG_KEYS = ("lag_fast_ms", "lag_slow_ms")
FAST_MIN_MM_S = 150.0  # "jump speeds": never call slower movement fast, even if it is the top quartile
HABIT_BUCKETS = [(0, 25), (25, 50), (50, 100), (100, 400)]
DEFAULT_SIM = Path(__file__).resolve().parents[2] / "src" / "HoverAim.Sim" / "bin" / "Release" / "net8.0" / "HoverAim.Sim"

Metrics = dict[str, float]


# ---------- scoring ----------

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


RAW_VEL_WINDOW_S = 0.020
SLOW_BAND = (10.0, 60.0)
SLOW_MIN_RUN_S = 0.050
RISING_TOL_MM_S2 = 500.0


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


def _mean_metrics(ms: list[Metrics]) -> Metrics:
    keys = {k for m in ms for k in m}
    out = {}
    for k in keys:
        v = [m[k] for m in ms if k in m and np.isfinite(m[k])]
        out[k] = float(np.mean(v)) if v else float("nan")
    return out


# ---------- running the simulator ----------

def run_sim(sim_path: Path, log_path: Path, params: dict, t_from: float, t_to: float) -> tuple[np.ndarray, np.ndarray]:
    with tempfile.TemporaryDirectory() as d:
        pp, op = Path(d) / "p.json", Path(d) / "o.bin"
        pp.write_text(json.dumps(params))
        subprocess.run([str(sim_path), "--log", str(log_path), "--params", str(pp), "--from", repr(float(t_from)),
                        "--to", repr(float(t_to)), "--out", str(op)], check=True, capture_output=True)
        a = np.fromfile(op, dtype=[("t", "<f8"), ("x", "<f4"), ("y", "<f4")])
    return a["t"], np.column_stack([a["x"], a["y"]]).astype(float)


def sim_defaults(sim_path: Path = DEFAULT_SIM) -> dict:
    return json.loads(subprocess.run([str(sim_path), "--defaults"], check=True, capture_output=True, text=True).stdout)


def make_evaluator(plays: list[Play], sim_path: Path = DEFAULT_SIM) -> Callable[[dict], Metrics]:
    by_log: dict[Path, list[Play]] = {}
    for p in plays:
        by_log.setdefault(p.log.path, []).append(p)

    def run(params: dict) -> list[Metrics]:
        ms = []
        for log_path, ps in by_log.items():
            w = [p.sync.wall_of_song(list(p.song_range)) for p in ps]
            t0, t1 = min(a for a, _ in w) - 1.0, max(b for _, b in w) + 1.0
            parts = [run_sim(sim_path, fp, params, t0, t1) for fp in ps[0].log.paths]
            t = np.concatenate([pt for pt, _ in parts])
            units = np.concatenate([pu for _, pu in parts]) if parts else np.zeros((0, 2))
            order = np.argsort(t, kind="stable")
            t, units = t[order], units[order]
            ms += [score(t, units, p) for p in ps]
        return ms

    baseline: list[Metrics] = []

    def evaluate(params: dict) -> Metrics:
        if not baseline:
            baseline.extend(run(dict(params, **PASSTHROUGH)))
        ms = run(params)
        for m, b in zip(ms, baseline):
            for k in LAG_KEYS:
                if k in m and k in b:
                    m[k] = m[k] - b[k]
        return _mean_metrics([m for m in ms if m])

    return evaluate


# ---------- fitting ----------

def objective(m: Metrics, budget: tuple[float, float] = PRESETS["balanced"]) -> float:
    if not m:
        return np.inf
    fast, slow = budget
    if m.get("lag_fast_ms", 0) > fast or m.get("lag_slow_ms", 0) > slow:
        return np.inf
    return sum(v for v in (m.get("jitter_hold_mm", 0.0), m.get("jitter_stream_mm", 0.0),
                           m.get("stream_wobble_mm", 0.0), m.get("stream_shape_mm", 0.0),
                           0.02 * m.get("stop_error_osupx", 0.0)) if np.isfinite(v))


def fit_habit_curve(movs: list[Movement]) -> list[dict]:
    """Per hand-travel bucket: braking multiplier that would push the mean jump over/underaim toward 0."""
    jumps = [m for m in movs if m.kind == "jump"]
    curve = []
    for lo, hi in HABIT_BUCKETS:
        b = [m.along for m in jumps if lo <= np.hypot(m.distance_mm_x, m.distance_mm_y) < hi]
        mult = float(np.clip(1.0 + np.mean(b) / 10.0, 0.5, 2.0)) if len(b) >= 10 else 1.0
        curve.append({"TravelMm": (lo + hi) / 2.0, "Multiplier": mult})
    return curve


def _memo(evaluate: Callable[[dict], Metrics]) -> Callable[[dict], Metrics]:
    cache: dict[str, Metrics] = {}

    def run(params: dict) -> Metrics:
        key = json.dumps(params, sort_keys=True)
        if key not in cache:
            cache[key] = evaluate(params)
        return cache[key]
    return run


def _search(evaluate: Callable[[dict], Metrics], base: dict, budget: tuple[float, float],
            passes: int, steps: int, start: dict | None = None) -> tuple[dict | None, Metrics]:
    """Coordinate search over SEARCH within one lag budget, from `start` (default base).
    (None, {}) if no candidate met it."""
    cur = dict(start if start is not None else base)
    best_metrics = evaluate(cur)
    best_score = objective(best_metrics, budget)
    found = np.isfinite(best_score)
    ranges = dict(SEARCH)
    for _ in range(passes):
        for name, (lo, hi) in ranges.items():
            for v in np.linspace(lo, hi, steps):
                cand = dict(cur, **{name: float(v)})
                m = evaluate(cand)
                sc = objective(m, budget)
                if sc < best_score:
                    best_score, best_metrics, cur, found = sc, m, cand, True
        ranges = {k: (max(SEARCH[k][0], cur[k] - (hi - lo) / 4), min(SEARCH[k][1], cur[k] + (hi - lo) / 4))
                  for k, (lo, hi) in ranges.items()}
    if not found:
        return None, {}
    cur["HabitStrength"] = base.get("HabitStrength", 0.0)
    cur["PredictionEnabled"] = base.get("PredictionEnabled", False)
    cur["PredictionMs"] = base.get("PredictionMs", 0.0)
    return cur, best_metrics


def fit_presets(plays: list[Play], base: dict, evaluate: Callable[[dict], Metrics] | None = None,
                sim_path: Path = DEFAULT_SIM, passes: int = 3, steps: int = 5) -> dict[str, tuple[dict | None, Metrics]]:
    """Best setting within each preset's lag budget. One shared cache: no setting is simulated twice.
    Never changes HabitStrength or prediction."""
    run = _memo(evaluate or make_evaluator(plays, sim_path))
    out: dict[str, tuple[dict | None, Metrics]] = {}
    # Tightest budget first. A setting that met a tighter budget meets every looser one, so each search
    # starts from the best of base and the earlier results: a looser preset is never shakier than a tighter one.
    for name, budget in sorted(PRESETS.items(), key=lambda kv: kv[1]):
        seeds = [dict(base)] + [p for p, _ in out.values() if p is not None]
        start = min(seeds, key=lambda p: objective(run(p), budget))
        out[name] = _search(run, base, budget, passes, steps, start)
    return {name: out[name] for name in PRESETS}


def fit(plays: list[Play], base: dict, evaluate: Callable[[dict], Metrics] | None = None,
        sim_path: Path = DEFAULT_SIM, passes: int = 3, steps: int = 5) -> tuple[dict, Metrics, Metrics]:
    """The balanced preset alone. Returns (params, before, after); params = base if nothing met the budget."""
    run = _memo(evaluate or make_evaluator(plays, sim_path))
    before = run(dict(base))
    params, after = _search(run, base, PRESETS["balanced"], passes, steps)
    return (params, before, after) if params is not None else (dict(base), before, before)
