"""hoveraim progress: how the hand (raw pen) and game results changed over time.

Reads logs/ and logs/old/. Every play is measured once and cached (playrecord.PlayCache); a cached play stays in the
report after its log (or replay, or tosu recording) is deleted.
"""
from __future__ import annotations

import base64
import html
import io
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

from .analyze import analyze  # noqa: E402
from .numeric import finite_mean, finite_median  # noqa: E402
from .parallel import pmap  # noqa: E402
from .results import MOD_AUTOPILOT, MOD_RELAX  # noqa: E402
from .playrecord import (PlayCache, PlayRecord, measure_play, play_key, play_sources, sync_failed_record,  # noqa: E402
                         unsynced_record)  # noqa: E402

CSS = """body{font:15px/1.5 system-ui,sans-serif;max-width:980px;margin:2rem auto;padding:0 1rem;color:#1d1d1f}
h1{font-size:1.6rem}h2{margin-top:2.2rem;border-bottom:1px solid #ddd;padding-bottom:.2rem}
table{border-collapse:collapse}td,th{padding:.25rem .8rem;border-bottom:1px solid #eee;text-align:left}
img{max-width:100%}.note{color:#666}"""


def _png(fig) -> str:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=110, bbox_inches="tight")
    plt.close(fig)
    return f'<img src="data:image/png;base64,{base64.b64encode(buf.getvalue()).decode()}">'


NOT_ENOUGH = "Not enough history yet: play on at least two days."
DASH = "–"
NAN = float("nan")

HAND = ["jump_along_mm_x", "jump_along_mm_y", "jump_sd_mm_x", "jump_sd_mm_y", "stream_across_sd_osupx",
        "shake_hold_mm", "stop_error_osupx", "stream_gap_ms", "jump_dist_osupx"]

MOD_NAMES = [(1, "NF"), (2, "EZ"), (8, "HD"), (16, "HR"), (32, "SD"), (64, "DT"), (128, "RX"), (256, "HT"),
             (512, "NC"), (1024, "FL"), (4096, "SO"), (8192, "AP"), (16384, "PF")]

# (key, label, unit, digits, percent?) for the headline; lower is better for all but accuracy
HEADLINE = [("stream_across_sd_osupx", "Stream spread", "osu!px", 1, False),
            ("jump_sd_mm_x", "Jump spread left-right", "mm", 2, False),
            ("jump_sd_mm_y", "Jump spread up-down", "mm", 2, False),
            ("stop_error_osupx", "Stop distance from jump circles", "osu!px", 1, False),
            ("shake_hold_mm", "Shake on circles", "mm", 3, False),
            ("accuracy", "Accuracy", "%", 2, True),
            ("accuracy_relax", "Accuracy (Relax)", "%", 2, True),
            ("ur_replay", "Unstable rate (replay estimate)", "", 0, False),
            ("ur_tosu", "Unstable rate (tosu)", "", 0, False)]


# --- collecting --------------------------------------------------------------------------------------------

def _measure_or_error(p) -> PlayRecord | str:
    try:
        return measure_play(p)
    except Exception as e:  # noqa: BLE001
        return str(e)


def collect(osu_dir: Path, logs_dir: Path, plays_dir: Path | None, cache: PlayCache,
            stats: dict | None = None, threads: int = 1, analysis_cache=None) -> list[PlayRecord]:
    """Every play found on disk, measured once: cached plays are not read or synced again. Plays in the cache
    whose files are gone (logs trimmed by the plugin or `hoveraim clean`) are kept as they were measured.
    threads: low-priority worker processes for syncing and measuring the new plays."""
    with cache.memoised():  # plays of one log share its file checks
        return _collect(osu_dir, logs_dir, plays_dir, cache, stats, threads, analysis_cache)


def _drop_plays_from(logs: list[Path], cache: PlayCache, before: list[PlayRecord],
                     found: dict[str, PlayRecord]) -> list[PlayRecord]:
    """Takes the plays measured from these logs out of found, and returns before without them. Their cache files
    are kept."""
    names = {p.name for p in logs}
    for key in [k for k in found if cache.measured_from_any(k, names)]:
        del found[key]
    return [r for r in before if not cache.measured_from_any(r.key, names)]


def _collect(osu_dir: Path, logs_dir: Path, plays_dir: Path | None, cache: PlayCache, stats: dict | None,
             threads: int, analysis_cache) -> list[PlayRecord]:
    stats = stats if stats is not None else {}
    found: dict[str, PlayRecord] = {}

    def skip(key: str) -> bool:
        rec = cache.load(key)
        if rec is None:
            return False
        found[key] = rec
        return True

    before = cache.all()  # read once: what was there when we started is what may be kept at the end
    covered = [(r.start_utc, r.end_utc) for r in before if r.source == "replay" and np.isfinite(r.end_utc)]
    old = Path(logs_dir) / "old"
    res = analyze(osu_dir, logs_dir, plays_dir, extra_logs_dirs=[old] if old.is_dir() else [], skip=skip,
                  covered=covered, measure=False, threads=threads, cache=analysis_cache)
    before = _drop_plays_from(res.untrusted_logs, cache, before, found)
    cached = sum(1 for r in found.values() if r.ok)
    new = 0
    errors = []
    synced = [p for p in res.plays if p.sync.ok]
    measured = dict(zip(map(id, synced), pmap(_measure_or_error, synced, threads)))
    for p in res.plays:
        rec = measured.get(id(p)) if p.sync.ok else unsynced_record(p)
        if isinstance(rec, str):  # cached as flagged, so it isn't retried every run
            errors.append(f"{p.name}: measuring failed ({rec})")
            rec = unsynced_record(p)
        cache.put(rec, play_sources(p))
        found[rec.key] = rec
        new += rec.ok
    for d in res.sync_failed:
        rec = sync_failed_record(d)
        cache.put(rec, d["sources"])
        found[rec.key] = rec
    kept = 0
    for rec in before:  # measured before; its log is gone now (or analyze no longer finds it)
        if rec.key not in found:
            found[rec.key] = rec
            kept += rec.ok
    cached += kept
    good = sorted((r for r in found.values() if r.ok), key=lambda r: r.start_utc)
    fresh = {play_key(p) for p in res.plays} | {d["key"] for d in res.sync_failed}
    cached_failed = sum(1 for k, r in found.items() if not r.ok and k not in fresh)
    stats.update(res=res, cached_failed=cached_failed)
    stats.update(new=int(new), cached=cached, skipped=len(res.skipped) - len(res.sync_failed),
                 flagged=sum(1 for r in found.values() if not r.ok), notes=res.skipped + errors)
    return good


# --- grouping ----------------------------------------------------------------------------------------------

def _finite(v) -> list[float]:
    out = []
    for x in v:
        if isinstance(x, (int, float)) and not isinstance(x, bool) and np.isfinite(x):
            out.append(float(x))
    return out


def _med(v) -> float:
    return finite_median(_finite(v))


def _mean(v) -> float:
    return finite_mean(_finite(v))


def _misses(r: PlayRecord) -> float:
    c = r.results.get("counts")
    return float(c[3]) if isinstance(c, list) and len(c) == 4 and c[3] is not None else NAN


def _ur(r: PlayRecord, source: str) -> float:
    if r.results.get("ur_source") != source:
        return NAN
    v = r.results.get("ur")
    return float(v) if isinstance(v, (int, float)) else NAN


def local_date(t: float) -> str:
    return datetime.fromtimestamp(t).strftime("%Y-%m-%d")


def by_day(records: list[PlayRecord]) -> list[dict]:
    """One row per local date: medians of every measure; missing values are left out, never counted as 0."""
    groups: dict[str, list[PlayRecord]] = defaultdict(list)
    for r in records:
        groups[local_date(r.start_utc)].append(r)
    out = []
    for date in sorted(groups):
        rs = groups[date]
        hand = [r for r in rs if not r.mods & MOD_AUTOPILOT]  # with Autopilot the game aims
        normal = [r for r in hand if not r.mods & MOD_RELAX]  # Relax taps for you: its results are apart
        relax = [r for r in hand if r.mods & MOD_RELAX]
        d = {"date": date, "plays": len(rs),
             "stream_plays": sum(np.isfinite(r.stream_across_sd_osupx) for r in hand),
             "jump_plays": sum(np.isfinite(r.jump_sd_mm_x) for r in hand)}
        for k in HAND:
            d[k] = _med(getattr(r, k) for r in hand)
        d["accuracy"] = _med(r.results.get("accuracy") for r in normal)
        d["accuracy_relax"] = _med(r.results.get("accuracy") for r in relax)
        d["misses"] = _mean(_misses(r) for r in normal)
        d["ur_replay"] = _med(_ur(r, "replay estimate") for r in normal)
        d["ur_tosu"] = _med(_ur(r, "tosu") for r in normal)
        d["tap_mean_ms"] = _med(r.results.get("tap_mean_ms") for r in normal)
        out.append(d)
    return out


def setting_label(setting: dict | None, area) -> str:
    if setting is None:
        return "unknown"
    vals = (f"{setting['ShakeSmoothingHz']:.1f}/{setting['SpeedRelease']:.2f}/{setting['BrakingWeight']:.2f}/"
            f"{setting['StreamSteadiness']:.2f}")
    return f"{vals}, {area[0]:g}×{area[1]:g} mm"


def setting_changes(records: list[PlayRecord]) -> list[tuple[float, str]]:
    """(start_utc, label) wherever the setting or area differs from the previous play with a known setting."""
    out = []
    prev = None
    for r in sorted(records, key=lambda r: r.start_utc):
        if r.setting is None:
            continue
        cur = (tuple(sorted(r.setting.items())), tuple(r.area_mm))
        if prev is not None and cur != prev:
            out.append((r.start_utc, setting_label(r.setting, r.area_mm)))
        prev = cur
    return out


def same_map(records: list[PlayRecord]) -> list[dict]:
    """Every beatmap (same md5 and mods) played on two or more days: its first and latest attempt."""
    groups: dict[tuple[str, int], list[PlayRecord]] = defaultdict(list)
    for r in records:
        if r.md5:
            groups[(r.md5, r.mods)].append(r)
    out = []
    for rs in groups.values():
        rs = sorted(rs, key=lambda r: r.start_utc)
        days = {local_date(r.start_utc) for r in rs}
        if len(days) >= 2:
            out.append({"first": rs[0], "latest": rs[-1], "days": len(days), "attempts": len(rs)})
    out.sort(key=lambda m: m["latest"].start_utc, reverse=True)
    return out


def _periods(days: list[dict]) -> tuple[list[dict], list[dict], str]:
    first = datetime.strptime(days[0]["date"], "%Y-%m-%d")
    last = datetime.strptime(days[-1]["date"], "%Y-%m-%d")
    if len(days) >= 14:
        a = [d for d in days if datetime.strptime(d["date"], "%Y-%m-%d") < first + timedelta(days=7)]
        b = [d for d in days if datetime.strptime(d["date"], "%Y-%m-%d") > last - timedelta(days=7)]
        return a, b, "first week and last week"
    k = max(1, len(days) // 3)
    what = "first and last day" if k == 1 else f"first {k} and last {k} days"
    return days[:k], days[-k:], what


def headline(days: list[dict]) -> list[str]:
    if len(days) < 2:
        return [NOT_ENOUGH]
    a, b, what = _periods(days)
    span = (f"{a[0]['date']}" + (f" to {a[-1]['date']}" if len(a) > 1 else ""),
            f"{b[0]['date']}" + (f" to {b[-1]['date']}" if len(b) > 1 else ""))
    out = [f"Comparing the {what} you played ({span[0]} against {span[1]})."]
    for key, label, unit, digits, pct in HEADLINE:
        x, y = _med(d[key] for d in a), _med(d[key] for d in b)
        if not (np.isfinite(x) and np.isfinite(y)):
            continue
        if pct:
            diff = (y - x) * 100
            out.append(f"{label} went from {x * 100:.{digits}f}% to {y * 100:.{digits}f}% "
                       f"({_signed(diff, 2)} points).")
            continue
        u = f" {unit}" if unit else ""
        change = f" ({_signed((y - x) / x * 100, 0)}%)" if x != 0 else ""
        out.append(f"{label} went from {x:.{digits}f} to {y:.{digits}f}{u}{change}.")
    return out


def _signed(v: float, digits: int) -> str:
    s = f"{abs(v):.{digits}f}"
    return ("−" if v < 0 and float(s) != 0 else "+") + s


# --- html --------------------------------------------------------------------------------------------------

def mods_label(mods: int) -> str:
    names = [n for bit, n in MOD_NAMES if mods & bit]
    if "NC" in names:
        names.remove("DT")
    if "PF" in names:
        names.remove("SD")
    return "".join(names) or "NM"


def _f(v, digits=1, scale=1.0, suffix="") -> str:
    if not isinstance(v, (int, float)) or isinstance(v, bool) or not np.isfinite(v):
        return DASH
    return f"{v * scale:.{digits}f}{suffix}"


def _table(head: list[str], rows: list[list[str]]) -> str:
    th = "".join(f"<th>{html.escape(h)}</th>" for h in head)
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in row) + "</tr>" for row in rows)
    return f"<table><tr>{th}</tr>{body}</table>"


def _day_x(date: str) -> datetime:
    return datetime.strptime(date, "%Y-%m-%d") + timedelta(hours=12)


def _chart(days: list[dict], changes, series: list[tuple[str, str]], ylabel: str, title: str) -> str:
    pts = [(k, lab) for k, lab in series if any(np.isfinite(d[k]) for d in days)]
    if not pts:
        return "<p class=note>Nothing measured yet.</p>"
    fig, ax = plt.subplots(figsize=(10, 3.6))
    x = [_day_x(d["date"]) for d in days]
    for k, lab in pts:
        y = np.array([d[k] for d in days], float)
        ok = np.isfinite(y)
        ax.plot(np.array(x)[ok], y[ok], "-o", ms=4, label=lab)
    lo, hi = x[0] - timedelta(days=1), x[-1] + timedelta(days=1)
    for t, label in changes:
        when = datetime.fromtimestamp(t)
        if lo <= when <= hi:
            ax.axvline(when, color="#999", lw=0.9, ls="--")
            ax.text(when, 1.0, " " + label, rotation=90, va="top", ha="left", fontsize=7, color="#555",
                    transform=ax.get_xaxis_transform())
    ax.set_xlim(lo, hi)
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%m-%d"))
    ax.set(title=title, ylabel=ylabel)
    ax.legend(fontsize=8, loc="upper left")
    return _png(fig)


def _streams(days, changes) -> str:
    chart = _chart(days, changes, [("stream_across_sd_osupx", "sideways landing spread")], "osu!px",
                   "Stream landing spread (sideways SD), lower is steadier")
    rows = [[d["date"], str(d["stream_plays"]), _f(d["stream_across_sd_osupx"]), _f(d["shake_hold_mm"], 3),
             _f(d["stream_gap_ms"], 0)] for d in days]
    return chart + _table(["Day", "Plays with streams", "Sideways spread (osu!px)", "Shake on circles (mm)",
                           "Median stream note gap (ms)"], rows)


def _jumps(days, changes) -> str:
    chart = _chart(days, changes, [("jump_sd_mm_x", "spread left-right"), ("jump_sd_mm_y", "spread up-down"),
                                   ("jump_along_mm_x", "mean over(+)/underaim left-right"),
                                   ("jump_along_mm_y", "mean over(+)/underaim up-down")], "mm",
                   "Jump landing along the movement, hand (raw pen)")
    rows = [[d["date"], str(d["jump_plays"]), _f(d["jump_along_mm_x"], 2), _f(d["jump_sd_mm_x"], 2),
             _f(d["jump_along_mm_y"], 2), _f(d["jump_sd_mm_y"], 2), _f(d["stop_error_osupx"]),
             _f(d["jump_dist_osupx"], 0)] for d in days]
    return chart + _table(["Day", "Plays with jumps", "Over/underaim x (mm)", "Spread x (mm)", "Over/underaim y (mm)",
                           "Spread y (mm)", "Stop distance (osu!px)", "Median jump distance (osu!px)"], rows)


def _results(days, changes) -> str:
    chart = _chart(days, changes, [("ur_replay", "UR (replay estimate)"), ("ur_tosu", "UR (tosu)")], "UR",
                   "Unstable rate, by source")
    rows = [[d["date"], str(d["plays"]), _f(d["accuracy"], 2, 100, "%"), _f(d["accuracy_relax"], 2, 100, "%"),
             _f(d["misses"], 1),
             _f(d["ur_replay"], 0), _f(d["ur_tosu"], 0), _f(d["tap_mean_ms"], 1)] for d in days]
    return chart + _table(["Day", "Plays", "Accuracy (median)", "Accuracy (Relax)", "Misses per play", "UR (replay estimate)",
                           "UR (tosu)", "Mean tap offset, replay estimate (ms, − = early)"], rows)


def _map_name(r: PlayRecord) -> str:
    name = r.title or r.md5[:8] or "?"
    return html.escape(f"{name} [{r.version}]" if r.version else name)


def _ur_cell(r: PlayRecord) -> str:
    v = r.results.get("ur")
    if not isinstance(v, (int, float)) or not np.isfinite(v):
        return DASH
    return f"{v:.0f} ({html.escape(str(r.results.get('ur_source', '?')))})"


def _acc_cell(r: PlayRecord) -> str:
    return _f(r.results.get("accuracy"), 2, 100, "%")


def _same_map(maps: list[dict]) -> str:
    if not maps:
        return "<p class=note>No map played on two different days yet.</p>"
    rows = []
    for m in maps:
        a, b = m["first"], m["latest"]
        for tag, r in (("first", a), ("latest", b)):
            rows.append([_map_name(r) if tag == "first" else "", mods_label(r.mods) if tag == "first" else "",
                         f"{tag}: {datetime.fromtimestamp(r.start_utc):%Y-%m-%d %H:%M}",
                         _f(r.stream_across_sd_osupx), _f(r.jump_sd_mm_x, 2), _f(r.jump_sd_mm_y, 2),
                         _f(r.stop_error_osupx), _f(r.shake_hold_mm, 3), _acc_cell(r),
                         _f(_misses(r), 0), _ur_cell(r)])
    return ("<p class=note>The most direct comparison: the same map with the same mods, first attempt against "
            "the latest.</p>" + _table(["Map", "Mods", "Attempt", "Stream spread (osu!px)", "Jump spread x (mm)",
                                        "Jump spread y (mm)", "Stop distance (osu!px)", "Shake (mm)", "Accuracy",
                                        "Misses", "UR"], rows))


def _every_play(records: list[PlayRecord]) -> str:
    if not records:
        return "<p class=note>No synced plays yet.</p>"
    rows = []
    for r in sorted(records, key=lambda r: r.start_utc, reverse=True):
        src = r.source + (" (failed)" if r.failed else "")
        rows.append([f"{datetime.fromtimestamp(r.start_utc):%Y-%m-%d %H:%M}", _map_name(r), mods_label(r.mods),
                     html.escape(src), html.escape(setting_label(r.setting, r.area_mm)),
                     _f(r.stream_across_sd_osupx), _f(r.jump_sd_mm_x, 2), _f(r.jump_sd_mm_y, 2),
                     _f(r.stop_error_osupx), _f(r.shake_hold_mm, 3), _acc_cell(r), _f(_misses(r), 0), _ur_cell(r)])
    return _table(["When", "Map", "Mods", "Source", "Filter setting (smoothing/release/braking/steadiness, area)",
                   "Stream spread (osu!px)", "Jump spread x (mm)", "Jump spread y (mm)", "Stop distance (osu!px)",
                   "Shake (mm)", "Accuracy", "Misses", "UR (source)"], rows)


def progress_html(records: list[PlayRecord]) -> str:
    days = by_day(records)
    changes = setting_changes(records)
    head = "".join(f"<li>{html.escape(s)}</li>" for s in headline(days))
    notes = ("<p class=note>Hand measures use the raw pen (before the filter), so they show your aim, not the "
             "filter. Dashed lines mark a change of filter setting or tablet area. Each day also shows its median "
             "stream note gap and jump distance, so a day of harder maps can be told apart from a day of worse aim. "
             "UR is labelled by source: the replay estimate matches each circle to the first key press within its "
             "50 window and only approximates the in-game UR; tosu's is the game's own. Relax/Autopilot plays and "
             "older tosu recordings have none (–). Relax plays are kept apart: they count for the hand measures, "
             "but their accuracy is shown on its own (Accuracy (Relax)) and they are left out of the other results. "
             "Autopilot plays are left out of everything except the per-play table, since the game aims for "
             "you. Once measured, a play stays in this history: it is kept after its logs are cleaned.</p>")
    if days:
        streams, jumps, results = _streams(days, changes), _jumps(days, changes), _results(days, changes)
    else:
        streams = jumps = results = "<p class=note>No synced plays yet.</p>"
    body = [
        "<h1>HoverAim progress</h1>",
        f"<p class=note>{len(records)} plays over {len(days)} days.</p>", notes,
        f"<h2>Headline</h2><ul>{head}</ul>",
        f"<h2>Streams per day</h2>{streams}",
        f"<h2>Jumps per day</h2>{jumps}",
        f"<h2>Results per day</h2>{results}",
        f"<h2>Same map, more than once</h2>{_same_map(same_map(records))}",
        f"<h2>Every play</h2>{_every_play(records)}",
    ]
    return (f"<!doctype html><html><head><meta charset=utf-8><title>HoverAim progress</title><style>{CSS}"
            "</style></head><body>" + "\n".join(body) + "</body></html>")


def write_progress(records: list[PlayRecord], out_path: Path) -> Path:
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(progress_html(records), encoding="utf-8")
    return out_path
