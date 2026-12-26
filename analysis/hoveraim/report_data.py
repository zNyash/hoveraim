"""The numbers behind report.html: an AnalysisResult turned into a JSON-ready dict, plus the plain-words answer
for each section. Pure Python; the page's script draws the charts from this."""
from __future__ import annotations

import warnings

import numpy as np

from .metrics import HOVER_BUCKET, OFFSETS_MS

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


def _clean(obj):
    """numpy to Python, non-finite floats to None, tuples to lists: safe for json.dumps(allow_nan=False)."""
    if isinstance(obj, dict):
        return {str(k): _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    if isinstance(obj, np.ndarray):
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


def summary(res) -> dict:
    good = res.good_plays
    jumps = _of(res, "jump")
    streams = _of(res, "stream")
    sh = res.shake or {}
    return {
        "plays": len(good), "hours": res.hours_logged,
        "tosu": sum(p.source == "tosu" for p in good), "failed": sum(p.failed for p in good),
        "flagged": sum(not p.sync.ok for p in res.plays), "skipped": len(res.skipped),
        "movements": len(res.movements),
        "jumps": len(jumps),
        "jump_centre_osupx": _med([m.landing_osupx for m in jumps]),
        "jump_along_osupx": _med([m.along for m in jumps]),
        "pen_jump": _med(_known_hover([m.hover for m in jumps])),
        "pen_stream": _med(_known_hover([m.hover for m in streams])),
        "touch_share": touch_share(res),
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


def aim(res) -> dict:
    jumps = _of(res, "jump")
    radius = _med([m.radius_osupx for m in res.movements])
    if not jumps:
        return {"points": [], "total": 0, "radius": radius, "bands": {"distance": [], "speed": []}}
    rows = np.array([[m.distance_osupx, m.distance_osupx / m.gap_ms * 1000.0 if m.gap_ms > 0 else np.nan,
                      m.along, m.play] for m in jumps], float)
    rows = rows[np.isfinite(rows[:, 0]) & np.isfinite(rows[:, 2])]
    pts = _cap(rows)
    pts = np.column_stack([np.round(pts[:, 0], 1), np.round(pts[:, 1], 0), np.round(pts[:, 2], 2), pts[:, 3]])
    fin = np.isfinite(rows[:, 1])
    return {"points": [[r[0], r[1], r[2], int(r[3])] for r in pts.tolist()], "total": len(rows), "radius": radius,
            "bands": {"distance": _bands(rows[:, 0], rows[:, 2]), "speed": _bands(rows[fin, 1], rows[fin, 2])}}


def circle(res) -> dict:
    out = {}
    for k in CIRCLE_KINDS:
        rows = np.array([[m.along / m.radius_osupx, m.across / m.radius_osupx, m.err_osu_x / m.radius_osupx,
                          m.err_osu_y / m.radius_osupx] for m in _of(res, k)
                         if np.isfinite(m.err_osu_x) and np.isfinite(m.err_osu_y)
                         and np.isfinite(m.radius_osupx) and m.radius_osupx > 0], float).reshape(-1, 4)
        rows = rows[np.all(np.isfinite(rows), axis=1)]
        mean = rows.mean(axis=0) if len(rows) else np.full(4, np.nan)
        out[k] = {"points": np.round(_cap(rows), 3).tolist(), "total": len(rows),
                  "mean_along": [mean[0], mean[1]], "mean_screen": [mean[2], mean[3]]}
    return out


def sideways(res) -> dict:
    from scipy.stats import gaussian_kde
    radius = _med([m.radius_osupx for m in res.movements])
    groups = {k: np.array([m.across for m in _of(res, k) if np.isfinite(m.across)], float) for k in CIRCLE_KINDS}
    groups = {k: v for k, v in groups.items() if len(v) >= MIN_CURVE_NOTES}
    out: dict = {"radius": radius}
    if not groups:
        return out
    lim = max(float(np.percentile(np.abs(v), 99)) for v in groups.values())
    if np.isfinite(radius):
        lim = max(lim, 3 * radius)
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


def touch_share(res) -> float:
    """Share of raw pen samples with pressure > 0 while synced plays ran (0.0 when there are none)."""
    total = touched = 0
    for p in res.good_plays:
        raw = p.log.raw
        if not len(raw) or not p.beatmap.objects:
            continue
        lo, hi = play_window(p)
        inside = (raw["t"] >= lo) & (raw["t"] <= hi)
        total += int(inside.sum())
        touched += int((inside & (raw["pressure"] > 0)).sum())
    return touched / total if total else 0.0


def play_window(play) -> tuple[float, float]:
    """Wall-clock span from the play's first to its last object."""
    times = [o.time_ms for o in play.beatmap.objects]
    a, b = play.sync.wall_of_song([min(times), max(times)])
    return float(a), float(b)


def pen(res) -> dict:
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
        kinds[k] = {"median": med, "q1": q1, "q3": q3, "n": len(rows)}
    groups: dict[int, list[float]] = {}
    for m in res.movements:
        h = float(_known_hover([m.hover])[0])
        if m.kind in CIRCLE_KINDS and np.isfinite(h):
            groups.setdefault(int(h) // HOVER_BUCKET * HOVER_BUCKET, []).append(m.landing_osupx)
    accuracy = []
    for lo, v in sorted(groups.items()):
        if len(v) >= 10:
            q1, med, q3 = np.percentile(v, [25, 50, 75])
            accuracy.append([lo, lo + HOVER_BUCKET - 1, med, q1, q3, len(v)])
    by_hover = (res.shake or {}).get("by_hover", {})
    shake_rows = [[int(b), v] for b, v in sorted(by_hover.items()) if int(b) < HOVER_UNKNOWN - 1]
    has_hover = bool(kinds) or bool(accuracy) or any(
        np.isfinite(_known_hover([m.hover])[0]) for m in res.movements)
    return {"has_hover": bool(has_hover), "larger_is_closer": HOVER_LARGER_IS_CLOSER, "offsets": OFFSETS_MS,
            "kinds": kinds, "accuracy": accuracy, "shake": shake_rows, "touch_share": touch_share(res)}


def tablet(res) -> list:
    return []


def playfield(res) -> dict:
    return {}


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
        if abs(last) - abs(first) >= 2:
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
    subj = next(k for k in CIRCLE_KINDS if k in s)
    w = s[subj]
    out = f"{KIND_LABELS[subj].capitalize()} wander about {_n((w['q3'] - w['q1']) / 2)} osu!px to either side of the path"
    widest = max(s, key=lambda k: s[k]["q3"] - s[k]["q1"])
    out += f"; {KIND_LABELS[widest]} the most." if widest != subj and len(s) > 1 else "."
    if abs(w["median"]) >= 1:
        out += f" On average they lean {_n(w['median'])} osu!px to the {'right' if w['median'] > 0 else 'left'}."
    return out


def profile_change(p: dict, offsets) -> float | None:
    """Extreme change of the median hover value from 100 ms before the hit to the hit, against its level
    120+ ms before (raw tablet steps; sign as the tablet reports it)."""
    med = np.array([np.nan if v is None else v for v in p["median"]], float)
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
    return "No tablet data yet."


def answers(data: dict) -> dict[str, str]:
    return {"aim": _aim_answer(data), "circle": _circle_answer(data), "sideways": _sideways_answer(data),
            "pen": _pen_answer(data), "tablet": _tablet_answer(data)}


def build(res) -> dict:
    data = _clean({"summary": summary(res), "aim": aim(res), "circle": circle(res), "sideways": sideways(res),
                   "pen": pen(res), "tablet": tablet(res), "playfield": playfield(res),
                   "maps": [p.name for p in res.good_plays]})
    data["answers"] = answers(data)
    return data
