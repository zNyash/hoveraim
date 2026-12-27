"""Match pen logs to replays and find the exact time offset between them."""
from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np

from .beatmap import speed_of
from .haimlog import HaimLog, read_haim
from .mapping import Playfield, osu_to_screen, screen_to_osu, tablet_to_screen
from .osr import Replay, read_osr
from .pen import pen_of

MATCH_SLACK_S = 10.0
GAP_S = 0.020
SEARCH_S = 2.0
OK_RESIDUAL_OSUPX = 3.0
SCALE_SLACK = 0.30       # the fitted scale may differ this much from a guess read from osu!'s config
FREE_SCALE = (1.0, 4.5)  # without that config: any game height from 480 to 2160 px
SNAP_SCALE = 0.01        # a fitted scale this close to the config's is the config's (it is exact; the fit is noise)
COARSE_STEPS = 5         # the first look at the offsets: every 5th step of the 5 ms grid (25 ms)...
COARSE_FRAME_STRIDE = 4  # ...with every 4th replay frame (not for plays with fewer than COARSE_MIN_FRAMES frames)
COARSE_MIN_FRAMES = 800
COARSE_KEEP = 5          # offsets looked at closely: the best five of the first look (a loop every 0.6 s has seven peaks)
REFINE_STEPS = 6         # each looked at 6 steps (30 ms) either side, on the 5 ms grid, with every frame
SYNC_VERSION = 2         # bumped when sync can match plays it could not before: cached failures are tried again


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
    reason: str = ""  # why ok is False, in words for the player

    def wall_of_song(self, song_ms) -> np.ndarray:
        el = np.asarray(song_ms, dtype=float) / self.speed / 1000.0
        return self.start_wall + self.offset_s + el * (1.0 + self.drift)

    def song_of_wall(self, t) -> np.ndarray:
        """Song ms at wall times: the other way round from wall_of_song."""
        return (t - self.start_wall - self.offset_s) / (1 + self.drift) * self.speed * 1000.0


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
    pen = pen_of(log)
    am = pen.area
    raw_t, raw_xy = pen.t, pen.screen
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


def scale_range(guess: Playfield, from_config: bool) -> tuple[float, float]:
    return (guess.scale * (1 - SCALE_SLACK), guess.scale * (1 + SCALE_SLACK)) if from_config else FREE_SCALE


def fit_similarity(p: np.ndarray, q: np.ndarray, srange: tuple[float, float]) -> Playfield:
    """Least squares p ~ s*q + (x0, y0) (screen px from osu!px; one scale, no rotation), s clipped to srange."""
    pm, qm = p.mean(axis=0), q.mean(axis=0)
    qc = q - qm
    var = float(np.sum(qc * qc))
    s = float(np.sum((p - pm) * qc)) / var if var > 0 else srange[0]
    s = float(np.clip(s, *srange))
    x0, y0 = pm - s * qm
    return Playfield(s, float(x0), float(y0))


def _free_residual(t, xy, q, target, srange) -> tuple[float, Playfield | None]:
    """Median miss (osu!px) after fitting the playfield to this stretch: finds the time offset without knowing
    where osu! drew its playfield."""
    p, ok = _sample(t, xy, q)
    if ok.sum() < 50:
        return np.inf, None
    pf = fit_similarity(p[ok], target[ok], srange)
    d = np.linalg.norm(screen_to_osu(pf, p[ok]) - target[ok], axis=1)
    return float(np.median(d)), pf


def _robust_playfield(t, xy, q, target, srange) -> Playfield:
    """fit_similarity, refitted twice without the samples that miss most (pen past the area's edge, where OTD
    clamps it and the log does not)."""
    p, ok = _sample(t, xy, q)
    p, tg = p[ok], target[ok]
    keep = np.ones(len(p), bool)
    pf = fit_similarity(p, tg, srange)
    for _ in range(2):
        d = np.linalg.norm(screen_to_osu(pf, p) - tg, axis=1)
        keep = d <= max(3.0 * float(np.median(d)), 2.0)
        if keep.sum() < 50:
            break
        pf = fit_similarity(p[keep], tg[keep], srange)
    return pf


def _scan_offsets(t, xy, base_q, target, srange, cands: np.ndarray, stride: int = 1) -> list[float]:
    """The miss (_free_residual) at each candidate offset, from every stride-th replay frame."""
    q, tg = base_q[::stride], target[::stride]
    return [_free_residual(t, xy, q + o, tg, srange)[0] for o in cands]


def _rough_offset(t, xy, base_q, target, srange) -> float:
    """The offset within SEARCH_S where a fitted playfield lines the pen up with the replay cursor best, on a grid
    of 5 ms. Looks at every 25 ms with a quarter of the frames first, then at 5 ms with all of them around the
    COARSE_KEEP best (apart from each other: a map that loops every so often has several near-equal peaks)."""
    grid = np.arange(-SEARCH_S, SEARCH_S + 0.0025, 0.005)
    stride = COARSE_FRAME_STRIDE if len(base_q) >= COARSE_MIN_FRAMES else 1  # a short play has no frames to spare
    coarse = np.arange(0, len(grid), COARSE_STEPS)
    miss = np.array(_scan_offsets(t, xy, base_q, target, srange, grid[coarse], stride))
    if not np.isfinite(miss).any():  # too little pen data at any offset: the full scan decides, as it always did
        return float(grid[int(np.argmin(_scan_offsets(t, xy, base_q, target, srange, grid)))])
    picked: list[int] = []
    for k in np.argsort(miss, kind="stable"):
        if not np.isfinite(miss[k]):
            break
        i = int(coarse[k])
        if all(abs(i - j) > REFINE_STEPS for j in picked):
            picked.append(i)
        if len(picked) == COARSE_KEEP:
            break
    near = sorted({j for i in picked for j in range(max(i - REFINE_STEPS, 0), min(i + REFINE_STEPS, len(grid) - 1) + 1)})
    fine = _scan_offsets(t, xy, base_q, target, srange, grid[near])
    best = int(np.argmin(fine))  # the first of equals: the lowest offset, as in the full scan
    if not np.isfinite(fine[best]):
        return float(grid[int(np.argmin(_scan_offsets(t, xy, base_q, target, srange, grid)))])
    return float(grid[near[best]])


def find_playfield(t, xy, base_q, target, guess: Playfield, srange) -> tuple[float, Playfield]:
    """(rough time offset, playfield): the offset within SEARCH_S where a fitted playfield lines the pen up with
    the replay cursor best. A scale within SNAP_SCALE of the guess is taken as the guess's."""
    off = _rough_offset(t, xy, base_q, target, srange)
    pf = _robust_playfield(t, xy, base_q + off, target, srange)
    if abs(pf.scale / guess.scale - 1.0) <= SNAP_SCALE:
        pf = _fit_translation(t, xy, base_q + off, target, replace(pf, scale=guess.scale))
    return off, pf


def fine_sync(log: HaimLog, replay: Replay, coarse: float, pf: Playfield | None = None,
              srange: tuple[float, float] | None = None) -> PlaySync:
    """pf: the starting guess (playfield_guess); srange: the scales the fit may use (scale_range)."""
    guess = pf or Playfield()
    srange = srange or scale_range(guess, False)
    speed = speed_of(replay.mods)
    t, xy = pen_track(log)
    song = replay.frames[:, 0]
    target = replay.frames[:, 1:3]
    base_q = coarse + song / speed / 1000.0

    off, pf = find_playfield(t, xy, base_q, target, guess, srange)
    for _ in range(2):
        off = _best_offset(t, xy, base_q, target, pf, off, 0.05, 0.005)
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
    if not sync.ok:
        sync.reason = mismatch_reason(sync.residual_osupx, pf, srange)
    return sync


def mismatch_reason(residual: float, pf: Playfield, srange: tuple[float, float]) -> str:
    if not np.isfinite(residual):
        return "the pen log has too little data during the play"
    at_edge = min(abs(pf.scale - srange[0]), abs(pf.scale - srange[1])) < 1e-6
    size = ", and the playfield size it needed is far from what osu!'s resolution gives" if at_edge else ""
    return (f"the cursor paths didn't line up (median miss {residual:.0f} osu!px{size}): "
            "check osu!'s resolution and your tablet area")
