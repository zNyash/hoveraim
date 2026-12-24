"""Match pen logs to replays and find the exact time offset between them."""
from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np

from .beatmap import speed_of
from .haimlog import HaimLog, read_haim
from .mapping import Playfield, area_from_header, osu_to_screen, screen_to_osu, tablet_to_screen
from .osr import Replay, read_osr

MATCH_SLACK_S = 10.0
GAP_S = 0.020
SEARCH_S = 2.0
OK_RESIDUAL_OSUPX = 3.0


@dataclass
class PlaySync:
    replay_path: Path | None
    log_path: Path | None
    start_wall: float  # coarse start (unix s)
    speed: float
    offset_s: float
    drift: float
    pf: Playfield
    residual_osupx: float
    ok: bool

    def wall_of_song(self, song_ms) -> np.ndarray:
        el = np.asarray(song_ms, dtype=float) / self.speed / 1000.0
        return self.start_wall + self.offset_s + el * (1.0 + self.drift)


def coarse_start(replay: Replay) -> float:
    return replay.end_utc.timestamp() - replay.song_length_ms / speed_of(replay.mods) / 1000.0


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


def pen_track(log: HaimLog) -> tuple[np.ndarray, np.ndarray]:
    """What osu! saw: filtered output if the log has it, raw pen otherwise. Returns (t, screen xy)."""
    am = area_from_header(log.header)
    raw_t = log.raw["t"].astype(float)
    raw_xy = tablet_to_screen(am, np.column_stack([log.raw["x"], log.raw["y"]]))
    if not len(log.filtered) or not len(log.raw):
        return raw_t, raw_xy
    f = log.filtered
    ft = f["t"].astype(float)
    as_units = tablet_to_screen(am, np.column_stack([f["x"], f["y"]]))
    as_px = np.column_stack([f["x"], f["y"]]).astype(float)
    # Plugin builds before the fix logged the filter's output after OTD had already turned it into screen
    # pixels; a joined track can hold both. Per sample, whichever reading lands next to the raw pen is right
    # (the two readings are thousands of px apart, so this never flips on noise).
    ref = np.column_stack([np.interp(ft, raw_t, raw_xy[:, 0]), np.interp(ft, raw_t, raw_xy[:, 1])])
    px_closer = np.linalg.norm(as_px - ref, axis=1) < np.linalg.norm(as_units - ref, axis=1)
    return ft, np.where(px_closer[:, None], as_px, as_units)


def _sample(t: np.ndarray, xy: np.ndarray, q: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Linear interpolation; mask is False where the nearest report is more than GAP_S away."""
    q = np.asarray(q, dtype=float)
    if len(q) and len(t) > 2 and np.all(np.isfinite(q)):
        # Only the stretch of the track the queries fall in (plus one report each side): a play is minutes of a
        # session that can be hours long. Same neighbours, so the same numbers.
        lo = min(max(int(np.searchsorted(t, q.min(), "left")) - 1, 0), len(t) - 2)
        hi = max(min(int(np.searchsorted(t, q.max(), "right")) + 1, len(t)), 2)
        t, xy = t[lo:hi], xy[lo:hi]
    x = np.interp(q, t, xy[:, 0])
    y = np.interp(q, t, xy[:, 1])
    i = np.clip(np.searchsorted(t, q), 1, len(t) - 1)
    near = np.minimum(np.abs(t[i] - q), np.abs(t[i - 1] - q))
    ok = (near <= GAP_S) & (q >= t[0]) & (q <= t[-1])
    return np.column_stack([x, y]), ok


def _residual(t, xy, q, target_osu, pf) -> float:
    p, ok = _sample(t, xy, q)
    if ok.sum() < 50:
        return np.inf
    d = np.linalg.norm(screen_to_osu(pf, p[ok]) - target_osu[ok], axis=1)
    return float(np.median(d))


def _best_offset(t, xy, base_q, target, pf, center, half, step) -> float:
    cands = np.arange(center - half, center + half + step / 2, step)
    res = [_residual(t, xy, base_q + o, target, pf) for o in cands]
    return float(cands[int(np.argmin(res))])


def _fit_translation(t, xy, q, target, pf) -> Playfield:
    p, ok = _sample(t, xy, q)
    d = p[ok] - osu_to_screen(replace(pf, x0=0.0, y0=0.0), target[ok])
    return replace(pf, x0=float(np.median(d[:, 0])), y0=float(np.median(d[:, 1])))


def fine_sync(log: HaimLog, replay: Replay, coarse: float, pf: Playfield | None = None) -> PlaySync:
    pf = pf or Playfield()
    speed = speed_of(replay.mods)
    t, xy = pen_track(log)
    song = replay.frames[:, 0]
    target = replay.frames[:, 1:3]
    base_q = coarse + song / speed / 1000.0

    off = 0.0
    for _ in range(2):
        off = _best_offset(t, xy, base_q, target, pf, 0.0 if off == 0.0 else off, SEARCH_S if off == 0.0 else 0.05, 0.005)
        off = _best_offset(t, xy, base_q, target, pf, off, 0.006, 0.00025)
        pf = _fit_translation(t, xy, base_q + off, target, pf)

    # drift: separate offsets on first and last thirds
    n = len(song)
    thirds = [slice(0, n // 3), slice(2 * n // 3, n)]
    offs, mids = [], []
    for sl in thirds:
        o = _best_offset(t, xy, base_q[sl], target[sl], pf, off, 0.02, 0.00025)
        offs.append(o)
        mids.append(float(np.mean(song[sl])) / speed / 1000.0)
    drift = (offs[1] - offs[0]) / (mids[1] - mids[0]) if mids[1] > mids[0] else 0.0
    offset = offs[0] - drift * mids[0]

    sync = PlaySync(None, log.path, coarse, speed, offset, drift, pf, np.inf, False)
    q = sync.wall_of_song(song)
    sync.residual_osupx = _residual(t, xy, q, target, pf)
    sync.ok = bool(sync.residual_osupx <= OK_RESIDUAL_OSUPX)
    return sync
