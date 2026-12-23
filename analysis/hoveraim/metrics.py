"""Aim measurements: over/underaim per movement, shake, and the informational ideal area."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .beatmap import Beatmap
from .haimlog import HaimLog
from .mapping import area_from_header, screen_to_osu, tablet_to_screen
from .sync import PlaySync, _sample

STREAM_GAP_MS = 120.0
HOLD_WINDOW_MS = 60.0
HOLD_MIN_NEXT_MS = 250.0
SMOOTH_WINDOW_S = 0.025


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


def classify(gap_ms: float, dist: float, diameter: float) -> str:
    if gap_ms <= STREAM_GAP_MS:
        return "stream" if dist <= 1.2 * diameter else "spaced_stream"
    if dist > 2 * diameter:
        return "jump"
    return "other"


def movements_from(targets: np.ndarray, times: np.ndarray, cursor: np.ndarray, radius: float,
                   mm_per_osupx: np.ndarray) -> list[Movement]:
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
        out.append(Movement(
            i, classify(float(times[i] - times[i - 1]), dist, 2 * radius), dist,
            abs(d[0]) * mm_per_osupx[0], abs(d[1]) * mm_per_osupx[1], float(times[i] - times[i - 1]),
            along, across,
            e[0] * sx * mm_per_osupx[0], e[1] * sy * mm_per_osupx[1]))
    return out


def _mm_per_osupx(log: HaimLog, sync: PlaySync) -> np.ndarray:
    am = area_from_header(log.header)
    px_mm = np.array(am.px_per_mm)
    return sync.pf.scale / px_mm


def cursor_at(log: HaimLog, sync: PlaySync, song_ms: np.ndarray) -> np.ndarray:
    """Raw pen (the hand) in osu!px at the given song times; NaN inside gaps."""
    am = area_from_header(log.header)
    t = log.raw["t"].astype(float)
    xy = tablet_to_screen(am, np.column_stack([log.raw["x"], log.raw["y"]]))
    p, ok = _sample(t, xy, sync.wall_of_song(song_ms))
    out = screen_to_osu(sync.pf, p)
    out[~ok] = np.nan
    return out


def movements(log: HaimLog, sync: PlaySync, bm: Beatmap) -> list[Movement]:
    if not bm.objects:
        return []
    times = np.array([o.time_ms for o in bm.objects])
    targets = np.array([[o.x, o.y] for o in bm.objects])
    return movements_from(targets, times, cursor_at(log, sync, times), bm.radius_osupx, _mm_per_osupx(log, sync))


def jitter_rms(t: np.ndarray, xy_mm: np.ndarray, mask: np.ndarray) -> float:
    """RMS distance between the path and its centred ~25 ms moving average, over masked samples."""
    if len(t) < 5 or mask.sum() == 0:
        return float("nan")
    rate = (len(t) - 1) / max(t[-1] - t[0], 1e-9)
    k = max(3, int(round(SMOOTH_WINDOW_S * rate)) | 1)
    kern = np.ones(k) / k
    pad = k // 2
    sm = np.column_stack([np.convolve(np.pad(xy_mm[:, j], pad, mode="edge"), kern, mode="valid") for j in range(2)])
    valid = mask.copy()
    valid[:pad] = valid[len(valid) - pad:] = False
    if valid.sum() == 0:
        return float("nan")
    return float(np.sqrt(np.mean(np.sum((xy_mm[valid] - sm[valid]) ** 2, axis=1))))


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
    by_hover = {}
    known = raw["hover"] != 255
    for b in np.unique(raw["hover"][known] // 8):
        m = known & (raw["hover"] // 8 == b) & (hold | stream)
        if m.sum() >= 20:
            by_hover[int(b) * 8] = jitter_rms(t, mm, m)
    return {"hold": jitter_rms(t, mm, hold), "stream": jitter_rms(t, mm, stream), "by_hover": by_hover}


def ideal_area(movs: list[Movement], area_w_mm: float, area_h_mm: float) -> dict:
    jumps = [m for m in movs if m.kind == "jump"]

    def k(d, e):
        d, e = np.asarray(d), np.asarray(e)
        den = float(np.sum(d * d))
        return float(np.sum(d * e) / den) if den > 0 else 0.0

    kx = k([m.distance_mm_x for m in jumps], [m.err_x_mm for m in jumps])
    ky = k([m.distance_mm_y for m in jumps], [m.err_y_mm for m in jumps])
    return {"k_x": kx, "k_y": ky, "width_mm": area_w_mm * (1 + kx), "height_mm": area_h_mm * (1 + ky),
            "n": len(jumps)}
