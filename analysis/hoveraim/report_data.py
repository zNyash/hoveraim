"""The numbers behind report.html: an AnalysisResult turned into a JSON-ready dict, plus the plain-words answer
for each section. Pure Python; the page's script draws the charts from this."""
from __future__ import annotations

import warnings
from functools import cached_property

import numpy as np

from .mapping import area_from_header, screen_to_osu
from .metrics import HOVER_BUCKET, OFFSETS_MS, MovementTable, as_table
from .pen import pen_of
from .numeric import finite_mean, finite_median, json_safe
from .placement import (FINE, MAPS_NOTE, MAX_MOVE_MM, MIN_MOVE_MM, MIN_PLACEMENT_PLAYS, MIN_SPOT_JUMPS,  # noqa: F401
                        NOISE_SE, SAME_AREA_MM, _halves, _playfield_in_area, _r1, _same_area, _side, _side_difference,
                        _step, _turn, area_label, keep_on_tablet, placement, placement_check, spot_errors)

HOVER_LARGER_IS_CLOSER = True  # a larger hover value means the pen is closer to the tablet (31 = CTL-472's limit)
HOVER_UNKNOWN = 255
MAX_POINTS = 6000
KINDS = ("jump", "stream", "spaced_stream", "slider", "other")
CIRCLE_KINDS = ("jump", "stream", "spaced_stream")
MIN_CURVE_NOTES = 20
MIN_PROFILE_ROWS = 5
KIND_LABELS = {"jump": "jumps", "stream": "streams", "spaced_stream": "spaced streams", "slider": "after sliders",
               "other": "other"}


def rng() -> np.random.Generator:
    return np.random.default_rng(12345)


_clean = json_safe


_med = finite_median
_mean_finite = finite_mean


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
        self.movs = as_table(movements)

    def _col(self, name: str) -> np.ndarray:
        return np.asarray(getattr(self.movs, name), dtype=float)

    @cached_property
    def kind(self) -> np.ndarray:
        return self.movs.kind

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
    found = pen_of(play.log).window(lo, hi)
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
    all_jumps = as_table(res.movements).of_kind("jump")
    by_play = np.argsort(all_jumps.play, kind="stable")  # each play's jumps together, in their original order
    sorted_play = all_jumps.play[by_play]
    jumps_of: dict[int, MovementTable] = {}
    for pi in np.unique(sorted_play).tolist():
        lo, hi = np.searchsorted(sorted_play, [pi, pi + 1], side="left")
        jumps_of[pi] = all_jumps[by_play[lo:hi]]
    for (name, w_mm, h_mm), g in sorted(groups.items(), key=lambda kv: -kv[1]["last"]):
        order = sorted(g["areas"].items(), key=lambda kv: -kv[1])
        areas = []
        for a, n in order:
            aim_mm = _mean_finite(np.concatenate([jumps_of[pi].along_mm for pi in g["plays_of"][a] if pi in jumps_of]
                                                 or [np.zeros(0)]))
            areas.append({"w": a[0], "h": a[1], "x": a[2], "y": a[3], "rotation": a[4], "plays": n, "aim_mm": aim_mm})
        for a in areas[1:]:
            a["label"] = area_label(a, areas[0])
        entry = {"name": name, "w_mm": w_mm, "h_mm": h_mm, "grid": g["grid"], "areas": areas}
        entry.update(_area_use(g["grid"], areas[0]) if areas else {"area_used": None, "hand_at": None})
        if areas:
            main = order[0][0]
            movs = MovementTable.concat(jumps_of[pi] for pi in g["plays_of"][main] if pi in jumps_of)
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
            screen = pen_of(p.log).screen
        except (ValueError, KeyError, TypeError):
            continue
        osu = screen_to_osu(p.sync.pf, screen[_in_window(p, windows)])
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
