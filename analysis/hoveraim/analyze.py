"""Glue: find logged plays, sync them, measure."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np

from .analysis_cache import AnalysisCache, play_cache_key
from .beatmap import Beatmap, apply_mods, parse_osu
from .haimlog import HaimLog, join_tracks, read_haim
from .mapping import Playfield, area_from_header, osu_resolution, playfield_guess
from .metrics import MovementTable, hover_profile, ideal_area, movements, shake, shake_parts
from .osr import Replay, filetime_from_name, read_osr
from .numeric import finite_median
from .osudb import load_osudb
from .parallel import pmap
from .paths import data_dir
from .sync import MATCH_SLACK_S, PlaySync, coarse_start, fine_sync, scale_range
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
    movements: MovementTable | list = field(default_factory=list)  # a MovementTable once analyzed
    shake: dict = field(default_factory=dict)
    ideal_area: dict = field(default_factory=dict)
    skipped: list[str] = field(default_factory=list)
    hours_logged: float = 0.0
    hover_profiles: dict = field(default_factory=dict)  # kind -> rows of hover distance around hits
    sync_failed: list = field(default_factory=list)  # plays whose sync raised (also in skipped): dicts for caching
    found: dict = field(default_factory=dict)  # what was on disk, for explain_no_plays
    why: Counter = field(default_factory=Counter)  # skipped plays by reason (not_logged, no_beatmap, sync, ...)
    unused_logs: list[Path] = field(default_factory=list)  # logs/ files checked and found to hold no play

    def skip(self, kind: str, text: str) -> None:
        self.skipped.append(text)
        self.why[kind] += 1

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


DEFAULT_PLAYS = data_dir() / "plays"


class _Memo:
    """The analysis cache as analyze uses it: one entry per play, {"sync": PlaySync | error text} and, once the
    play is measured, "measured": (movements, shake, hover profile) | error text. No cache: every call is a miss."""

    def __init__(self, cache: AnalysisCache | None):
        from .analysis_cache import code_version  # read now, not at import: it is part of every key
        self.cache, self.version = cache, code_version()
        self.of_play: dict[int, tuple[str, dict]] = {}  # id(Play) -> (key, entry)

    def key(self, source, log: HaimLog, md5: str, extra) -> str | None:
        if self.cache is None:
            return None
        return play_cache_key(source, log.paths, md5, self.version, extra)

    def get(self, key: str | None) -> dict | None:
        if key is None:
            return None
        got = self.cache.get(key)
        return got if isinstance(got, dict) and "sync" in got else None

    def put(self, key: str | None, entry: dict) -> None:
        if key is not None:
            self.cache.put(key, entry)

    def keep(self, play: "Play", key: str | None, entry: dict) -> None:
        if key is not None:
            self.of_play[id(play)] = (key, entry)


def analyze(osu_dir: Path, logs_dir: Path, plays_dir: Path | None = None, *, extra_logs_dirs=(),
            skip=None, covered=(), measure: bool = True, threads: int = 1,
            cache: AnalysisCache | None = None) -> AnalysisResult:
    res = _analyze(osu_dir, logs_dir, plays_dir, extra_logs_dirs=extra_logs_dirs, skip=skip, covered=covered,
                   measure=measure, threads=threads, cache=cache)
    if cache is not None:
        cache.prune()  # after the run, so every entry it used was touched first
    return res


def _analyze(osu_dir: Path, logs_dir: Path, plays_dir: Path | None = None, *, extra_logs_dirs=(),
             skip=None, covered=(), measure: bool = True, threads: int = 1,
             cache: AnalysisCache | None = None) -> AnalysisResult:
    """skip(key) -> bool is asked before a replay is read (key = file name) and before a tosu play is synced
    (key = TosuPlay.key); skipped plays are left out of res.plays and res.skipped. covered: extra
    (start, end) wall ranges of plays already known, so tosu plays they cover are not counted twice.
    measure=False only finds and syncs plays: movements, shake, hover profiles and ideal area stay empty.
    threads: low-priority worker processes for syncing replays and measuring plays.
    cache: plays read before (same files, same tool version) take their sync and measurements from it."""
    res = AnalysisResult()
    memo = _Memo(cache)
    logs = []
    read_ok = []  # every log read, including ones too short to use
    unreadable = False
    log_paths = sorted(Path(logs_dir).glob("*.haim"))
    for d in extra_logs_dirs:
        log_paths += sorted(Path(d).glob("*.haim"))
    for lp in log_paths:
        try:
            log = read_haim(lp)
        except (ValueError, OSError) as e:
            res.skip("unreadable", f"{lp.name}: unreadable log ({e})")
            unreadable = True
            continue
        read_ok.append(log)
        if len(log.raw) >= 2:
            res.hours_logged += (log.span[1] - log.span[0]) / 3600.0
            logs.append(log)
    tracks = join_tracks(logs)

    rdir = Path(osu_dir) / "Data" / "r"
    cands = _candidates(rdir, tracks)
    res.found.update(logs=len(log_paths), logs_dirs=[Path(logs_dir), *map(Path, extra_logs_dirs)],
                     replay_dir=rdir, replays=_count(rdir, "*.osr"), replays_near=len(cands),
                     plays_dir=Path(plays_dir) if plays_dir is not None else None,
                     recordings=_count(plays_dir, "tosu-*.jsonl") if plays_dir is not None else 0,
                     tosu_plays=0, overlapped=0)
    tosu_plays = []
    if plays_dir is not None and Path(plays_dir).is_dir() and tracks:
        try:
            tosu_plays = read_tosu_plays(sorted(Path(plays_dir).glob("tosu-*.jsonl")))
        except OSError as e:
            res.skip("unreadable", f"tosu recordings unreadable ({e})")
            unreadable = True
    try:
        db = load_osudb(Path(osu_dir) / "osu!.db") if cands or tosu_plays else {}
    except Exception as e:  # noqa: BLE001
        res.skip("no_db", f"osu!.db could not be read ({e})")
        return res
    if not unreadable:
        res.unused_logs = _unused_logs(Path(logs_dir), read_ok, tracks, cands, tosu_plays)

    pending = []  # synced side by side once every replay has been read
    resolutions = {}  # player name -> osu! resolution from their cfg
    for rp in cands:
        if skip is not None and skip(rp.name):
            continue
        try:
            rep = read_osr(rp)
        except Exception as e:  # noqa: BLE001  corrupt replay
            res.skip("unreadable", f"{rp.name}: unreadable replay ({e})")
            continue
        if rep.mode != 0:
            res.skip("not_standard", f"{rp.name}: mode {rep.mode} is not osu!standard")
            continue
        start, end = coarse_start(rep), rep.end_utc.timestamp()
        log, frac = _best_track(start, end, tracks)
        if log is None or frac < MIN_LOGGED_FRACTION:
            res.skip("not_logged", f"{rp.name}: only {frac:.0%} of the play was logged")
            continue
        res.found["overlapped"] += 1
        path = db.get(rep.beatmap_md5)
        if path is None:
            res.skip("no_beatmap", f"{rp.name}: beatmap {rep.beatmap_md5} not in osu!.db")
            continue
        if not path.is_file():
            res.skip("no_beatmap", f"{rp.name}: beatmap file missing ({path})")
            continue
        try:
            bm = apply_mods(parse_osu(path), rep.mods)
        except Exception as e:  # noqa: BLE001
            res.skip("no_beatmap", f"{rp.name}: beatmap could not be read ({e})")
            continue
        res_ = resolutions.setdefault(rep.player.lower(), osu_resolution(osu_dir, rep.player))
        guess = playfield_guess(res_, area_from_header(log.header))
        pending.append((rp, rep, log, bm, start, end, guess, scale_range(guess, res_ is not None)))
    keys = [memo.key(rp, log, rep.beatmap_md5, (guess, srange))
            for rp, rep, log, _, _, _, guess, srange in pending]
    hits = [memo.get(k) for k in keys]
    todo = [job for job, hit in zip(pending, hits) if hit is None]
    fresh = iter(pmap(_sync_replay, todo, threads))
    for job, key, hit in zip(pending, keys, hits):
        rp, rep, log, bm, start, end, *_ = job
        entry = hit if hit is not None else {"sync": next(fresh)}
        if isinstance(entry["sync"], tuple):  # ("transient", text): the PC's fault, not the play's: not kept
            entry = {"sync": entry["sync"][1]}
        elif hit is None:
            memo.put(key, entry)
        sync = entry["sync"]
        if isinstance(sync, str):
            res.skip("sync", f"{rp.name}: sync failed ({sync})")
            res.sync_failed.append(dict(key=rp.name, sources=[rp, *log.paths], start=start, end=end,
                                        md5=rep.beatmap_md5, mods=rep.mods, source="replay", failed=False,
                                        log=log, beatmap=bm))
            continue
        sync.replay_path = rp
        play = Play(rp, rep, log, bm, sync)
        memo.keep(play, key, entry)
        res.plays.append(play)

    res.found.update(tosu_plays=len(tosu_plays))
    _add_tosu_plays(res, tosu_plays, tracks, db, skip, covered, osu_resolution(osu_dir), memo)
    if not measure:
        return res

    shakes = []
    known = {id(p): memo.of_play[id(p)][1]["measured"] for p in res.good_plays
             if _is_measured(memo.of_play.get(id(p), ("", {}))[1].get("measured"))}
    todo = [p for p in res.good_plays if id(p) not in known]
    _SHAKE_PARTS.clear()  # made here, before the workers start, so plays on one log share them
    for p in todo:
        if id(p.log) not in _SHAKE_PARTS:
            _SHAKE_PARTS[id(p.log)] = shake_parts(p.log)
    fresh = iter(pmap(_measure, todo, threads))
    _SHAKE_PARTS.clear()
    measured = []
    for p in res.good_plays:
        if id(p) in known:
            measured.append(known[id(p)])
            continue
        got = next(fresh)
        if id(p) in memo.of_play and not isinstance(got, str):  # an error is never kept: tried again next run
            key, entry = memo.of_play[id(p)]
            memo.put(key, dict(entry, measured=got))
        measured.append(got)
    profile_rows: dict = {}
    parts: list[MovementTable] = []
    for pi, (p, got) in enumerate(zip(res.good_plays, measured)):
        if isinstance(got, str):
            res.skip("measure", f"{p.name}: measuring failed ({got})")
            continue
        movs, sh, prof = got
        parts.append(movs.with_play(pi))
        shakes.append(sh)
        for k, rows in prof.items():
            profile_rows.setdefault(k, []).append(rows)
    res.movements = MovementTable.concat(parts)
    res.hover_profiles = {k: rows[0] if len(rows) == 1 else np.vstack(rows) for k, rows in profile_rows.items()}
    res.shake = _merge_shake(shakes)
    if res.good_plays:
        am = area_from_header(res.good_plays[-1].log.header)  # only for jumps that don't know their area
        res.ideal_area = ideal_area(res.movements, am.tablet_w_mm, am.tablet_h_mm)
    return res


def _unused_logs(logs_dir: Path, logs: list[HaimLog], tracks: list[HaimLog], cands: list[Path],
                 tosu_plays) -> list[Path]:
    """Logs in logs_dir (not old/) with no play near them: no replay saved while their track ran (or in the 10
    minutes after, as replays are matched) and no tosu play overlapping it. The newest log, and one OTD may still be
    writing, are never listed. Every play near a track counts, whatever became of it (synced, flagged, skipped)."""
    from .logclean import active_log
    used = set()
    ends = []
    for rp in cands:
        try:
            ends.append(filetime_from_name(rp).timestamp())
        except (ValueError, IndexError):
            continue
    ranges = [(tp.start_wall + tp.song_start_ms / tp.speed / 1000.0, tp.start_wall + tp.song_end_ms / tp.speed / 1000.0)
              for tp in tosu_plays]
    for tr in tracks:
        a, b = tr.span
        if any(a - MATCH_SLACK_S <= e <= b + NEAR_SESSION_S for e in ends) or \
                any(s0 <= b + MATCH_SLACK_S and s1 >= a - MATCH_SLACK_S for s0, s1 in ranges):
            used.update(Path(p) for p in tr.paths)
    mine = [lg for lg in logs if Path(lg.path).parent == logs_dir]
    if not mine:
        return []
    newest = max(mine, key=lambda lg: (lg.span[1], str(lg.path))).path
    active = active_log(logs_dir)
    return sorted(Path(lg.path) for lg in mine
                  if Path(lg.path) not in used and Path(lg.path) != Path(newest) and Path(lg.path) != active)


def _count(folder, pattern: str) -> int:
    try:
        return sum(1 for _ in Path(folder).glob(pattern)) if Path(folder).is_dir() else 0
    except OSError:
        return 0


def explain_no_plays(res: AnalysisResult, cached_failed: int = 0) -> str:
    """Why no play could be used: what was found where, and the most likely reason, in words for the player."""
    f = res.found
    if not f:  # analyze stopped before looking (osu!.db unreadable)
        return "No synced plays yet: " + (res.skipped[-1] if res.skipped else "nothing was found.")
    logs_dirs = ", ".join(str(d) for d in f["logs_dirs"])
    lines = ["No synced plays yet. What was found:",
             f"  Pen logs: {f['logs']} in {logs_dirs}",
             f"  osu! replays: {f['replays']} in {f['replay_dir']}, {f['replays_near']} saved while a pen log was "
             "being written"]
    if f["plays_dir"] is not None:
        lines.append(f"  tosu recordings (hoveraim record): {f['recordings']} file{'s' if f['recordings'] != 1 else ''}"
                     f" with {f['tosu_plays']} play{'s' if f['tosu_plays'] != 1 else ''} in {f['plays_dir']}")
    flagged = [p for p in res.plays if not p.sync.ok]
    failed = len(flagged) + res.why["sync"] + cached_failed
    lines.append(f"  Plays recorded while a pen log was running: {f['overlapped'] + cached_failed}, "
                 f"of which {failed} could not be synced")
    lines.append("Why: " + _dominant_reason(res, flagged, failed))
    return "\n".join(lines)


def _dominant_reason(res: AnalysisResult, flagged: list, failed: int) -> str:
    f = res.found
    if res.why["no_db"]:
        return next(x for x in res.skipped if x.startswith("osu!.db")) + "."
    if f["logs"] == 0:
        return ("there are no pen logs. In OTD, enable HoverAim Logger (Filters), Save and Apply, keep OTD running "
                "and play a few maps.")
    if f["replays"] == 0 and f["tosu_plays"] == 0:
        return ("no plays to match: osu! saves a replay in Data/r for every play you finish, and hoveraim record "
                "saves failed and quit plays too. Check that this is the osu! folder you play from.")
    if failed:
        reasons = Counter(p.sync.reason for p in flagged if p.sync.reason)
        res_ = [p.sync.residual_osupx for p in flagged if np.isfinite(p.sync.residual_osupx)]
        if reasons:
            top = reasons.most_common(1)[0][0]
            if res_ and "line up" in top:
                top = (f"the cursor paths didn't line up (typical miss {float(np.median(res_)):.0f} osu!px): check "
                       "osu!'s resolution and your tablet area")
            return top + "."
        return "the plays could not be synced (see the skipped list in the report)."
    if res.why["no_beatmap"] and res.why["no_beatmap"] >= res.why["not_logged"]:
        return ("the maps of these plays aren't in osu!.db: start osu! once so it saves its map list, and check "
                "that this is the osu! folder you play from.")
    return ("none of the plays happened while a pen log was being written: keep OTD running with HoverAim Logger "
            "on while you play (and check that the PC clock is right).")


def _sync_replay(job):
    """The play's sync, the reason it can't be synced (text), or ("transient", text) for a failure that says
    nothing about the play (a file error, memory), which the cache must not keep."""
    _, rep, log, _, start, _, guess, srange = job
    try:
        return fine_sync(log, rep, start, guess, srange)
    except (OSError, MemoryError) as e:
        return ("transient", str(e))
    except Exception as e:  # noqa: BLE001
        return str(e)


_SHAKE_PARTS: dict[int, dict] = {}


def _is_measured(got) -> bool:
    """A cached measurement of this layout: (MovementTable, shake, hover profile). Anything else is measured again."""
    return isinstance(got, tuple) and len(got) == 3 and isinstance(got[0], MovementTable)


def _measure(p: Play):
    try:
        movs = movements(p.log, p.sync, p.beatmap)
        sh = shake(p.log, p.sync, p.beatmap, _SHAKE_PARTS.get(id(p.log)))
        return movs, sh, hover_profile(p.log, p.sync, p.beatmap)
    except Exception as e:  # noqa: BLE001
        return str(e)


def _add_tosu_plays(res: AnalysisResult, plays, tracks: list[HaimLog], db: dict, skip=None, covered=(),
                    resolution=None, memo: _Memo | None = None) -> None:
    """Plays seen by the tosu recorder that have no Data/r replay (failed, quit, retried). The playfield is the
    one fitted on the replays that synced; without any, it is fitted here from where the pen was at hit times."""
    memo = memo if memo is not None else _Memo(None)
    good = res.good_plays
    known = None
    if good:
        known = Playfield(float(np.median([p.sync.pf.scale for p in good])),
                          float(np.median([p.sync.pf.x0 for p in good])),
                          float(np.median([p.sync.pf.y0 for p in good])))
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
            res.skip("not_logged", f"{label}: only {frac:.0%} of the play was logged")
            continue
        res.found["overlapped"] += 1
        path = db.get(tp.md5)
        if path is None or not path.is_file():
            res.skip("no_beatmap", f"{label}: beatmap {tp.md5} not found")
            continue
        key, entry = None, None
        try:
            bm = apply_mods(parse_osu(path), tp.mods)
            if known is not None:
                pf, srange = known, None
            else:
                pf = playfield_guess(resolution, area_from_header(log.header))
                srange = scale_range(pf, resolution is not None)
            key = memo.key(tp, log, tp.md5, (pf, srange))
            entry = memo.get(key)
            if entry is None:
                transient = False
                try:
                    entry = {"sync": fine_sync_objects(log, bm, tosu_sync(tp.start_wall, tp.speed, tp.drift, pf),
                                                       (tp.song_start_ms, tp.song_end_ms), srange)}
                except (OSError, MemoryError) as e:  # the PC's fault, not the play's: not kept
                    entry, transient = {"sync": str(e)}, True
                except Exception as e:  # noqa: BLE001
                    entry = {"sync": str(e)}
                if not transient:
                    memo.put(key, entry)
            sync = entry["sync"]
            if isinstance(sync, str):
                raise ValueError(sync)
        except Exception as e:  # noqa: BLE001
            res.skip("sync", f"{label}: could not be synced ({e})")
            res.sync_failed.append(dict(key=tp.key, sources=[tp.source, *log.paths], start=start, end=end,
                                        md5=tp.md5, mods=tp.mods, source="tosu", failed=tp.failed, log=log,
                                        beatmap=None))
            continue
        sync.replay_path = tp.source
        # only the notes actually played: after a fail/quit the pen is in menus or another map
        bm = replace(bm, objects=[o for o in bm.objects if tp.song_start_ms <= o.time_ms <= tp.song_end_ms])
        play = Play(None, None, log, bm, sync, (tp.song_start_ms, tp.song_end_ms), "tosu", tp.failed, label, tp)
        memo.keep(play, key, entry)
        res.plays.append(play)


def _merge_shake(shakes: list[dict]) -> dict:
    def med(key):
        return finite_median([s[key] for s in shakes])

    by_hover: dict[int, list[float]] = {}
    for s in shakes:
        for k, v in s["by_hover"].items():
            by_hover.setdefault(k, []).append(v)
    return {"hold": med("hold"), "stream": med("stream"),
            "by_hover": {k: float(np.median(v)) for k, v in sorted(by_hover.items())}}
