"""Helpers only tests use: they once lived in the package. Built on the package internals they used then."""
from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path

import numpy as np

from hoveraim.evaluator import make_evaluator
from hoveraim.haimlog import read_haim
from hoveraim.metrics import WOBBLE_WINDOW_S, _across_of, _residual, wobble_grid, wobble_on
from hoveraim.osr import read_osr
from hoveraim.score import _fast_mask, _jump_end_mask, _lag_on, _lag_prep, _raw_motion, _slow_mask
from hoveraim.score import RISING_TOL_MM_S2
from hoveraim.settings import PRESETS
from hoveraim.sim import SIM_DTYPE, _sim_popen_kwargs
from hoveraim.sync import MATCH_SLACK_S, coarse_start
from hoveraim.tune import _memo, _search


def _lag(pos, vel, sp, sim_mm, m) -> float:
    return _lag_on(_lag_prep(pos, vel, sp, m), sim_mm)


def _decel_mask(sp, acc, min_speed):
    """Jump speeds while slowing down: the part of _fast_mask's complement above min_speed."""
    return (sp > min_speed) & ~(acc >= -RISING_TOL_MM_S2)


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


def fit(plays, base: dict, evaluate=None, sim_path=None, passes: int = 3, steps: int = 5, threads: int = 1):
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


def across_jitter_rms(t: np.ndarray, xy_mm: np.ndarray, mask: np.ndarray) -> float:
    """Sideways shake only (the direction stream steadiness works on); ignores turns along the path."""
    if len(t) < 7 or mask.sum() == 0:
        return float("nan")
    return _across_of(_residual(t, xy_mm), t, xy_mm, mask)


def stream_wobble_rms(t: np.ndarray, xy_mm: np.ndarray, mask: np.ndarray, window_s: float = WOBBLE_WINDOW_S) -> float:
    """Fast sideways wobble: RMS of the sideways residual from a `window_s` smooth, on a 1 kHz grid."""
    return wobble_on(wobble_grid(t, mask, window_s), t, xy_mm, window_s)


def match_plays(log_paths: list[Path], replay_paths: list[Path]) -> list[tuple[Path, Path]]:
    spans = []
    for lp in log_paths:
        log = read_haim(lp)
        if len(log.raw):
            spans.append((lp, *log.span))
    pairs = []
    for rp in replay_paths:
        rep = read_osr(rp)
        start, end = coarse_start(rep), rep.end_utc.timestamp()
        for lp, s0, s1 in spans:
            if s0 - MATCH_SLACK_S <= start and end <= s1 + MATCH_SLACK_S:
                pairs.append((lp, rp))
                break
    return pairs
