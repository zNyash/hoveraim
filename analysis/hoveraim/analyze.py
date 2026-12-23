"""Glue: find logged plays, sync them, measure."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .beatmap import Beatmap, apply_mods, parse_osu
from .haimlog import HaimLog, read_haim
from .mapping import area_from_header
from .metrics import Movement, ideal_area, movements, shake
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

    @property
    def good_plays(self) -> list[Play]:
        return [p for p in self.plays if p.sync.ok]


def _candidates(rdir: Path, spans: list[tuple[HaimLog, float, float]]):
    """Replays whose filename timestamp (play end) falls inside a log session. Cheap: no decompression."""
    out = []
    for rp in sorted(rdir.glob("*.osr")):
        try:
            end = filetime_from_name(rp).timestamp()
        except (ValueError, IndexError):
            continue
        for log, s0, s1 in spans:
            if s0 - MATCH_SLACK_S <= end <= s1 + MATCH_SLACK_S:
                out.append((rp, log))
                break
    return out


def analyze(osu_dir: Path, logs_dir: Path) -> AnalysisResult:
    res = AnalysisResult()
    spans = []
    for lp in sorted(Path(logs_dir).glob("*.haim")):
        try:
            log = read_haim(lp)
        except (ValueError, OSError) as e:
            res.skipped.append(f"{lp.name}: unreadable log ({e})")
            continue
        if len(log.raw) < 2:
            continue
        s0, s1 = log.span
        res.hours_logged += (s1 - s0) / 3600.0
        spans.append((log, s0, s1))

    cands = _candidates(Path(osu_dir) / "Data" / "r", spans)
    db = load_osudb(Path(osu_dir) / "osu!.db") if cands else {}

    for rp, log in cands:
        try:
            rep = read_osr(rp)
        except Exception as e:  # corrupt replay
            res.skipped.append(f"{rp.name}: unreadable replay ({e})")
            continue
        if rep.mode != 0:
            res.skipped.append(f"{rp.name}: mode {rep.mode} is not osu!standard")
            continue
        start = coarse_start(rep)
        s0, s1 = log.span
        if not (s0 - MATCH_SLACK_S <= start):
            res.skipped.append(f"{rp.name}: play started before its log session")
            continue
        path = db.get(rep.beatmap_md5)
        if path is None:
            res.skipped.append(f"{rp.name}: beatmap {rep.beatmap_md5} not in osu!.db")
            continue
        if not path.is_file():
            res.skipped.append(f"{rp.name}: beatmap file missing ({path})")
            continue
        bm = apply_mods(parse_osu(path), rep.mods)
        sync = fine_sync(log, rep, start)
        sync.replay_path = rp
        res.plays.append(Play(rp, rep, log, bm, sync))

    shakes = []
    for p in res.good_plays:
        res.movements += movements(p.log, p.sync, p.beatmap)
        shakes.append(shake(p.log, p.sync, p.beatmap))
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
