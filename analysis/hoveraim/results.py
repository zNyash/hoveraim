"""Game results from a replay: hit counts, accuracy, combo and a tap-timing estimate.

The unstable rate here is an approximation of the in-game one: each circle takes the first unused key press
within its 50 hit window. Sliders and spinners are left out. It is always labelled "replay estimate".
"""
from __future__ import annotations

import numpy as np

from .beatmap import Beatmap, speed_of
from .osr import Replay

MOD_RELAX = 128
MOD_AUTOPILOT = 8192
KEY_BITS = 1 | 2 | 4 | 8  # M1, M2, K1, K2
MIN_TAPS = 20
UR_SOURCE = "replay estimate"


def hit_window_50_ms(od: float) -> float:
    return 199.5 - 10.0 * od


def press_times(frames: np.ndarray) -> np.ndarray:
    """Song times of 0->1 transitions on any key bit."""
    if len(frames) == 0:
        return np.zeros(0)
    keys = frames[:, 3].astype(np.int64) & KEY_BITS
    prev = np.concatenate([[0], keys[:-1]])
    return frames[(keys & ~prev) != 0, 0]


def tap_offsets(replay: Replay, bm: Beatmap) -> np.ndarray:
    """Press time - circle time for each matched circle, in real ms (negative = early)."""
    circles = np.sort([o.time_ms for o in bm.objects if o.kind == "circle"])
    presses = press_times(replay.frames)
    w = hit_window_50_ms(bm.od)
    out = []
    j = 0
    for t in circles:
        while j < len(presses) and presses[j] < t - w:
            j += 1
        if j < len(presses) and presses[j] <= t + w:
            out.append(presses[j] - t)
            j += 1
    return np.asarray(out, float) / speed_of(replay.mods)


def tap_stats(offsets: np.ndarray) -> dict:
    n = int(len(offsets))
    if n < MIN_TAPS:
        return {"tap_mean_ms": float("nan"), "ur": float("nan"), "taps": n}
    return {"tap_mean_ms": float(np.mean(offsets)), "ur": float(10.0 * np.std(offsets)), "taps": n}


def replay_results(replay: Replay, bm: Beatmap) -> dict:
    res = {"counts": [int(c) for c in replay.counts], "accuracy": float(replay.accuracy),
           "max_combo": int(replay.max_combo)}
    if replay.mods & (MOD_RELAX | MOD_AUTOPILOT):
        res.update({"tap_mean_ms": float("nan"), "ur": float("nan"), "taps": 0})
    else:
        res.update(tap_stats(tap_offsets(replay, bm)))
    res["ur_source"] = UR_SOURCE
    return res
