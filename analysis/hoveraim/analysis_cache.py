"""What reading one play gave (its sync and its measurements), kept so the next report or tune skips that work.

One pickle file per play in <data_dir>/cache/analysis/. The key holds everything the result depends on: the tool
version, the replay file (path, size, mtime) or the tosu record, every pen log of the play's track (name, size,
mtime), the beatmap md5 and the starting playfield. Any change gives a new key, so the play is read again; old
entries are just never asked for. A file that can't be read is ignored (and written again). Deleting the folder
is always safe. The pickles are the tool's own files in your own data folder; nothing else writes there.

The "version" in every key is code_version(): the package version, CACHE_SCHEMA and a hash of the package's .py
sources, so running from a git checkout with changed code never reuses old results.
"""
from __future__ import annotations

import dataclasses
import functools
import hashlib
import os
import pickle
import sys
import tempfile
import time
from pathlib import Path

PRUNE_DAYS = 30  # an entry not used for this long is deleted
CACHE_SCHEMA = 2  # bump by hand when what is cached changes shape without the code hash noticing


@functools.lru_cache(maxsize=1)
def _source_hash() -> str:
    """Hash of every .py file of the package (once per process). A frozen build has no sources to read: its
    version says it all."""
    if getattr(sys, "frozen", False):
        return "frozen"
    h = hashlib.sha256()
    pkg = Path(__file__).resolve().parent
    for f in sorted(pkg.rglob("*.py")):
        try:
            h.update(f.relative_to(pkg).as_posix().encode() + b"\0" + f.read_bytes() + b"\0")
        except OSError:
            h.update(f.name.encode())
    return h.hexdigest()[:24]


def code_version() -> str:
    """What every cache key and tune key carries: the version, the schema and the source hash."""
    import hoveraim  # read now: the version can change under a test
    return f"{hoveraim.__version__}+schema{CACHE_SCHEMA}+{_source_hash()}"


def _stamp(p) -> list:
    p = Path(p)
    try:
        st = p.stat()
        return [st.st_size, st.st_mtime_ns]
    except OSError:
        return [None, None]


def _record(r) -> str:
    """A tosu record as text: every field (how far the play got, its timing, mods, results)."""
    if dataclasses.is_dataclass(r):
        return repr(sorted((f.name, repr(getattr(r, f.name))) for f in dataclasses.fields(r)))
    return repr(getattr(r, "key", r))


def play_cache_key(replay_or_record, log_paths, beatmap_md5: str, version: str, extra=()) -> str:
    """replay_or_record: the replay file's path, or the TosuPlay a play came from. log_paths: the pen logs of the
    play's track (their names, sizes and mtimes count, not the folder: logs move into logs/old/). extra: anything
    else the result depends on (the starting playfield)."""
    if isinstance(replay_or_record, (str, Path)):
        src = ["replay", str(replay_or_record), *_stamp(replay_or_record)]
    else:
        src = ["tosu", _record(replay_or_record)]
    logs = sorted([Path(lp).name, *_stamp(lp)] for lp in log_paths)
    text = repr([version, src, logs, beatmap_md5, repr(extra)])
    return hashlib.sha256(text.encode()).hexdigest()


class AnalysisCache:
    """get/put by key. read=False (--fresh) never reads an entry but still writes, so the next run can use it."""

    def __init__(self, folder: Path, read: bool = True):
        self.folder = Path(folder)
        self.read = read

    def _path(self, key: str) -> Path:
        return self.folder / (hashlib.sha256(key.encode()).hexdigest()[:32] + ".pkl")

    def get(self, key: str):
        if not self.read:
            return None
        try:
            with open(self._path(key), "rb") as f:
                d = pickle.load(f)
        except Exception:  # noqa: BLE001  missing, cut short, from an older layout: read the play again
            return None
        if not isinstance(d, dict) or d.get("key") != key:
            return None
        try:
            os.utime(self._path(key))  # used: keep it past the next prune
        except OSError:
            pass
        return d.get("value")

    def put(self, key: str, value) -> None:
        """Written to a temp file of its own first, so two runs at once (tune and report) never mix files.
        Anything going wrong only costs speed: the temp file is removed and the play is read next time."""
        tmp = None
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=self.folder, suffix=".tmp")
            try:
                f = os.fdopen(fd, "wb")
            except BaseException:
                os.close(fd)  # not wrapped in a file, so nothing else will close it
                raise
            with f:
                pickle.dump({"key": key, "value": value}, f, protocol=pickle.HIGHEST_PROTOCOL)
            os.replace(tmp, self._path(key))
            tmp = None
        except Exception:  # noqa: BLE001
            pass
        finally:
            if tmp is not None:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass

    def prune(self, days: float = PRUNE_DAYS) -> None:
        """Deletes entries nobody used for `days` (every hit refreshes an entry's time), and old temp files."""
        cutoff = time.time() - days * 86400
        try:
            files = list(self.folder.glob("*.pkl")) + list(self.folder.glob("*.tmp"))
        except OSError:
            return
        for f in files:
            try:
                if f.stat().st_mtime < cutoff:
                    f.unlink()
            except OSError:
                pass
