"""Per-play measures for `hoveraim progress`: the hand (raw pen) and game results, cached per play.

Every play is measured once. A cache entry is used again only while MEASURE_VERSION and the size and mtime of
each file it was measured from (replay or tosu recording, and the pen logs) are unchanged. Pen logs and tosu
recordings are appended to while you play, so for those it is enough that the measured part is byte-identical.
A file that is gone (a log the plugin or `hoveraim clean` deleted, a replay removed) doesn't invalidate the entry for
`load` and `all`: the play was measured and stays in progress; only a file still there and changed does.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import math
import os
import tempfile
import time
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

import numpy as np

from .analyze import Play
from .fit import stop_errors
from .haimlog import HaimLog
from .mapping import area_from_header, screen_to_osu, tablet_to_screen
from .metrics import hold_stream_masks, jitter_rms, movements, still_mask
from .results import MOD_AUTOPILOT, MOD_RELAX, replay_results
from .settings import SLIDER_KEYS
from .sync import SYNC_VERSION

MEASURE_VERSION = 2
SLIDERS = SLIDER_KEYS
MARGIN_S = 1.0
NAN = float("nan")


def play_key(play: Play) -> str:
    if play.tosu is not None:
        return play.tosu.key
    return play.replay_path.name if play.replay_path is not None else play.name


def play_sources(play: Play) -> list[Path]:
    first = play.tosu.source if play.tosu is not None else play.replay_path
    return [Path(p) for p in ([first] if first is not None else []) + list(play.log.paths)]


@dataclass
class PlayRecord:
    key: str
    start_utc: float
    md5: str
    title: str
    version: str
    mods: int
    source: str
    failed: bool
    setting: dict | None
    area_mm: list
    jump_along_mm_x: float = NAN
    jump_along_mm_y: float = NAN
    jump_sd_mm_x: float = NAN
    jump_sd_mm_y: float = NAN
    stream_across_sd_osupx: float = NAN
    shake_hold_mm: float = NAN
    stop_error_osupx: float = NAN
    stream_gap_ms: float = NAN
    jump_dist_osupx: float = NAN
    results: dict = field(default_factory=dict)
    end_utc: float = NAN
    ok: bool = True   # False: the play could not be synced; cached so it isn't tried again, left out of reports

    def to_json(self) -> dict:
        return _nan_to_none(asdict(self))

    @classmethod
    def from_json(cls, d: dict) -> "PlayRecord":
        kw = {}
        for f in fields(cls):
            if f.name not in d:
                continue
            v = d[f.name]
            if f.type in ("float",) and v is None:
                v = NAN
            kw[f.name] = v
        kw["results"] = {k: (NAN if v is None else v) for k, v in (kw.get("results") or {}).items()}
        return cls(**kw)


def _nan_to_none(v):
    if isinstance(v, float) and not math.isfinite(v):
        return None
    if isinstance(v, dict):
        return {k: _nan_to_none(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_nan_to_none(x) for x in v]
    return v


def setting_of(header: dict) -> dict | None:
    """The four sliders the play ran on, from the log header's FilterParamsJson; None for older logs."""
    raw = header.get("FilterParamsJson")
    if not raw:
        return None
    try:
        p = json.loads(raw) if isinstance(raw, str) else raw
        return {k: float(p[k]) for k in SLIDERS}
    except (ValueError, TypeError, KeyError):
        return None


def _mean(v) -> float:
    v = np.asarray(v, float)
    v = v[np.isfinite(v)]
    return float(np.mean(v)) if len(v) else NAN


def _sd(v) -> float:
    v = np.asarray(v, float)
    v = v[np.isfinite(v)]
    return float(np.std(v)) if len(v) >= 2 else NAN


def _median(v) -> float:
    v = np.asarray(v, float)
    v = v[np.isfinite(v)]
    return float(np.median(v)) if len(v) else NAN


def _raw_in(log: HaimLog, w0: float, w1: float):
    t = log.raw["t"].astype(float)
    m = (t >= w0 - MARGIN_S) & (t <= w1 + MARGIN_S)
    return t[m], np.column_stack([log.raw["x"][m], log.raw["y"][m]]).astype(float)


def _stop_error(play: Play, t: np.ndarray, units: np.ndarray) -> float:
    """Median distance from jump-target centres where the hand (raw pen) is slowest, as fit.score selects jumps."""
    log, sync, bm = play.log, play.sync, play.beatmap
    objs = bm.objects
    jumps = [o for p, o in zip(objs, objs[1:])
             if p.kind != "slider" and np.hypot(o.x - p.x, o.y - p.y) > 4 * bm.radius_osupx and o.time_ms - p.time_ms > 120]
    if not jumps or len(t) < 10:
        return NAN
    am = area_from_header(log.header)
    song_ms = (t - sync.start_wall - sync.offset_s) / (1 + sync.drift) * sync.speed * 1000.0
    cursor = screen_to_osu(sync.pf, tablet_to_screen(am, units))
    errs = stop_errors(song_ms, cursor, np.array([[o.x, o.y] for o in jumps]).reshape(-1, 2),
                       np.array([o.time_ms for o in jumps]))
    return _median(errs)


def _header_info(play: Play) -> tuple[dict | None, list]:
    am = area_from_header(play.log.header)
    return setting_of(play.log.header), [float(am.tablet_w_mm), float(am.tablet_h_mm)]


def _base(play: Play) -> dict:
    setting, area = _header_info(play)
    w0, w1 = play.wall_range
    if play.tosu is not None:
        md5, mods = play.tosu.md5, play.tosu.mods
    elif play.replay is not None:
        md5, mods = play.replay.beatmap_md5, play.replay.mods
    else:
        md5, mods = "", 0
    return dict(key=play_key(play), start_utc=w0, end_utc=w1, md5=md5, title=play.beatmap.title,
                version=play.beatmap.version, mods=int(mods), source=play.source, failed=bool(play.failed),
                setting=setting, area_mm=area)


def sync_failed_record(d: dict) -> PlayRecord:
    """A play whose sync raised (analyze's res.sync_failed): cached as ok=False so it isn't tried every run."""
    am = area_from_header(d["log"].header)
    bm = d.get("beatmap")
    return PlayRecord(key=d["key"], start_utc=float(d["start"]), end_utc=float(d["end"]), md5=d["md5"],
                      title=bm.title if bm else "", version=bm.version if bm else "", mods=int(d["mods"]),
                      source=d["source"], failed=bool(d["failed"]), setting=setting_of(d["log"].header),
                      area_mm=[float(am.tablet_w_mm), float(am.tablet_h_mm)], ok=False)


def unsynced_record(play: Play) -> PlayRecord:
    return PlayRecord(**_base(play), ok=False)


def measure_play(play: Play) -> PlayRecord:
    log, sync, bm = play.log, play.sync, play.beatmap
    movs = movements(log, sync, bm)
    jumps = [m for m in movs if m.kind == "jump"]
    streams = [m for m in movs if m.kind == "stream"]

    am = area_from_header(log.header)
    w0, w1 = play.wall_range
    t, units = _raw_in(log, w0, w1)
    mm = units / np.array([am.units_per_mm_x, am.units_per_mm_y])
    shake_hold = NAN
    if len(t) >= 7:
        hold, _ = hold_stream_masks(t, sync, bm)
        hold &= still_mask(t, mm)
        shake_hold = jitter_rms(t, mm, hold)

    if play.tosu is not None:
        results = dict(play.tosu.results)
        if results and play.tosu.mods & (MOD_RELAX | MOD_AUTOPILOT):  # no tap timing to speak of
            results.update(ur=NAN, tap_mean_ms=NAN)
    elif play.replay is not None:
        results = replay_results(play.replay, bm)
    else:
        results = {}

    if _base(play)["mods"] & MOD_AUTOPILOT:  # the game aims: nothing here is the player's hand
        return PlayRecord(**_base(play), results=results)

    return PlayRecord(
        **_base(play),
        jump_along_mm_x=_mean([m.err_x_mm for m in jumps]), jump_along_mm_y=_mean([m.err_y_mm for m in jumps]),
        jump_sd_mm_x=_sd([m.err_x_mm for m in jumps]), jump_sd_mm_y=_sd([m.err_y_mm for m in jumps]),
        stream_across_sd_osupx=_sd([m.across for m in streams]),
        shake_hold_mm=float(shake_hold),
        stop_error_osupx=_stop_error(play, t, units),
        stream_gap_ms=_median([m.gap_ms for m in streams]),
        jump_dist_osupx=_median([m.distance_osupx for m in jumps]),
        results=results,
    )


APPEND_ONLY = {".haim", ".jsonl"}  # the logger and the recorder only ever append to these


def _sha1_prefix(p: Path, n: int) -> str | None:
    h = hashlib.sha1()
    try:
        with open(p, "rb") as f:
            left = n
            while left > 0:
                b = f.read(min(left, 1 << 20))
                if not b:
                    return None
                h.update(b)
                left -= len(b)
    except OSError:
        return None
    return h.hexdigest()


def _stamp(p: Path) -> list | None:
    """[size, mtime_ns], plus a hash of the content for files that are appended to."""
    try:
        st = Path(p).stat()
    except OSError:
        return None
    out = [st.st_size, st.st_mtime_ns]
    if Path(p).suffix in APPEND_ONLY:
        out.append(_sha1_prefix(Path(p), st.st_size))
    return out


def _unchanged(p: Path, stored) -> bool:
    """Same size and mtime; or, for an appended-to file, it only grew and the part measured is byte-identical."""
    try:
        st = Path(p).stat()
    except OSError:
        return False
    if not isinstance(stored, list) or len(stored) < 2:
        return False
    if [st.st_size, st.st_mtime_ns] == stored[:2]:
        return True
    # grown (still being written), or the same bytes with a new mtime (a copy)
    if len(stored) == 3 and stored[2] and Path(p).suffix in APPEND_ONLY and st.st_size >= stored[0]:
        return _sha1_prefix(Path(p), stored[0]) == stored[2]
    return False


def locate(p: Path) -> Path:
    """Where a source is now: a pen log may have been moved from logs/ into logs/old/ (or back)."""
    p = Path(p)
    if p.exists() or p.suffix != ".haim":
        return p
    for alt in (p.parent / "old" / p.name, p.parent.parent / p.name if p.parent.name == "old" else None):
        if alt is not None and alt.exists():
            return alt
    return p


def _stale_failure(d: dict) -> bool:
    """A play that could not be synced by an older sync: tried again, since sync may manage it now."""
    return d.get("record", {}).get("ok") is False and d.get("sync_version") != SYNC_VERSION


class PlayCache:
    """One JSON file per play in `dir`, holding the record, MEASURE_VERSION and the stamps of its source files."""

    def __init__(self, directory: Path):
        self.dir = Path(directory)
        self._checked: dict | None = None  # file checks already made in this run (see memoised)

    @contextlib.contextmanager
    def memoised(self):
        """Inside, each source file is looked up and compared once however many plays share it (plays of one log):
        files don't change while one command runs. Nothing is kept after."""
        self._checked = {}
        try:
            yield self
        finally:
            self._checked = None

    def _path(self, key: str) -> Path:
        return self.dir / (hashlib.sha1(key.encode()).hexdigest()[:20] + ".json")

    def _load(self, key: str) -> dict | None:
        try:
            d = json.loads(self._path(key).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if d.get("measure_version") != MEASURE_VERSION or d.get("record", {}).get("key") != key:
            return None
        if _stale_failure(d):
            return None
        return d

    def _fresh(self, d: dict, sources=None, missing_ok: bool = False) -> bool:
        """missing_ok: a source that no longer exists is fine; one that exists must be unchanged."""
        stored = d.get("sources") or {}
        if sources is not None and {Path(p).name for p in stored} != {Path(s).name for s in sources}:
            return False

        def check(p, st) -> bool:
            where = locate(Path(p))
            if missing_ok and not where.exists():
                return True
            return _unchanged(where, st)

        def ok(p, st) -> bool:
            if self._checked is None:
                return check(p, st)
            key = (str(p), missing_ok, json.dumps(st))
            if key not in self._checked:
                self._checked[key] = check(p, st)
            return self._checked[key]
        return bool(stored) and all(ok(p, st) for p, st in stored.items())

    def get(self, key: str, sources: list[Path]) -> PlayRecord | None:
        d = self._load(key)
        if d is None or not self._fresh(d, sources):
            return None
        return PlayRecord.from_json(d["record"])

    def valid(self, key: str) -> bool:
        """Whether a still-valid entry exists, checked against the files it was measured from."""
        d = self._load(key)
        return d is not None and self._fresh(d)

    def load(self, key: str) -> PlayRecord | None:
        """The cached record, kept when some of its files are gone (see the module doc)."""
        d = self._load(key)
        return PlayRecord.from_json(d["record"]) if d is not None and self._fresh(d, missing_ok=True) else None

    def all(self) -> list[PlayRecord]:
        """Every entry that is still valid, including plays whose files are gone (see the module doc)."""
        out = []
        for p in sorted(self.dir.glob("*.json")) if self.dir.is_dir() else []:
            try:
                d = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if (d.get("measure_version") == MEASURE_VERSION and not _stale_failure(d)
                    and self._fresh(d, missing_ok=True)):
                out.append(PlayRecord.from_json(d["record"]))
        return out

    def put(self, record: PlayRecord, sources: list[Path]) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        d = {"measure_version": MEASURE_VERSION, "sync_version": SYNC_VERSION,
             "sources": {str(Path(s)): _stamp(Path(s)) for s in sources},
             "record": record.to_json()}
        fd, tmp = tempfile.mkstemp(dir=self.dir, suffix=".tmp")  # its own name: two runs at once never share a file
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(json.dumps(d))
            for attempt in range(5):
                try:
                    os.replace(tmp, self._path(record.key))
                    return
                except PermissionError:  # Windows: another run is replacing the same play right now
                    if attempt == 4:  # its copy is just as good: drop this one
                        os.unlink(tmp)
                        return
                    time.sleep(0.02 * (attempt + 1))
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise
