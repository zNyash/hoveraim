"""The self-contained HTML report: page shell, inlined style, font, data and the script that draws the charts.

CSS and _png stay for progress.py (its report keeps the old look for now)."""
from __future__ import annotations

import base64
import html
import io
import json
from datetime import datetime
from importlib.resources import files
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

from .analyze import AnalysisResult  # noqa: E402
from .report_data import build  # noqa: E402

CSS = """body{font:15px/1.5 system-ui,sans-serif;max-width:980px;margin:2rem auto;padding:0 1rem;color:#1d1d1f}
h1{font-size:1.6rem}h2{margin-top:2.2rem;border-bottom:1px solid #ddd;padding-bottom:.2rem}
table{border-collapse:collapse}td,th{padding:.25rem .8rem;border-bottom:1px solid #eee;text-align:left}
img{max-width:100%}.note{color:#666}"""


def _png(fig) -> str:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=110, bbox_inches="tight")
    plt.close(fig)
    return f'<img src="data:image/png;base64,{base64.b64encode(buf.getvalue()).decode()}">'


ASSETS = "report_assets"
FONT = "figtree-latin-wght-normal.woff2"


def _asset(name: str) -> bytes:
    return files("hoveraim").joinpath(ASSETS, name).read_bytes()


def _blob(data: dict) -> str:
    """The data as JSON that cannot end its <script> element or open markup: <, > and & become \\u escapes."""
    text = json.dumps(data, allow_nan=False, separators=(",", ":"), ensure_ascii=False)
    return (text.replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
            .replace("\u2028", "\\u2028").replace("\u2029", "\\u2029"))


def _style() -> str:
    font = base64.b64encode(_asset(FONT)).decode()
    return ('@font-face{font-family:"Figtree";font-style:normal;font-weight:300 900;font-display:swap;'
            f'src:url(data:font/woff2;base64,{font}) format("woff2")}}\n' + _asset("report.css").decode())


# (id, nav label, question, how to read it, charts)
SECTIONS = [
    ("aim", "Aim", "Do you overshoot or fall short?",
     "Each faint dot is one jump. The bright line is the typical miss for jumps of that length or speed: above "
     "the middle line you went past the circle centre, below it you stopped short. The dashed lines mark the "
     "circle's edge.", ["aim"]),
    ("circle", "Hit position", "Where in the circle do you hit?",
     "Every dot is one hit, drawn inside a circle the size of the map's circles, so every circle size lines up. "
     "Left: turned so the jump always goes up, so top means past the centre and bottom means short. Right: as "
     "you see it on screen. The ring is the circle's edge; the dot with a ring around it is your average hit.",
     ["circle-along", "circle-screen"]),
    ("sideways", "Streams", "Do you drift sideways?",
     "Each curve shows where notes land to the side of the line from the last note: the higher the curve, the "
     "more notes land there. A narrow, tall curve means you stay on the path. The bar under each curve is where "
     "the middle half of the notes land.", ["sideways"]),
    ("pen", "Pen height", "How close to the tablet do you hold the pen?",
     "Each line is your typical pen height around the moment you hit a note (0 ms), one line per kind of note. "
     "Up is higher above the tablet. Your tablet can't tell heights below its limit apart, so time at the "
     "bottom line means at or very near the surface.", ["pen", "pen-accuracy", "pen-shake"]),
    ("hand", "Tablet", "Where does your hand go?",
     "Brighter means the pen was there more often while you played. Left: your whole tablet to scale, with the "
     "play area you set in OpenTabletDriver drawn on it; the view buttons switch it to how you aim on each spot "
     "and to the suggested area. Right: the osu! playfield, with where your cursor went (or where the circles "
     "were).", ["tablet", "playfield"]),
]
CHART_TITLES = {"circle-along": "Along your jump", "circle-screen": "On screen",
                "pen-accuracy": "How close to the centre you hit at each height",
                "pen-shake": "How much your hand shakes at each height",
                "tablet": "Your tablet", "playfield": "The osu! playfield"}
ANSWER_KEY = {"aim": "aim", "circle": "circle", "sideways": "sideways", "pen": "pen", "hand": "tablet"}
PAIRS = {"circle", "hand"}


def _chart(cid: str) -> str:
    title = CHART_TITLES.get(cid)
    head = f'<h3 class="chart-title">{html.escape(title)}</h3>' if title else ""
    return f'<figure class="chart-box">{head}<div class="chart" data-chart="{cid}"></div></figure>'


def _section(sid: str, question: str, how: str, charts: list[str], answer: str, extra: str = "") -> str:
    body = "".join(_chart(c) for c in charts)
    if sid in PAIRS:
        body = f'<div class="pair">{body}</div>'
    elif len(charts) > 1:
        body = _chart(charts[0]) + f'<div class="pair">{"".join(_chart(c) for c in charts[1:])}</div>'
    return (f'<section class="card" id="{sid}" aria-labelledby="{sid}-h">'
            f'<h2 id="{sid}-h">{html.escape(question)}</h2>'
            f'<p class="answer">{html.escape(answer)}</p>'
            f'<div class="controls" data-for="{sid}"></div>{body}{extra}'
            f'<p class="how">{html.escape(how)}</p>'
            f'<details class="numbers" data-for="{sid}"><summary>Show numbers</summary><div></div></details>'
            f'</section>')


def _pen_extra(data: dict) -> str:
    p = data["pen"]
    if not p["has_hover"]:
        return ""
    share = p.get("touch_share") or 0.0
    pct = f"{share:.0%}" if share == 0 or share >= 0.01 else "under 1%"
    return f'<p class="note">The pen touched the tablet {pct} of the time during your plays.</p>'


def _details(res: AnalysisResult) -> str:
    flagged = [p for p in res.plays if not p.sync.ok]
    rows = "".join(f"<li>{html.escape(p.name)}: paths {p.sync.residual_osupx:.1f} osu!px apart"
                   f"{(' (' + html.escape(p.sync.reason) + ')') if p.sync.reason else ''}</li>" for p in flagged)
    bad = (f"<h3>Plays left out for bad sync ({len(flagged)})</h3><ul>{rows}</ul>" if flagged else
           "<h3>Plays left out for bad sync</h3><p class=\"note\">None.</p>")
    why = ", ".join(f"{html.escape(str(k).replace('_', ' '))}: {n}" for k, n in sorted(res.why.items()))
    skipped = "".join(f"<li>{html.escape(s)}</li>" for s in res.skipped)
    skipped = (f"<h3>Skipped replays ({len(res.skipped)})</h3><p class=\"note\">{why}</p><ul>{skipped}</ul>"
               if res.skipped else "<h3>Skipped replays</h3><p class=\"note\">None.</p>")
    ia = res.ideal_area
    if ia:
        played_on = ", ".join(f"{a['width_mm']:.1f} × {a['height_mm']:.1f} mm ({a['n']} jumps)" for a in ia.get("areas", []))
        area = (f"<p>Fitted from {ia['n']} jumps. Overaim factor X {ia['k_x']:+.3f}, Y {ia['k_y']:+.3f}.</p>"
                + (f"<p>Played on: {played_on}. Each jump is measured against its own area.</p>"
                   if len(ia.get("areas", [])) > 1 else "")
                + '<p>The suggested area this gives is drawn on your tablet under '
                  '<a href="#hand">Where does your hand go?</a></p>')
    else:
        area = '<p class="note">No data yet.</p>'
    return (f'<details class="card details" id="details"><summary><h2>Details</h2>'
            f'<span class="summary-note">Plays left out, skipped replays and how this was measured</span></summary>'
            f'<div class="details-body">{bad}{skipped}'
            f"<h3>Ideal area (for information only)</h3>{area}"
            "<h3>How this was measured</h3><p>Each play's pen log is lined up with its replay (or tosu recording) "
            "to the millisecond, then every note is measured from the raw pen: where the pen was when the note "
            "was hit, against the circle centre. Misses along the jump are overshoot or short; misses across it "
            "are sideways drift. Plays whose paths could not be lined up within 3 osu!px are left out. Pen height "
            "is the tablet's own hover reading, in its steps.</p></div></details>")


def report_html(res: AnalysisResult, extra_sections: str = "") -> str:
    data = build(res)
    now = datetime.now()
    written = f"{now.day} {now:%B %Y}"
    good = len(res.good_plays)
    nav = [("top", "Summary")] + ([("presets", "Presets")] if extra_sections else [])
    nav += [(sid, label) for sid, label, *_ in SECTIONS] + [("details", "Details")]
    links = "".join(f'<a class="chip" href="#{sid}">{html.escape(label)}</a>' for sid, label in nav)
    sections = "".join(_section(sid, q, how, charts, data["answers"][ANSWER_KEY[sid]],
                                _pen_extra(data) if sid == "pen" else "")
                       for sid, _, q, how, charts in SECTIONS)
    presets = f'<section class="card" id="presets">{extra_sections}</section>' if extra_sections else ""
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="dark"><title>HoverAim report</title>
<style>{_style()}</style></head><body>
<a class="skip" href="#main">Skip to the report</a>
<div class="page">
<header class="top" id="top"><h1>HoverAim report</h1>
<p class="meta">Written {written} · {good} play{'s' if good != 1 else ''} · {res.hours_logged:.1f} hours logged</p></header>
<nav class="sections" aria-label="Sections">{links}</nav>
<main id="main">
<div id="tiles" class="tiles"></div>
{presets}
{sections}
{_details(res)}
</main></div>
<div class="tooltip" id="tooltip" role="status" aria-live="polite" hidden></div>
<script type="application/json" id="hoveraim-data">{_blob(data)}</script>
<script>{_asset("report.js").decode()}</script>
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


PRESET_NOTE = {"responsive": "Least lag", "balanced": "In the middle", "stable": "Steadiest, most lag"}
LAG_KEYS = [("lag_fast_ms", "fast moves"), ("lag_slow_ms", "slow moves"), ("lag_decel_ms", "jump ends"),
            ("lag_start_ms", "jump starts")]


def _fmt(v) -> str:
    return "–" if v is None or (isinstance(v, float) and not np.isfinite(v)) else f"{v:.3f}"


def _short(v, digits=2) -> str:
    return "–" if v is None or (isinstance(v, float) and not np.isfinite(v)) else f"{v:.{digits}f}"


def _timings_table(timings: list[dict] | None) -> str:
    if not timings:
        return ""
    rows = "".join(f"<tr><td>{html.escape(r['phase'])}</td><td>{r['seconds']:.1f}</td><td>{r['sim_sets']}</td>"
                   f"<td>{r['plays']}</td></tr>" for r in timings)
    total = sum(r["seconds"] for r in timings)
    return (f"<h3>Time per phase</h3><div class=\"table-wrap\"><table><thead><tr><th>Phase</th><th>Time (s)</th>"
            f"<th>sim sets</th><th>Plays</th></tr></thead><tbody>{rows}<tr><td><strong>total</strong></td>"
            f"<td><strong>{total:.1f}</strong></td><td></td><td></td></tr></tbody></table></div>")


def _preset_card(name: str, params: dict | None, metrics: dict, notes: list[str] | None = None) -> str:
    note = PRESET_NOTE.get(name, "")
    head = (f'<div class="preset-head"><h3>{html.escape(name.capitalize())}</h3>'
            f'<span class="preset-note">{html.escape(note)}</span></div>')
    if params is None:
        return f'<article class="preset">{head}<p class="note">No setting met this budget.</p></article>'
    sliders = "".join(f'<div class="slider"><dt>{html.escape(label)}</dt><dd>{_short(params.get(k))}</dd></div>'
                      for k, label in SLIDERS)
    lags = " · ".join(f"{label} {_short(metrics.get(k), 1)} ms" for k, label in LAG_KEYS if metrics.get(k) is not None)
    why = "".join(f"<li>{html.escape(n)}</li>" for n in notes or [])
    why = f'<ul class="preset-notes">{why}</ul>' if why else ""
    return (f'<article class="preset">{head}<dl class="sliders">{sliders}</dl>'
            f'<p class="preset-lag"><span>Added lag</span> {html.escape(lags) or "–"}</p>{why}</article>')


def presets_section(base: dict, presets: dict, timings: list[dict] | None = None,
                    notes: dict[str, list[str]] | None = None) -> str:
    """Preset cards: slider values to put into OTD, their added lag and their notes (why braking or stream
    steadiness is off); the full simulated numbers and the time per phase sit in a "More numbers" disclosure."""
    notes = notes or {}
    names = list(presets)
    head = "".join(f"<th>{html.escape(n)}<br><small>{html.escape(PRESET_NOTE.get(n, ''))}</small></th>" for n in names)

    def row(label, key, src):
        cells = []
        for n in names:
            params, metrics = presets[n]
            if params is None:
                cells.append("<td>no setting met this budget</td>")
            else:
                cells.append(f"<td>{_fmt((params if src == 'p' else metrics).get(key))}</td>")
        return f"<tr><td>{label}</td>{''.join(cells)}</tr>"

    sl = "".join(row(label, k, "p") for k, label in SLIDERS)
    mt = "".join(row(label, k, "m") for k, label in METRICS)
    cards = "".join(_preset_card(n, *presets[n], notes.get(n)) for n in names)
    return f"""<h2 id="presets-h">Which settings should you type into OTD?</h2>
<p class="answer">Pick one preset and type these into OTD: HoverAim Filter (or let hoveraim do it:
<code>hoveraim apply balanced</code>).</p>
<p class="intro">A preset is a set of filter slider values tuned to your own plays. Each one is the steadiest
setting whose added lag stays within its budget (lag on fast moves, slow moves, jump ends and jump starts).
Steadiest means the least stream wobble, shake on circles and stop distance, each counted against what it is with
smoothing off. Stop distance barely moves between settings, so in practice the choice comes down to wobble and
shake. Braking weight and Stream steadiness stay on only when they clearly help (the notes on each card say
why). Prediction is yours to set; tuning never changes it.</p>
<div class="presets">{cards}</div>
<details class="numbers"><summary>More numbers</summary><div>
<h3>Slider values</h3><div class="table-wrap"><table><thead><tr><th>Slider</th>{head}</tr></thead><tbody>{sl}</tbody></table></div>
<h3>Simulated on your logged plays</h3>
<div class="table-wrap"><table><thead><tr><th>Measure</th>{head}</tr></thead><tbody>{mt}</tbody></table></div>
{_timings_table(timings)}</div></details>"""
