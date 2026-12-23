"""Glue: find logged plays, sync them, measure."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .beatmap import Beatmap, apply_mods, parse_osu
from .haimlog import HaimLog, join_tracks, read_haim
from .mapping import area_from_header
from .metrics import Movement, hover_profile, ideal_area, movements, shake
from .osr import Replay, filetime_from_name, read_osr
from .osudb import load_osudb
from .sync import MATCH_SLACK_S, PlaySync, coarse_start, fine_sync


@dataclass
class Play:
    replay_path: Path
    replay: Replay
    log: HaimLog
    beatmap: Beatmap
    sync: PlaySync


@dataclass
class AnalysisResult:
    plays: list[Play] = field(default_factory=list)       # ok and flagged
    movements: list[Movement] = field(default_factory=list)
    shake: dict = field(default_factory=dict)
    ideal_area: dict = field(default_factory=dict)
    skipped: list[str] = field(default_factory=list)
    hours_logged: float = 0.0
    hover_profiles: dict = field(default_factory=dict)  # kind -> rows of hover distance around hits

    @property
    def good_plays(self) -> list[Play]:
        return [p for p in self.plays if p.sync.ok]


MIN_LOGGED_FRACTION = 0.8
NEAR_SESSION_S = 600.0


def _candidates(rdir: Path, tracks: list[HaimLog]) -> list[Path]:
    """Replays whose filename timestamp (play end) is near a log track. Cheap: no decompression."""
    out = []
    for rp in sorted(rdir.glob("*.osr")):
        try:
            end = filetime_from_name(rp).timestamp()
        except (ValueError, IndexError):
            continue
        if any(tr.span[0] - MATCH_SLACK_S <= end <= tr.span[1] + NEAR_SESSION_S for tr in tracks):
            out.append(rp)
    return out


def _best_track(start: float, end: float, tracks: list[HaimLog]) -> tuple[HaimLog | None, float]:
    best, frac = None, 0.0
    for tr in tracks:
        s0, s1 = tr.span
        f = max(0.0, min(end, s1 + MATCH_SLACK_S) - max(start, s0 - MATCH_SLACK_S)) / max(end - start, 1e-9)
        if f > frac:
            best, frac = tr, min(f, 1.0)
    return best, frac


def analyze(osu_dir: Path, logs_dir: Path) -> AnalysisResult:
    res = AnalysisResult()
    logs = []
    for lp in sorted(Path(logs_dir).glob("*.haim")):
        try:
            log = read_haim(lp)
        except (ValueError, OSError) as e:
            res.skipped.append(f"{lp.name}: unreadable log ({e})")
            continue
        if len(log.raw) >= 2:
            res.hours_logged += (log.span[1] - log.span[0]) / 3600.0
            logs.append(log)
    tracks = join_tracks(logs)

    cands = _candidates(Path(osu_dir) / "Data" / "r", tracks)
    try:
        db = load_osudb(Path(osu_dir) / "osu!.db") if cands else {}
    except Exception as e:  # noqa: BLE001
        res.skipped.append(f"osu!.db could not be read ({e})")
        return res

    for rp in cands:
        try:
            rep = read_osr(rp)
        except Exception as e:  # noqa: BLE001  corrupt replay
            res.skipped.append(f"{rp.name}: unreadable replay ({e})")
            continue
        if rep.mode != 0:
            res.skipped.append(f"{rp.name}: mode {rep.mode} is not osu!standard")
            continue
        start, end = coarse_start(rep), rep.end_utc.timestamp()
        log, frac = _best_track(start, end, tracks)
        if log is None or frac < MIN_LOGGED_FRACTION:
            res.skipped.append(f"{rp.name}: only {frac:.0%} of the play was logged")
            continue
        path = db.get(rep.beatmap_md5)
        if path is None:
            res.skipped.append(f"{rp.name}: beatmap {rep.beatmap_md5} not in osu!.db")
            continue
        if not path.is_file():
            res.skipped.append(f"{rp.name}: beatmap file missing ({path})")
            continue
        try:
            bm = apply_mods(parse_osu(path), rep.mods)
        except Exception as e:  # noqa: BLE001
            res.skipped.append(f"{rp.name}: beatmap could not be read ({e})")
            continue
        try:
            sync = fine_sync(log, rep, start)
        except Exception as e:  # noqa: BLE001
            res.skipped.append(f"{rp.name}: sync failed ({e})")
            continue
        sync.replay_path = rp
        res.plays.append(Play(rp, rep, log, bm, sync))

    shakes = []
    for p in res.good_plays:
        try:
            res.movements += movements(p.log, p.sync, p.beatmap)
            shakes.append(shake(p.log, p.sync, p.beatmap))
            for k, rows in hover_profile(p.log, p.sync, p.beatmap).items():
                prev = res.hover_profiles.get(k)
                res.hover_profiles[k] = rows if prev is None else np.vstack([prev, rows])
        except Exception as e:  # noqa: BLE001
            res.skipped.append(f"{p.replay_path.name}: measuring failed ({e})")
    res.shake = _merge_shake(shakes)
    if res.good_plays:
        am = area_from_header(res.good_plays[0].log.header)
        res.ideal_area = ideal_area(res.movements, am.tablet_w_mm, am.tablet_h_mm)
    return res


def _merge_shake(shakes: list[dict]) -> dict:
    def med(key):
        v = [s[key] for s in shakes if np.isfinite(s[key])]
        return float(np.median(v)) if v else float("nan")

    by_hover: dict[int, list[float]] = {}
    for s in shakes:
        for k, v in s["by_hover"].items():
            by_hover.setdefault(k, []).append(v)
    return {"hold": med("hold"), "stream": med("stream"),
            "by_hover": {k: float(np.median(v)) for k, v in sorted(by_hover.items())}}
