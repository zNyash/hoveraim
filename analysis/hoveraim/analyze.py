"""Glue: find logged plays, sync them, measure."""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np

from .beatmap import Beatmap, apply_mods, parse_osu
from .haimlog import HaimLog, join_tracks, read_haim
from .mapping import Playfield, area_from_header
from .metrics import Movement, hover_profile, ideal_area, movements, shake, shake_parts
from .osr import Replay, filetime_from_name, read_osr
from .osudb import load_osudb
from .parallel import pmap
from .sync import MATCH_SLACK_S, PlaySync, coarse_start, fine_sync
from .tosu import TosuPlay, fine_sync_objects, read_tosu_plays, tosu_sync


@dataclass
class Play:
    replay_path: Path | None
    replay: Replay | None
    log: HaimLog
    beatmap: Beatmap
    sync: PlaySync
    song_range: tuple[float, float] = (0.0, 0.0)
    source: str = "replay"   # "replay" (Data/r) or "tosu" (recorder; includes failed/quit plays)
    failed: bool = False
    label: str = ""
    tosu: TosuPlay | None = None  # the tosu recording this play came from (source "tosu")

    def __post_init__(self):
        if self.replay is not None and self.song_range == (0.0, 0.0) and len(self.replay.frames):
            self.song_range = (float(self.replay.frames[0, 0]), float(self.replay.frames[-1, 0]))

    @property
    def name(self) -> str:
        return self.label or (self.replay_path.name if self.replay_path else "?")

    @property
    def wall_range(self) -> tuple[float, float]:
        a, b = self.sync.wall_of_song(list(self.song_range))
        return float(a), float(b)


@dataclass
class AnalysisResult:
    plays: list[Play] = field(default_factory=list)       # ok and flagged
    movements: list[Movement] = field(default_factory=list)
    shake: dict = field(default_factory=dict)
    ideal_area: dict = field(default_factory=dict)
    skipped: list[str] = field(default_factory=list)
    hours_logged: float = 0.0
    hover_profiles: dict = field(default_factory=dict)  # kind -> rows of hover distance around hits
    sync_failed: list = field(default_factory=list)  # plays whose sync raised (also in skipped): dicts for caching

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


DEFAULT_PLAYS = Path.home() / ".local" / "share" / "hoveraim" / "plays"


def analyze(osu_dir: Path, logs_dir: Path, plays_dir: Path | None = None, *, extra_logs_dirs=(),
            skip=None, covered=(), measure: bool = True, threads: int = 1) -> AnalysisResult:
    """skip(key) -> bool is asked before a replay is read (key = file name) and before a tosu play is synced
    (key = TosuPlay.key); skipped plays are left out of res.plays and res.skipped. covered: extra
    (start, end) wall ranges of plays already known, so tosu plays they cover are not counted twice.
    measure=False only finds and syncs plays: movements, shake, hover profiles and ideal area stay empty.
    threads: low-priority worker processes for syncing replays and measuring plays."""
    res = AnalysisResult()
    logs = []
    log_paths = sorted(Path(logs_dir).glob("*.haim"))
    for d in extra_logs_dirs:
        log_paths += sorted(Path(d).glob("*.haim"))
    for lp in log_paths:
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
    tosu_plays = []
    if plays_dir is not None and Path(plays_dir).is_dir() and tracks:
        try:
            tosu_plays = read_tosu_plays(sorted(Path(plays_dir).glob("tosu-*.jsonl")))
        except OSError as e:
            res.skipped.append(f"tosu recordings unreadable ({e})")
    try:
        db = load_osudb(Path(osu_dir) / "osu!.db") if cands or tosu_plays else {}
    except Exception as e:  # noqa: BLE001
        res.skipped.append(f"osu!.db could not be read ({e})")
        return res

    pending = []  # synced side by side once every replay has been read
    for rp in cands:
        if skip is not None and skip(rp.name):
            continue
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
        pending.append((rp, rep, log, bm, start, end))
    for (rp, rep, log, bm, start, end), sync in zip(pending, pmap(_sync_replay, pending, threads)):
        if isinstance(sync, str):
            res.skipped.append(f"{rp.name}: sync failed ({sync})")
            res.sync_failed.append(dict(key=rp.name, sources=[rp, *log.paths], start=start, end=end,
                                        md5=rep.beatmap_md5, mods=rep.mods, source="replay", failed=False,
                                        log=log, beatmap=bm))
            continue
        sync.replay_path = rp
        res.plays.append(Play(rp, rep, log, bm, sync))

    _add_tosu_plays(res, tosu_plays, tracks, db, skip, covered)
    if not measure:
        return res

    shakes = []
    _SHAKE_PARTS.clear()  # made here, before the workers start, so plays on one log share them
    for p in res.good_plays:
        if id(p.log) not in _SHAKE_PARTS:
            _SHAKE_PARTS[id(p.log)] = shake_parts(p.log)
    measured = pmap(_measure, res.good_plays, threads)
    _SHAKE_PARTS.clear()
    for p, got in zip(res.good_plays, measured):
        if isinstance(got, str):
            res.skipped.append(f"{p.name}: measuring failed ({got})")
            continue
        movs, sh, prof = got
        res.movements += movs
        shakes.append(sh)
        for k, rows in prof.items():
            prev = res.hover_profiles.get(k)
            res.hover_profiles[k] = rows if prev is None else np.vstack([prev, rows])
    res.shake = _merge_shake(shakes)
    if res.good_plays:
        am = area_from_header(res.good_plays[-1].log.header)  # only for jumps that don't know their area
        res.ideal_area = ideal_area(res.movements, am.tablet_w_mm, am.tablet_h_mm)
    return res


def _sync_replay(job):
    _, rep, log, _, start, _ = job
    try:
        return fine_sync(log, rep, start)
    except Exception as e:  # noqa: BLE001
        return str(e)


_SHAKE_PARTS: dict[int, dict] = {}


def _measure(p: Play):
    try:
        movs = movements(p.log, p.sync, p.beatmap)
        sh = shake(p.log, p.sync, p.beatmap, _SHAKE_PARTS.get(id(p.log)))
        return movs, sh, hover_profile(p.log, p.sync, p.beatmap)
    except Exception as e:  # noqa: BLE001
        return str(e)


def _add_tosu_plays(res: AnalysisResult, plays, tracks: list[HaimLog], db: dict, skip=None, covered=()) -> None:
    """Plays seen by the tosu recorder that have no Data/r replay (failed, quit, retried)."""
    pf = Playfield()
    good = res.good_plays
    if good:
        pf = replace(pf, x0=float(np.median([p.sync.pf.x0 for p in good])),
                     y0=float(np.median([p.sync.pf.y0 for p in good])))
    covered = [p.wall_range for p in res.plays] + [tuple(c) for c in covered]
    for tp in plays:
        if tp.mode != 0:
            continue
        start = tp.start_wall + tp.song_start_ms / tp.speed / 1000.0
        end = tp.start_wall + tp.song_end_ms / tp.speed / 1000.0
        if any(min(end, b) - max(start, a) > 0.5 * (end - start) for a, b in covered):
            continue  # the replay already covers this play
        if skip is not None and skip(tp.key):
            continue
        label = f"tosu {tp.name}{' (failed)' if tp.failed else ''}"
        log, frac = _best_track(start, end, tracks)
        if log is None or frac < MIN_LOGGED_FRACTION:
            res.skipped.append(f"{label}: only {frac:.0%} of the play was logged")
            continue
        path = db.get(tp.md5)
        if path is None or not path.is_file():
            res.skipped.append(f"{label}: beatmap {tp.md5} not found")
            continue
        try:
            bm = apply_mods(parse_osu(path), tp.mods)
            sync = fine_sync_objects(log, bm, tosu_sync(tp.start_wall, tp.speed, tp.drift, pf),
                                     (tp.song_start_ms, tp.song_end_ms))
        except Exception as e:  # noqa: BLE001
            res.skipped.append(f"{label}: could not be synced ({e})")
            res.sync_failed.append(dict(key=tp.key, sources=[tp.source, *log.paths], start=start, end=end,
                                        md5=tp.md5, mods=tp.mods, source="tosu", failed=tp.failed, log=log,
                                        beatmap=None))
            continue
        sync.replay_path = tp.source
        # only the notes actually played: after a fail/quit the pen is in menus or another map
        bm = replace(bm, objects=[o for o in bm.objects if tp.song_start_ms <= o.time_ms <= tp.song_end_ms])
        res.plays.append(Play(None, None, log, bm, sync, (tp.song_start_ms, tp.song_end_ms), "tosu", tp.failed, label,
                              tp))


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
