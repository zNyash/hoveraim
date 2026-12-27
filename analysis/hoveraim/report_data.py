"""The numbers behind report.html: an AnalysisResult turned into a JSON-ready dict, plus the plain-words answer
for each section. Pure Python; the page's script draws the charts from this."""
from __future__ import annotations

import math
import warnings
from functools import cached_property
from operator import attrgetter

import numpy as np

from .mapping import area_from_header, screen_to_osu, tablet_to_screen
from .metrics import HOVER_BUCKET, OFFSETS_MS

HOVER_LARGER_IS_CLOSER = True  # a larger hover value means the pen is closer to the tablet (31 = CTL-472's limit)
HOVER_UNKNOWN = 255
MAX_POINTS = 6000
KINDS = ("jump", "stream", "spaced_stream", "slider", "other")
CIRCLE_KINDS = ("jump", "stream", "spaced_stream")
MIN_CURVE_NOTES = 20
MIN_PROFILE_ROWS = 5
MIN_SPOT_JUMPS = 50     # jumps on each compared side (top/bottom row, left/right column) before a move is suggested
MIN_MOVE_MM = 0.5       # a smaller difference in reach between two sides isn't worth moving the area for
NOISE_SE = 3.0          # and the difference has to be this many standard errors, so it isn't just noise
MAX_MOVE_MM = 5.0       # one suggestion moves the area at most this far
SAME_AREA_MM = 0.5      # areas whose size and centre are this close count as one
MIN_PLACEMENT_PLAYS = 10  # plays on a placement before its aim is compared with another's
KIND_LABELS = {"jump": "jumps", "stream": "streams", "spaced_stream": "spaced streams", "slider": "after sliders",
               "other": "other"}


def rng() -> np.random.Generator:
    return np.random.default_rng(12345)


def _clean(obj):
    """numpy to Python, non-finite floats to None, tuples to lists: safe for json.dumps(allow_nan=False)."""
    if isinstance(obj, dict):
        return {str(k): _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        out = []
        for v in obj:  # plain floats and ints are most of what there is: no call for them
            t = type(v)
            if t is float:
                out.append(v if math.isfinite(v) else None)
            elif t is int:
                out.append(v)
            else:
                out.append(_clean(v))
        return out
    if isinstance(obj, np.ndarray):
        if obj.dtype.kind in "iub" or (obj.dtype.kind == "f" and np.isfinite(obj).all()):
            return obj.tolist()
        return _clean(obj.tolist())
    if isinstance(obj, (bool, np.bool_)):
        return bool(obj)
    if isinstance(obj, (int, np.integer)):
        return int(obj)
    if isinstance(obj, (float, np.floating)):
        v = float(obj)
        return v if np.isfinite(v) else None
    return obj


def _med(v) -> float:
    v = np.asarray(v, float)
    v = v[np.isfinite(v)]
    return float(np.median(v)) if len(v) else float("nan")


def _cap(rows: np.ndarray) -> np.ndarray:
    """At most MAX_POINTS rows, picked evenly at random with a fixed seed, in their original order."""
    if len(rows) <= MAX_POINTS:
        return rows
    keep = np.sort(rng().choice(len(rows), MAX_POINTS, replace=False))
    return rows[keep]


def _known_hover(h) -> np.ndarray:
    h = np.asarray(h, float)
    return np.where(h == HOVER_UNKNOWN, np.nan, h)


def _of(res, kind):
    return [m for m in res.movements if m.kind == kind]


class _Cols:
    """The movements' fields as arrays, made once (on first use) for a whole report."""

    def __init__(self, movements):
        self.movs = movements

    def _col(self, name: str) -> np.ndarray:
        return np.fromiter(map(attrgetter(name), self.movs), float, len(self.movs))

    @cached_property
    def kind(self) -> np.ndarray:
        return np.array(list(map(attrgetter("kind"), self.movs)), dtype=str)

    def is_kind(self, *kinds) -> np.ndarray:
        return np.isin(self.kind, kinds)

    @cached_property
    def along(self): return self._col("along")

    @cached_property
    def across(self): return self._col("across")

    @cached_property
    def distance(self): return self._col("distance_osupx")

    @cached_property
    def gap(self): return self._col("gap_ms")

    @cached_property
    def play(self): return self._col("play")

    @cached_property
    def radius(self): return self._col("radius_osupx")

    @cached_property
    def err_x(self): return self._col("err_osu_x")

    @cached_property
    def err_y(self): return self._col("err_osu_y")

    @cached_property
    def hover(self) -> np.ndarray:
        """Pen hover per movement, NaN where the tablet doesn't report it."""
        return _known_hover(self._col("hover"))

    @cached_property
    def landing(self) -> np.ndarray:
        return np.hypot(self.along, self.across)  # Movement.landing_osupx, for all of them


def _cols(res, cols=None) -> _Cols:
    return cols if cols is not None else _Cols(res.movements)


def summary(res, cols=None, share=None) -> dict:
    good = res.good_plays
    c = _cols(res, cols)
    jump, stream = c.is_kind("jump"), c.is_kind("stream")
    sh = res.shake or {}
    return {
        "plays": len(good), "hours": res.hours_logged,
        "tosu": sum(p.source == "tosu" for p in good), "failed": sum(p.failed for p in good),
        "flagged": sum(not p.sync.ok for p in res.plays), "skipped": len(res.skipped),
        "movements": len(res.movements),
        "jumps": int(jump.sum()),
        "jump_centre_osupx": _med(c.landing[jump]),
        "jump_along_osupx": _med(c.along[jump]),
        "pen_jump": _med(c.hover[jump]),
        "pen_stream": _med(c.hover[stream]),
        "touch_share": touch_share(res) if share is None else share,
        "shake_hold_mm": sh.get("hold", float("nan")), "shake_stream_mm": sh.get("stream", float("nan")),
    }


def _bands(x: np.ndarray, y: np.ndarray, bins: int = 10) -> list:
    if len(x) < bins:
        return []
    edges = np.quantile(x, np.linspace(0, 1, bins + 1))
    out = []
    for i, (a, b) in enumerate(zip(edges[:-1], edges[1:])):
        m = (x >= a) & ((x < b) if i < bins - 1 else (x <= b))
        if m.sum() >= 3:
            q1, med, q3 = np.percentile(y[m], [25, 50, 75])
            out.append([float(x[m].mean()), float(med), float(q1), float(q3), int(m.sum()), float(a), float(b)])
    return out


def aim(res, cols=None) -> dict:
    c = _cols(res, cols)
    jump = c.is_kind("jump")
    radius = _med(c.radius)
    if not jump.any():
        return {"points": [], "total": 0, "radius": radius, "bands": {"distance": [], "speed": []}}
    dist, gap = c.distance[jump], c.gap[jump]
    with np.errstate(divide="ignore", invalid="ignore"):
        speed = np.where(gap > 0, dist / gap * 1000.0, np.nan)
    rows = np.column_stack([dist, speed, c.along[jump], c.play[jump]])
    rows = rows[np.isfinite(rows[:, 0]) & np.isfinite(rows[:, 2])]
    pts = _cap(rows)
    pts = np.column_stack([np.round(pts[:, 0], 1), np.round(pts[:, 1], 0), np.round(pts[:, 2], 2), pts[:, 3]])
    fin = np.isfinite(rows[:, 1])
    return {"points": [[r[0], r[1], r[2], int(r[3])] for r in pts.tolist()], "total": len(rows), "radius": radius,
            "bands": {"distance": _bands(rows[:, 0], rows[:, 2]), "speed": _bands(rows[fin, 1], rows[fin, 2])}}


def circle(res, cols=None) -> dict:
    c = _cols(res, cols)
    out = {}
    for k in CIRCLE_KINDS:
        use = (c.kind == k) & np.isfinite(c.err_x) & np.isfinite(c.err_y) & np.isfinite(c.radius) & (c.radius > 0)
        r = c.radius[use]
        rows = np.column_stack([c.along[use] / r, c.across[use] / r, c.err_x[use] / r, c.err_y[use] / r])
        rows = rows[np.all(np.isfinite(rows), axis=1)]
        mean = rows.mean(axis=0) if len(rows) else np.full(4, np.nan)
        out[k] = {"points": np.round(_cap(rows), 3).tolist(), "total": len(rows),
                  "mean_along": [mean[0], mean[1]], "mean_screen": [mean[2], mean[3]]}
    return out


def sideways(res, cols=None) -> dict:
    from scipy.stats import gaussian_kde
    c = _cols(res, cols)
    radius = _med(c.radius)
    groups = {k: c.across[(c.kind == k) & np.isfinite(c.across)] for k in CIRCLE_KINDS}
    groups = {k: v for k, v in groups.items() if len(v) >= MIN_CURVE_NOTES}
    out: dict = {"radius": radius}
    if not groups:
        return out
    lim = max(float(np.percentile(np.abs(v), 97)) for v in groups.values())
    if np.isfinite(radius):
        lim = max(lim, 1.5 * radius)
    lim = max(lim, 1.0)
    xs = np.linspace(-lim, lim, 101)
    for k, v in groups.items():
        try:
            dens = gaussian_kde(v)(xs)
        except (np.linalg.LinAlgError, ValueError):  # every note at the same spot: no spread to draw
            continue
        q1, med, q3 = np.percentile(v, [25, 50, 75])
        out[k] = {"xs": np.round(xs, 2), "density": dens, "median": med, "q1": q1, "q3": q3, "n": len(v)}
    return out


def touch_share(res, windows: dict | None = None) -> float:
    """Share of raw pen samples with pressure > 0 while synced plays ran (0.0 when there are none)."""
    total = touched = 0
    for p in res.good_plays:
        raw = p.log.raw
        if not len(raw) or not p.beatmap.objects:
            continue
        inside = _in_window(p, windows)
        total += int(inside.sum()) if isinstance(inside, np.ndarray) else len(range(*inside.indices(len(raw))))
        touched += int(np.count_nonzero(raw["pressure"][inside] > 0))
    return touched / total if total else 0.0


def play_window(play) -> tuple[float, float]:
    """Wall-clock span from the play's first to its last object."""
    times = [o.time_ms for o in play.beatmap.objects]
    a, b = play.sync.wall_of_song([min(times), max(times)])
    return float(a), float(b)


def pen(res, cols=None, share=None) -> dict:
    c = _cols(res, cols)
    kinds = {}
    for k in KINDS:
        rows = res.hover_profiles.get(k)
        if rows is None:
            continue
        rows = _known_hover(rows)
        rows = rows[np.isfinite(rows).sum(axis=1) > 0] if rows.ndim == 2 else rows[:0]
        if len(rows) < MIN_PROFILE_ROWS:
            continue
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            q1, med, q3 = np.nanpercentile(rows, [25, 50, 75], axis=0)
            mean = np.nanmean(rows, axis=0)
        # the tablet reports whole steps, so the median sits on one step for long stretches; the mean shows the
        # drift between steps and is what the chart and the answer use
        kinds[k] = {"mean": np.round(mean, 3), "median": med, "q1": q1, "q3": q3, "n": len(rows)}
    hov = c.hover
    use = c.is_kind(*CIRCLE_KINDS) & np.isfinite(hov)
    bucket = hov[use].astype(np.int64) // HOVER_BUCKET * HOVER_BUCKET
    landing = c.landing[use]
    accuracy = []
    for lo in np.unique(bucket):
        v = landing[bucket == lo]
        if len(v) >= 10:
            q1, med, q3 = np.percentile(v, [25, 50, 75])
            accuracy.append([int(lo), int(lo) + HOVER_BUCKET - 1, med, q1, q3, len(v)])
    by_hover = (res.shake or {}).get("by_hover", {})
    shake_rows = [[int(b), v] for b, v in sorted(by_hover.items()) if int(b) < HOVER_UNKNOWN - 1]
    # the closest reading the tablet gave in any profile: its limit near the surface for anyone who gets that low
    known = [np.nanmax(r) for r in (_known_hover(v) for v in res.hover_profiles.values())
             if np.size(r) and np.isfinite(r).any()]
    seen = hov[np.isfinite(hov)]  # the extreme of these is the extreme of them all
    if len(seen):
        known.append(float(seen.max() if HOVER_LARGER_IS_CLOSER else seen.min()))
    limit = (max(known) if HOVER_LARGER_IS_CLOSER else min(known)) if known else None
    has_hover = bool(kinds) or bool(accuracy) or bool(len(seen))
    return {"has_hover": bool(has_hover), "larger_is_closer": HOVER_LARGER_IS_CLOSER, "limit": limit, "offsets": OFFSETS_MS,
            "kinds": kinds, "accuracy": accuracy, "shake": shake_rows,
            "touch_share": touch_share(res) if share is None else share}


def _in_window(play, memo: dict | None = None):
    """Where in the play's raw log the play ran: a slice (the log is in time order, so two searches find it) or,
    for a log that somehow isn't, a boolean mask. Either indexes raw. memo: one report's answers, by play."""
    if memo is not None and id(play) in memo:
        return memo[id(play)]
    lo, hi = play_window(play)
    t = np.ascontiguousarray(play.log.raw["t"])  # a field of the records is strided; searching it copies each time
    if len(t) < 2 or bool(np.all(t[1:] >= t[:-1])):
        a, b = int(np.searchsorted(t, lo, side="left")), int(np.searchsorted(t, hi, side="right"))
        found = slice(a, max(a, b))
    else:
        found = (t >= lo) & (t <= hi)
    if memo is not None:
        memo[id(play)] = found
    return found


def tablet(res, windows: dict | None = None) -> list:
    """One entry per tablet in the history (name and digitizer size), most recently used first: where the pen was
    during plays (1 mm cells, row 0 = digitizer y 0), every play area used on it, aim by spot on the main area and
    where that area should sit."""
    groups: dict[tuple, dict] = {}
    for pi, p in enumerate(res.good_plays):
        if not p.beatmap.objects:
            continue
        h = p.log.header
        try:
            w_mm, h_mm = float(h["DigitizerWidthMm"]), float(h["DigitizerHeightMm"])
            ux, uy = float(h["DigitizerMaxX"]) / w_mm, float(h["DigitizerMaxY"]) / h_mm
        except (KeyError, TypeError, ValueError, ZeroDivisionError):
            continue
        key = (str(h.get("TabletName") or "Tablet"), w_mm, h_mm)
        cols, rows = max(int(round(w_mm)), 1), max(int(round(h_mm)), 1)
        g = groups.setdefault(key, {"grid": None, "xy": [], "areas": {}, "last": -np.inf,
                                    "plays_of": {}, "pf_of": {}})
        raw = p.log.raw[_in_window(p, windows)]
        g["xy"].append((np.clip(raw["y"] / uy, 0, h_mm * (1 - 1e-9)), np.clip(raw["x"] / ux, 0, w_mm * (1 - 1e-9))))
        g["last"] = max(g["last"], play_window(p)[1])
        try:
            am = area_from_header(h)
        except (ValueError, KeyError, TypeError):
            continue
        ak = _same_area(g["areas"], (am.tablet_w_mm, am.tablet_h_mm, am.tablet_cx_mm, am.tablet_cy_mm,
                                     am.rotation_deg))
        g["areas"][ak] = g["areas"].get(ak, 0) + 1
        g["plays_of"].setdefault(ak, set()).add(pi)
        g["pf_of"][ak] = _playfield_in_area(am, p.sync.pf)
    for (_, w_mm, h_mm), g in groups.items():  # one count per tablet over all its plays (the counts add up exactly)
        y, x = (np.concatenate(v) for v in zip(*g.pop("xy")))
        g["grid"], _, _ = np.histogram2d(y, x, bins=[max(int(round(h_mm)), 1), max(int(round(w_mm)), 1)],
                                         range=[[0, h_mm], [0, w_mm]])
        g["grid"] = g["grid"].astype(np.int64)
    out = []
    ia = getattr(res, "ideal_area", None) or {}
    sized_area = None
    if ia.get("n") and ia.get("width_mm", 0) > 0 and ia.get("height_mm", 0) > 0:
        sized_area = (round(float(ia["width_mm"]), 1), round(float(ia["height_mm"]), 1))
    jumps_of: dict[int, list] = {}
    for m in res.movements:
        if m.kind == "jump":
            jumps_of.setdefault(m.play, []).append(m)
    for (name, w_mm, h_mm), g in sorted(groups.items(), key=lambda kv: -kv[1]["last"]):
        order = sorted(g["areas"].items(), key=lambda kv: -kv[1])
        areas = []
        for a, n in order:
            aim_mm = _mean_finite([m.along_mm for pi in g["plays_of"][a] for m in jumps_of.get(pi, [])])
            areas.append({"w": a[0], "h": a[1], "x": a[2], "y": a[3], "rotation": a[4], "plays": n, "aim_mm": aim_mm})
        for a in areas[1:]:
            a["label"] = area_label(a, areas[0])
        entry = {"name": name, "w_mm": w_mm, "h_mm": h_mm, "grid": g["grid"], "areas": areas}
        entry.update(_area_use(g["grid"], areas[0]) if areas else {"area_used": None, "hand_at": None})
        if areas:
            main = order[0][0]
            movs = [m for pi in g["plays_of"][main] for m in jumps_of.get(pi, [])]
            entry["spots"] = spot_errors(movs, areas[0])
            size = sized_area if not out and sized_area is not None else None  # the suggestion is for the tablet in use
            entry["placement"] = placement(entry["spots"], areas[0], w_mm, h_mm, size=size)
            entry["placement"]["check"] = placement_check(areas)
            entry["playfield_mm"] = g["pf_of"][main]
        out.append(entry)
    if out and out[0]["areas"]:
        # one suggested area on the tablet you play on now: the size from how far you go on jumps
        # (metrics.ideal_area), the centre from where you stop short (placement); always kept on the tablet
        t0 = out[0]
        main, pl = t0["areas"][0], t0.get("placement") or {}
        moved = bool(pl) and not pl.get("fine")
        if sized_area is not None or moved:
            w, h = sized_area if sized_area is not None else (main["w"], main["h"])
            x, y = (pl["x"], pl["y"]) if moved else keep_on_tablet(main["x"], main["y"], w, h, main["rotation"],
                                                                   t0["w_mm"], t0["h_mm"])
            t0["suggested"] = {"w": w, "h": h, "jumps": int(ia["n"]) if sized_area is not None else 0, "x": x, "y": y}
    return out


def _same_area(seen: dict, key: tuple) -> tuple:
    """An area already seen whose size and centre are each within SAME_AREA_MM (and the same turn), else key."""
    for k in seen:
        if k[4] == key[4] and all(abs(a - b) <= SAME_AREA_MM for a, b in zip(k[:4], key[:4])):
            return k
    return key


def area_label(a: dict, main: dict) -> str:
    """How another area differs from the main one, as you hold the tablet: "82.2 × 54.5 mm, 1.5 mm lower (26 plays)"."""
    th = np.deg2rad(main["rotation"])
    dx, dy = a["x"] - main["x"], a["y"] - main["y"]
    hx = float(np.cos(th) * dx + np.sin(th) * dy)  # the tablet's axes -> as held
    hy = float(-np.sin(th) * dx + np.cos(th) * dy)
    bits = [f"{a['w']:.1f} × {a['h']:.1f} mm"]
    if abs(hy) > SAME_AREA_MM:
        bits.append(f"{abs(hy):.1f} mm {'lower' if hy > 0 else 'higher'}")
    if abs(hx) > SAME_AREA_MM:
        bits.append(f"{abs(hx):.1f} mm to the {'right' if hx > 0 else 'left'}")
    if a["rotation"] != main["rotation"]:
        bits.append(f"turned {a['rotation']:.0f}°")
    return ", ".join(bits) + f" ({a['plays']} play{'s' if a['plays'] != 1 else ''})"


def _mean_finite(v) -> float:
    v = np.asarray(v, float)
    v = v[np.isfinite(v)]
    return float(np.mean(v)) if len(v) else float("nan")


def _playfield_in_area(am, pf) -> list:
    """Where the 512 x 384 playfield sits inside the play area: [left, top, right, bottom] in mm from the area's
    centre, along the area's own axes (as you hold the tablet, y down)."""
    kx, ky = am.tablet_w_mm / am.disp_w, am.tablet_h_mm / am.disp_h
    return [round((pf.x0 - am.disp_cx) * kx, 2), round((pf.y0 - am.disp_cy) * ky, 2),
            round((pf.x0 + 512 * pf.scale - am.disp_cx) * kx, 2), round((pf.y0 + 384 * pf.scale - am.disp_cy) * ky, 2)]


def spot_errors(movs, area: dict) -> list[list[dict]]:
    """The playfield cut into 3 x 3 spots by where each jump's circle was (row 0 = top). Per spot: the mean reach
    error in tablet mm (+ = overshoot, - = stopped short), its spread, the jump count, and where you land on
    average (osu!px on the screen axes, for the arrow). Only jumps played on an area of this size count."""
    cols = _Cols(list(movs))
    tx, ty, along = cols._col("target_x"), cols._col("target_y"), cols._col("along_mm")
    aw, ah = cols._col("area_w_mm"), cols._col("area_h_mm")
    err_x, err_y, play = cols.err_x, cols.err_y, cols.play
    use = (cols.kind == "jump") & np.isfinite(tx) & np.isfinite(ty) & np.isfinite(along)
    use &= ~(np.isfinite(aw) & (np.abs(aw - area["w"]) > SAME_AREA_MM))
    use &= ~(np.isfinite(ah) & (np.abs(ah - area["h"]) > SAME_AREA_MM))
    row = np.clip(np.where(use, ty / 384.0 * 3, 0.0).astype(np.int64), 0, 2)
    col = np.clip(np.where(use, tx / 512.0 * 3, 0.0).astype(np.int64), 0, 2)
    out = []
    for r in range(3):
        line = []
        for c in range(3):
            pick = use & (row == r) & (col == c)
            e = along[pick]
            land = [_mean_finite(err_x[pick]), _mean_finite(err_y[pick])]
            per_play: dict[int, list] = {}
            for pl, v in zip(play[pick].astype(np.int64).tolist(), e.tolist()):
                pp = per_play.setdefault(pl, [0, 0.0])
                pp[0] += 1
                pp[1] += v
            line.append({"err_mm": float(e.mean()) if len(e) else float("nan"),
                         "sd_mm": float(e.std()) if len(e) else float("nan"), "n": int(len(e)), "land": land,
                         "plays": per_play})
        out.append(line)
    return out


def _side(spots: list[dict]) -> tuple[int, float, float]:
    """(jumps, mean reach, squared standard error) of several spots together. Jumps of one play go together
    (same map, same day), so the standard error comes from how much the plays differ, not the single jumps;
    it is never smaller than the jumps' own. Infinite with fewer than two plays: one play can't show noise."""
    spots = [s for s in spots if s["n"]]
    n = sum(s["n"] for s in spots)
    if not n:
        return 0, float("nan"), float("inf")
    mean = sum(s["n"] * s["err_mm"] for s in spots) / n
    var = max(sum(s["n"] * (s["sd_mm"] ** 2 + s["err_mm"] ** 2) for s in spots) / n - mean ** 2, 0.0)
    plays: dict = {}
    for s in spots:
        for k, (cnt, tot) in (s.get("plays") or {}).items():
            pp = plays.setdefault(str(k), [0, 0.0])
            pp[0] += cnt
            pp[1] += tot
    k = len(plays)
    if k < 2:
        return n, float(mean), float("inf")
    cluster = k / (k - 1) * sum((tot - cnt * mean) ** 2 for cnt, tot in plays.values()) / n ** 2
    return n, float(mean), float(max(cluster, var / n))


def _side_difference(a: list[dict], b: list[dict]) -> float | None:
    """Mean reach on side a minus side b, when both have enough jumps and it is big and clear enough."""
    na, ma, sa = _side(a)
    nb, mb, sb = _side(b)
    if na < MIN_SPOT_JUMPS or nb < MIN_SPOT_JUMPS:
        return None
    diff = ma - mb
    se = float(np.sqrt(sa + sb))
    if abs(diff) < MIN_MOVE_MM or not abs(diff) >= NOISE_SE * se:
        return None
    return float(diff)


FINE = "Your area's placement looks fine."
MAPS_NOTE = ("Your maps can cause this too: if they put their hardest jumps on one side, that side looks worse. "
             "So take it as a hint and see how it feels.")


def _r1(v: float) -> float:
    return round(float(v), 1) + 0.0  # no -0.0


def _turn(rotation: float) -> tuple[float, float]:
    th = np.deg2rad(rotation)
    c, s = float(np.cos(th)), float(np.sin(th))
    return (0.0 if abs(c) < 1e-12 else c), (0.0 if abs(s) < 1e-12 else s)


def _halves(w: float, h: float, rotation: float) -> tuple[float, float]:
    """Half the width and height, on the tablet's own axes, of a w x h box turned by rotation."""
    c, s = _turn(rotation)
    return (abs(c) * w + abs(s) * h) / 2, (abs(s) * w + abs(c) * h) / 2


def keep_on_tablet(x: float, y: float, w: float, h: float, rotation: float, tablet_w_mm: float,
                   tablet_h_mm: float) -> tuple[float, float]:
    """The nearest centre that keeps a w x h box (turned by rotation) on the tablet; an axis the box is bigger
    than the tablet on stays as it is."""
    hx, hy = _halves(w, h, rotation)
    if tablet_w_mm >= 2 * hx:
        x = float(np.clip(x, hx, tablet_w_mm - hx))
    if tablet_h_mm >= 2 * hy:
        y = float(np.clip(y, hy, tablet_h_mm - hy))
    return x, y


def _step(centre: float, d: float, half: float, size: float) -> float:
    """centre moved by d but kept on the tablet, never moving against d (an area already past the edge stays)."""
    if size < 2 * half or d == 0:
        return centre
    if d > 0:
        return max(centre, min(centre + d, size - half))
    return min(centre, max(centre + d, half))


def placement(spots, area: dict, tablet_w_mm: float, tablet_h_mm: float, size: tuple | None = None) -> dict:
    """Where the area should sit, from reach that depends on where on the playfield the jump goes: stopping short
    more on the top row than the bottom one means the area sits too high, so it moves down by the difference
    (at most MAX_MOVE_MM). size: the (w, h) of the box that gets drawn (the suggested size; default the area's),
    which never leaves the tablet, and an area is never moved the other way. Moves are as you hold the tablet
    (+x right, +y down, along the area's turn); x, y are the new centre as OTD's X and Y.
    {"fine": True, "words"} when there's no clear reason."""
    rows = [spots[0], spots[2]]
    cols = [[spots[r][0] for r in range(3)], [spots[r][2] for r in range(3)]]
    v = _side_difference(*rows)   # top minus bottom
    h = _side_difference(*cols)   # left minus right
    mx = _r1(np.clip(-h, -MAX_MOVE_MM, MAX_MOVE_MM)) if h is not None else 0.0
    my = _r1(np.clip(-v, -MAX_MOVE_MM, MAX_MOVE_MM)) if v is not None else 0.0
    if mx == 0.0 and my == 0.0:
        return {"fine": True, "words": FINE}
    w, hh = size if size is not None else (area["w"], area["h"])
    c, s = _turn(area.get("rotation", 0.0))
    dx, dy = c * mx - s * my, s * mx + c * my  # as held -> the tablet's own axes
    hx, hy = _halves(w, hh, area.get("rotation", 0.0))
    ddx = _step(area["x"], dx, hx, tablet_w_mm) - area["x"]
    ddy = _step(area["y"], dy, hy, tablet_h_mm) - area["y"]
    ax, ay = _r1(c * ddx + s * ddy), _r1(-s * ddx + c * ddy)  # back to as held
    # a turned area can't step one way on one axis and back on the other: drop what goes against the request
    ax = ax if ax * mx > 0 else 0.0
    ay = ay if ay * my > 0 else 0.0
    ddx, ddy = c * ax - s * ay, s * ax + c * ay
    stuck = [name for want, got, name in ((my, ay, "down" if my > 0 else "up"), (mx, ax, "right" if mx > 0 else "left"))
             if want != 0.0 and got == 0.0]
    clamped = (ax, ay) != (mx, my)
    if ax == 0.0 and ay == 0.0:
        return {"fine": True, "words": FINE + f" It would move {' and '.join(stuck)}, but it's already against the "
                                              "tablet's edge."}
    edge = ""
    if stuck:
        edge = f" It can't go {' or '.join(stuck)}: it's already against the tablet's edge."
    elif clamped:
        edge = " That's as far as it goes before the tablet's edge."
    why = []
    if v is not None:
        side, other = ("top", "bottom") if v < 0 else ("bottom", "top")
        why.append(f"you stop short on the {side} row by {abs(v):.1f} mm more than on the {other}")
    if h is not None:
        side, other = ("left", "right") if h < 0 else ("right", "left")
        why.append(f"{'on' if why else 'you stop short on'} the {side} by {abs(h):.1f} mm more than on the {other}")
    moves = []
    if ay != 0.0:
        moves.append(f"{abs(ay):.1f} mm {'down' if ay > 0 else 'up'}")
    if ax != 0.0:
        moves.append(f"{abs(ax):.1f} mm {'right' if ax > 0 else 'left'}")
    x, y = float(area["x"] + ddx) + 0.0, float(area["y"] + ddy) + 0.0
    reason = ", and ".join(why)
    words = f"Move your area {' and '.join(moves)} (OTD: X {x:.1f}, Y {y:.1f}): {reason}.{edge}"
    return {"move_x_mm": ax, "move_y_mm": ay, "x": x, "y": y, "reason": reason, "words": words,
            "clamped": clamped, "note": MAPS_NOTE}


def placement_check(areas: list[dict]) -> str:
    """Mean jump reach on each placement with enough plays, when there are two or more of them; "" otherwise."""
    ok = [a for a in areas if a["plays"] >= MIN_PLACEMENT_PLAYS and np.isfinite(a.get("aim_mm", float("nan")))]
    if len(ok) < 2:
        return ""
    parts = [f"X {a['x']:.1f}, Y {a['y']:.1f} ({a['plays']} plays): {abs(a['aim_mm']):.1f} mm "
             f"{'short' if a['aim_mm'] < 0 else 'over'}" for a in ok]
    return "Aim per placement: " + "; ".join(parts) + "."


def _area_use(grid: np.ndarray, area: dict) -> dict:
    """Share of the area's 1 mm cells the pen visited, and the busiest third of the area (as the screen sees it)."""
    rows, cols = grid.shape
    yy, xx = np.mgrid[0:rows, 0:cols] + 0.5
    dx, dy = xx - area["x"], yy - area["y"]
    th = np.deg2rad(-area["rotation"])  # tablet_to_screen's turn: into the area's own (screen) axes
    u = np.cos(th) * dx - np.sin(th) * dy
    v = np.sin(th) * dx + np.cos(th) * dy
    inside = (np.abs(u) <= area["w"] / 2) & (np.abs(v) <= area["h"] / 2)
    if not inside.any() or grid[inside].sum() == 0:
        return {"area_used": None, "hand_at": None}
    used = float((grid[inside] > 0).sum() / inside.sum())
    c = grid[inside].astype(float)
    col3 = np.clip(((u[inside] / area["w"] + 0.5) * 3).astype(int), 0, 2)
    row3 = np.clip(((v[inside] / area["h"] + 0.5) * 3).astype(int), 0, 2)
    r = int(np.argmax([c[row3 == i].sum() for i in range(3)]))
    k = int(np.argmax([c[col3 == i].sum() for i in range(3)]))
    return {"area_used": used, "hand_at": [("top", "centre", "bottom")[r], ("left", "centre", "right")[k]]}


def playfield(res, windows: dict | None = None) -> dict:
    """Where the cursor (raw pen, through each play's sync) and the circles were on the 512 x 384 playfield."""
    seen, placed = [], []
    rng_ = [[0, 384], [0, 512]]
    for p in res.good_plays:
        if not p.beatmap.objects:
            continue
        try:
            am = area_from_header(p.log.header)
        except (ValueError, KeyError, TypeError):
            continue
        raw = p.log.raw[_in_window(p, windows)]
        osu = screen_to_osu(p.sync.pf, tablet_to_screen(am, np.column_stack([raw["x"], raw["y"]])))
        seen.append(osu)
        placed.append(np.array([[o.x, o.y] for o in p.beatmap.objects], float))

    def grid(points) -> np.ndarray:  # one count over every play's points: the same as adding up one count per play
        xy = np.concatenate(points) if points else np.zeros((0, 2))
        return np.histogram2d(xy[:, 1], xy[:, 0], bins=[48, 64], range=rng_)[0].astype(np.int64)
    return {"cursor": grid(seen), "circles": grid(placed)}


# ---- answer sentences -------------------------------------------------------------------------------------------

def _n(v: float) -> int:
    return int(round(abs(v)))


def _aim_answer(d: dict) -> str:
    s, bands = d["summary"], d["aim"]["bands"]["distance"]
    if not d["aim"]["total"] or s["jump_along_osupx"] is None:
        return "No jumps measured yet."
    a = s["jump_along_osupx"]
    if abs(a) < 2:
        return "You land on target on average."
    out = f"You {'overshoot' if a > 0 else 'fall short'} by about {_n(a)} osu!px on jumps."
    third = len(bands) // 3
    if third:
        first = np.mean([b[1] for b in bands[:third]])
        last = np.mean([b[1] for b in bands[-third:]])
        # further out in the same direction as the overall miss (long jumps that flip to overshoot don't count)
        if np.sign(last) == np.sign(a) and abs(last) - abs(first) >= 2:
            out += " It grows on long jumps."
    return out


def _circle_answer(d: dict) -> str:
    j = d["circle"].get("jump", {})
    if not j.get("total"):
        return "No jumps measured yet."
    a, c = j["mean_along"]
    parts = []
    if a < -0.05:
        parts.append("short")
    elif a > 0.05:
        parts.append("past the centre")
    if abs(c) > 0.05:
        parts.append(f"to the {'right' if c > 0 else 'left'} of your path")
    if not parts:
        return "Your hits centre on the circle."
    size = "slightly " if max(abs(a), abs(c)) < 0.35 else ""
    return f"On jumps you hit {size}{' and '.join(parts)}."


def _sideways_answer(d: dict) -> str:
    s = {k: v for k, v in d["sideways"].items() if k != "radius"}
    if not s:
        return "No streams measured yet."
    subj = next(k for k in ("stream", "spaced_stream", "jump") if k in s)
    w = s[subj]
    out = f"{KIND_LABELS[subj].capitalize()} wander about {_n((w['q3'] - w['q1']) / 2)} osu!px to either side of the path"
    widest = max(s, key=lambda k: s[k]["q3"] - s[k]["q1"])
    out += f"; {KIND_LABELS[widest]} the most." if widest != subj and len(s) > 1 else "."
    if abs(w["median"]) >= 1:
        out += f" On average they lean {_n(w['median'])} osu!px to the {'right' if w['median'] > 0 else 'left'}."
    return out


def profile_change(p: dict, offsets) -> float | None:
    """Extreme change of the mean hover value from 100 ms before the hit to the hit, against its level
    120+ ms before (raw tablet steps; sign as the tablet reports it)."""
    med = np.array([np.nan if v is None else v for v in p.get("mean", p["median"])], float)
    off = np.asarray(offsets, float)
    base = _med(med[off <= -120])
    win = med[(off >= -100) & (off <= 0)]
    win = win[np.isfinite(win)]
    if not np.isfinite(base) or not len(win):
        return None
    dev = win - base
    return float(dev[np.argmax(np.abs(dev))])


def _pen_phrase(change: float, first: bool) -> str:
    closer = change > 0 if HOVER_LARGER_IS_CLOSER else change < 0
    if abs(change) < 1:
        return "keep it at the same height" if not first else "keep the pen at the same height up to the hit"
    n = _n(change)
    steps = f"about {n} step{'s' if n != 1 else ''}"
    verb = "lower" if closer else "lift"
    return f"{verb} the pen {steps} just before the hit" if first else f"{verb} it {steps}"


def _pen_answer(d: dict) -> str:
    p = d["pen"]
    if not p["has_hover"]:
        return "Your tablet does not report pen height."
    bits = []
    for k, label in (("jump", "on jumps"), ("stream", "in streams")):
        if k in p["kinds"]:
            ch = profile_change(p["kinds"][k], p["offsets"])
            if ch is not None:
                bits.append(f"{label} you {_pen_phrase(ch, not bits)}")
    if not bits:
        return "Not enough pen height data around notes yet."
    s = "; ".join(bits) + "."
    return s[0].upper() + s[1:]


def _tablet_answer(d: dict) -> str:
    t = d["tablet"][0] if d["tablet"] else None
    if t is None or t.get("area_used") is None:
        return "No tablet data yet."
    r, c = t["hand_at"]
    where = "centre" if r == c == "centre" else f"{r}-{c}" if "centre" not in (r, c) else \
        (r if c == "centre" else c) if r != c else r
    s = f"You use about {round(100 * t['area_used'])}% of your play area; your hand sits most near the {where}."
    sg = t.get("suggested")
    if sg and sg.get("jumps") and t["areas"]:
        a = t["areas"][0]
        s += (f" Your jumps suggest an area of {sg['w']:.1f} × {sg['h']:.1f} mm"
              f" (you play on {a['w']:.1f} × {a['h']:.1f} mm).")
    pl = t.get("placement") or {}
    if pl and not pl.get("fine"):
        s += " " + pl["words"]
    return s


def answers(data: dict) -> dict[str, str]:
    return {"aim": _aim_answer(data), "circle": _circle_answer(data), "sideways": _sideways_answer(data),
            "pen": _pen_answer(data), "tablet": _tablet_answer(data)}


def build(res) -> dict:
    windows = {}  # where each play sits in its log, found once
    cols, share = _Cols(res.movements), touch_share(res, windows)  # made once, used by several sections
    data = _clean({"summary": summary(res, cols, share), "aim": aim(res, cols), "circle": circle(res, cols),
                   "sideways": sideways(res, cols), "pen": pen(res, cols, share), "tablet": tablet(res, windows),
                   "playfield": playfield(res, windows),
                   "maps": [p.name for p in res.good_plays]})
    data["answers"] = answers(data)
    return data
