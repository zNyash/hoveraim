"""Self-contained HTML report (charts inlined as PNG)."""
from __future__ import annotations

import base64
import html
import io
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

from .analyze import AnalysisResult  # noqa: E402

CSS = """body{font:15px/1.5 system-ui,sans-serif;max-width:980px;margin:2rem auto;padding:0 1rem;color:#1d1d1f}
h1{font-size:1.6rem}h2{margin-top:2.2rem;border-bottom:1px solid #ddd;padding-bottom:.2rem}
table{border-collapse:collapse}td,th{padding:.25rem .8rem;border-bottom:1px solid #eee;text-align:left}
img{max-width:100%}.note{color:#666}"""


def _png(fig) -> str:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=110, bbox_inches="tight")
    plt.close(fig)
    return f'<img src="data:image/png;base64,{base64.b64encode(buf.getvalue()).decode()}">'


def _binned(ax, x, y, bins=10, label=None):
    x, y = np.asarray(x), np.asarray(y)
    ax.scatter(x, y, s=4, alpha=0.25)
    if len(x) >= bins:
        edges = np.quantile(x, np.linspace(0, 1, bins + 1))
        mids, meds = [], []
        for a, b in zip(edges[:-1], edges[1:]):
            m = (x >= a) & (x <= b)
            if m.sum() >= 3:
                mids.append(x[m].mean())
                meds.append(np.median(y[m]))
        ax.plot(mids, meds, "-o", color="C3", label=label or "median")
    ax.axhline(0, color="#888", lw=0.8)


def _aim_charts(res: AnalysisResult) -> str:
    jumps = [m for m in res.movements if m.kind == "jump"]
    if not jumps:
        return "<p class=note>No jumps measured yet.</p>"
    fig, axes = plt.subplots(1, 3, figsize=(15, 4))
    _binned(axes[0], [m.distance_osupx for m in jumps], [m.along for m in jumps])
    axes[0].set(title="Jumps: over(+)/under(−)aim vs distance", xlabel="distance (osu!px)", ylabel="along error (osu!px)")
    _binned(axes[1], [m.distance_mm_x for m in jumps], [m.err_x_mm for m in jumps])
    axes[1].set(title="Screen X axis", xlabel="hand distance x (mm)", ylabel="overaim x (mm)")
    _binned(axes[2], [m.distance_mm_y for m in jumps], [m.err_y_mm for m in jumps])
    axes[2].set(title="Screen Y axis", xlabel="hand distance y (mm)", ylabel="overaim y (mm)")
    out = _png(fig)
    fig, ax = plt.subplots(figsize=(7, 4))
    _binned(ax, [m.distance_osupx / m.gap_ms * 1000 for m in jumps], [m.along for m in jumps])
    ax.set(title="Over/underaim vs jump speed", xlabel="speed (osu!px/s)", ylabel="along error (osu!px)")
    return out + _png(fig)


def _stream_chart(res: AnalysisResult) -> str:
    groups = {k: [m.across for m in res.movements if m.kind == k] for k in ("stream", "spaced_stream", "jump")}
    groups = {k: v for k, v in groups.items() if v}
    if not groups:
        return "<p class=note>No streams measured yet.</p>"
    fig, ax = plt.subplots(figsize=(7, 4))
    ax.boxplot(list(groups.values()), tick_labels=list(groups.keys()), showfliers=False)
    ax.set(title="Sideways error at each note", ylabel="across error (osu!px)")
    rows = "".join(f"<tr><td>{k}</td><td>{len(v)}</td><td>{np.std(v):.2f}</td><td>{np.mean(v):+.2f}</td></tr>"
                   for k, v in groups.items())
    return _png(fig) + f"<table><tr><th>kind</th><th>notes</th><th>sideways spread (osu!px)</th>" \
                       f"<th>mean</th></tr>{rows}</table>"


KIND_LABELS = {"jump": "jumps", "stream": "streams", "spaced_stream": "spaced streams", "slider": "after sliders",
               "other": "other"}


def _hover_section(res: AnalysisResult) -> str:
    from .metrics import HOVER_BUCKET, OFFSETS_MS
    if not res.hover_profiles:
        return "<p class=note>No hover distance data yet (or the tablet does not report it).</p>"
    fig, ax = plt.subplots(figsize=(8, 4.2))
    for k in ("jump", "stream", "spaced_stream", "slider", "other"):
        rows = res.hover_profiles.get(k)
        if rows is None or len(rows) < 5:
            continue
        med = np.nanmedian(rows, axis=0)
        ax.plot(OFFSETS_MS, med, "-o", ms=3, label=f"{KIND_LABELS[k]} ({len(rows)})")
        if k == "jump":
            ax.fill_between(OFFSETS_MS, np.nanpercentile(rows, 25, axis=0), np.nanpercentile(rows, 75, axis=0),
                            alpha=0.15)
    ax.axvline(0, color="#888", lw=0.8)
    ax.set(title="Hover distance around notes (median; band = middle half of jumps)",
           xlabel="ms from the note's hit time", ylabel="hover distance (tablet units)")
    ax.legend()
    out = _png(fig)
    groups: dict[int, list[float]] = {}
    for m in res.movements:
        if m.kind in ("jump", "stream", "spaced_stream") and np.isfinite(m.hover):
            groups.setdefault(int(m.hover) // HOVER_BUCKET * HOVER_BUCKET, []).append(m.landing_osupx)
    groups = {k: v for k, v in sorted(groups.items()) if len(v) >= 10}
    if groups:
        fig, ax = plt.subplots(figsize=(8, 4))
        ax.boxplot(list(groups.values()), tick_labels=[f"{k}–{k + HOVER_BUCKET - 1}" for k in groups], showfliers=False)
        ax.set(title="Distance from circle centre at the hit, by hover distance at that moment",
               xlabel="hover distance at the hit", ylabel="landing distance (osu!px)")
        out += _png(fig)
    return out + ("<p class=note>A dip at 0 ms means you get closer to the pad (or touch it) as you hit. "
                  "Lower boxes on the right chart mean that distance is where you aim best.</p>")


def _fmt(v: float, unit="mm") -> str:
    return "–" if v is None or not np.isfinite(v) else f"{v:.3f} {unit}"


def report_html(res: AnalysisResult, extra_sections: str = "") -> str:
    good, flagged = res.good_plays, [p for p in res.plays if not p.sync.ok]
    sh, ia = res.shake, res.ideal_area
    hover = "".join(f"<tr><td>{k}–{k + 1}</td><td>{_fmt(v)}</td></tr>" for k, v in sh.get("by_hover", {}).items()) \
        or "<tr><td colspan=2 class=note>Tablet does not report hover height.</td></tr>"
    flagged_rows = "".join(f"<li>{html.escape(p.name)}: sync residual {p.sync.residual_osupx:.1f} osu!px</li>"
                           for p in flagged)
    skipped = "".join(f"<li>{html.escape(s)}</li>" for s in res.skipped) or "<li>none</li>"
    played_on = ", ".join(f"{a['width_mm']:.1f} × {a['height_mm']:.1f} mm ({a['n']} jumps)"
                          for a in (ia or {}).get("areas", []))
    area = (f"<p>Fitted from {ia['n']} jumps. Overaim factor X {ia['k_x']:+.3f}, Y {ia['k_y']:+.3f}.</p>"
            + (f"<p>Played on: {played_on}. Each jump is measured against its own area.</p>"
               if len(ia.get("areas", [])) > 1 else "")
            + f"<p>Suggested area: <b>{ia['width_mm']:.1f} × {ia['height_mm']:.1f} mm</b>.</p>") if ia else \
        "<p class=note>No data yet.</p>"
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>HoverAim report</title>
<style>{CSS}</style></head><body>
<h1>HoverAim report</h1>
<h2>Summary</h2>
<table><tr><td>Hours logged</td><td>{res.hours_logged:.2f}</td></tr>
<tr><td>Plays used</td><td>{len(good)} ({sum(p.source == "tosu" for p in good)} from tosu, {sum(p.failed for p in good)} failed)</td></tr>
<tr><td>Plays flagged (bad sync, left out)</td><td>{len(flagged)}</td></tr>
<tr><td>Replays skipped</td><td>{len(res.skipped)}</td></tr>
<tr><td>Movements measured</td><td>{len(res.movements)}</td></tr></table>
{f"<ul>{flagged_rows}</ul>" if flagged_rows else ""}
<h2>Over/underaim</h2>{_aim_charts(res)}
<h2>Stream stability</h2>{_stream_chart(res)}
<h2>Shake</h2>
<table><tr><td>Hovering on circles</td><td>{_fmt(sh.get("hold"))}</td></tr>
<tr><td>During streams</td><td>{_fmt(sh.get("stream"))}</td></tr></table>
<h3>By hover height</h3><table>{hover}</table>
<h2>Hover distance around notes</h2>{_hover_section(res)}
<h2>Ideal area (for information only)</h2>{area}
{extra_sections}
<h2>Skipped</h2><ul>{skipped}</ul>
</body></html>"""


def write_report(res: AnalysisResult, out_path: Path, extra_sections: str = "") -> Path:
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(report_html(res, extra_sections), encoding="utf-8")
    return out_path


SLIDERS = [("ShakeSmoothingHz", "Shake smoothing (Hz)"), ("SpeedRelease", "Speed release"),
           ("BrakingWeight", "Braking weight"), ("StreamSteadiness", "Stream steadiness")]
METRICS = [("jitter_hold_mm", "Shake left on circles (mm)"), ("jitter_stream_mm", "Sideways shake left in streams (mm)"),
           ("stream_wobble_mm", "Fast sideways wobble in streams (mm)"), ("stream_shape_mm", "Stream notes rounded off (mm)"),
           ("lag_fast_ms", "Added lag, fast moves (ms)"), ("lag_slow_ms", "Added lag, slow moves (ms)"),
           ("lag_decel_ms", "Added lag as jumps slow down (ms)"),
           ("lag_start_ms", "Added lag as jumps start (ms)"),
           ("stop_error_osupx", "Stop distance from circle centre (osu!px)"),
           ("jump_overshoot_mm", "Landing overshoot past where you stop (mm, shown only)")]


PRESET_NOTE = {"responsive": "least lag", "balanced": "middle", "stable": "steadiest, most lag"}


def _fmt(v) -> str:
    return "–" if v is None or (isinstance(v, float) and not np.isfinite(v)) else f"{v:.3f}"


def _habit_chart(habit_curve: list[dict], counts: list[int]) -> str:
    """Multiplier vs hand travel, each point labelled with the number of jumps it was measured on."""
    x = [p["TravelMm"] for p in habit_curve]
    y = [p["Multiplier"] for p in habit_curve]
    fig, ax = plt.subplots(figsize=(7, 3.6))
    ax.axhline(1.0, color="#888", lw=0.8)
    ax.plot(x, y, "-o", color="C3")
    for xi, yi, n in zip(x, y, counts):
        ax.annotate(f"{n} jumps", (xi, yi), textcoords="offset points", xytext=(0, 8), ha="center", fontsize=8)
    ax.set(title="Habit curve: braking multiplier by hand travel", xlabel="hand travel (mm)",
           ylabel="braking multiplier", ylim=(-0.1, 2.2))
    return _png(fig)


def _timings_table(timings: list[dict] | None) -> str:
    if not timings:
        return ""
    rows = "".join(f"<tr><td>{html.escape(r['phase'])}</td><td>{r['seconds']:.1f}</td><td>{r['sim_sets']}</td>"
                   f"<td>{r['plays']}</td></tr>" for r in timings)
    total = sum(r["seconds"] for r in timings)
    return (f"<h3>Time per phase</h3><table><tr><th>Phase</th><th>Time (s)</th><th>sim sets</th><th>Plays</th></tr>"
            f"{rows}<tr><td><b>total</b></td><td><b>{total:.1f}</b></td><td></td><td></td></tr></table>")


def presets_section(base: dict, presets: dict, habit_curve: list[dict], params_path,
                    habit_counts: list[int] | None = None, timings: list[dict] | None = None) -> str:
    """Three presets side by side: slider values to type into OTD, and what each measured on these plays."""
    names = list(presets)
    head = "".join(f"<th>{html.escape(n)}<br><small>{PRESET_NOTE.get(n, '')}</small></th>" for n in names)

    def row(label, key, src):
        cells = []
        for n in names:
            params, metrics = presets[n]
            if params is None:
                cells.append("<td>no setting met this budget</td>")
            else:
                cells.append(f"<td><b>{_fmt((params if src == 'p' else metrics).get(key))}</b></td>")
        return f"<tr><td>{label}</td>{''.join(cells)}</tr>"

    sl = "".join(row(label, k, "p") for k, label in SLIDERS)
    mt = "".join(row(label, k, "m") for k, label in METRICS)
    curve = ", ".join(f"{p['TravelMm']:.0f} mm → ×{p['Multiplier']:.2f}" for p in habit_curve)
    if habit_counts:
        curve = ", ".join(f"{p['TravelMm']:.0f} mm → ×{p['Multiplier']:.2f} ({n} jumps)"
                          for p, n in zip(habit_curve, habit_counts))
        chart = _habit_chart(habit_curve, habit_counts)
        how = ("Each point is a group of your jumps by hand distance; its multiplier is the braking strength at which "
               "those jumps, run through the filter, land on average neither short nor long (0 = no braking, "
               "1 = unchanged, 2 = double).")
    else:
        chart = ""
        how = "Fewer than 300 jumps were measured, so the curve stays flat (×1: braking unchanged)."
    return f"""<h2>Presets</h2>
<p>Pick one and type these into OTD: HoverAim Filter. Each preset is the steadiest setting whose added lag
stays within its budget (lag on fast moves, slow moves, jump ends and jump starts). Steadiest means the least stream
wobble, shake on circles and stop distance, each counted against what it is with smoothing off. Stop distance
barely moves between settings, so in practice the choice comes down to wobble and shake. Habit correction and
prediction are yours to set; fitting never changes them.</p>
<table><tr><th>Slider</th>{head}</tr>{sl}</table>
<h3>Simulated on your logged plays</h3>
<table><tr><th>Measure</th>{head}</tr>{mt}</table>
<h3>Habit curve</h3>
<p>Saved to <code>{html.escape(str(params_path))}</code> and loaded by the filter on its own the next time OTD
applies settings. It does nothing unless Habit correction and Braking weight are above 0 (both are 0 by default),
and it only changes how strongly braking smooths as you slow down. {how} {html.escape(curve)}</p>
{chart}{_timings_table(timings)}"""
