"""Where the play area should sit: aim by spot on the playfield, and how far to move the area."""
from __future__ import annotations

from operator import attrgetter

import numpy as np

from .numeric import finite_mean

MIN_SPOT_JUMPS = 50     # jumps on each compared side (top/bottom row, left/right column) before a move is suggested
MIN_MOVE_MM = 0.5       # a smaller difference in reach between two sides isn't worth moving the area for
NOISE_SE = 3.0          # and the difference has to be this many standard errors, so it isn't just noise
MAX_MOVE_MM = 5.0       # one suggestion moves the area at most this far
SAME_AREA_MM = 0.5      # areas whose size and centre are this close count as one
MIN_PLACEMENT_PLAYS = 10  # plays on a placement before its aim is compared with another's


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


_mean_finite = finite_mean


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
    movs = list(movs)

    def col(name: str) -> np.ndarray:
        return np.fromiter(map(attrgetter(name), movs), float, len(movs))

    tx, ty, along = col("target_x"), col("target_y"), col("along_mm")
    aw, ah = col("area_w_mm"), col("area_h_mm")
    err_x, err_y, play = col("err_osu_x"), col("err_osu_y"), col("play")
    kind = np.array(list(map(attrgetter("kind"), movs)), dtype=str)
    use = (kind == "jump") & np.isfinite(tx) & np.isfinite(ty) & np.isfinite(along)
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
