"""Reader for HoverAim .haim pen logs (see docs/log-format.md)."""
from __future__ import annotations

import json
import struct
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

FILTERED = 128
FILTER_INPUT = 16  # raw pen as the filter received it (since the 0.2.6 plugin)
FILTER_PATH = "HoverAim.Plugin.HoverAimFilter"
LOGGER_PATH = "HoverAim.Plugin.HoverAimLogger"
TICKS_PER_S = 10_000_000
UNIX_EPOCH_TICKS = 621355968000000000  # .NET ticks at 1970-01-01

_REC = np.dtype([("ticks", "<i8"), ("x", "<f4"), ("y", "<f4"), ("pressure", "<u2"), ("flags", "u1"), ("hover", "u1")])
OUT_DTYPE = np.dtype([("t", "<f8"), ("x", "<f4"), ("y", "<f4"), ("pressure", "<u2"), ("flags", "u1"), ("hover", "u1")])


@dataclass
class HaimLog:
    path: Path
    header: dict
    raw: np.ndarray       # OUT_DTYPE, t = UTC seconds since Unix epoch
    filtered: np.ndarray  # OUT_DTYPE
    paths: list[Path] = field(default_factory=list)  # every .haim file joined into this track

    def __post_init__(self):
        if not self.paths and self.path is not None:
            self.paths = [self.path]

    def __getstate__(self):
        # the pen track built from raw (pen.pen_of) is derived data: not pickled, not copied
        return {k: v for k, v in self.__dict__.items() if k != "_pen"}

    @property
    def span(self) -> tuple[float, float]:
        return (float(self.raw["t"][0]), float(self.raw["t"][-1])) if len(self.raw) else (0.0, 0.0)


def ticks_to_unix(ticks) -> np.ndarray:
    return (np.asarray(ticks, dtype=np.int64) - UNIX_EPOCH_TICKS) / TICKS_PER_S


def read_haim(path: Path | str) -> HaimLog:
    path = Path(path)
    data = path.read_bytes()
    if data[:4] != b"HAIM":
        raise ValueError(f"{path}: not a HoverAim log")
    if len(data) < 10:
        raise ValueError(f"{path}: truncated header")
    version, n = struct.unpack_from("<HI", data, 4)
    if len(data) < 10 + n:
        raise ValueError(f"{path}: truncated header")
    if version != 1:
        raise ValueError(f"{path}: unsupported log version {version}")
    header = json.loads(data[10:10 + n])
    body = data[10 + n:]
    count = len(body) // _REC.itemsize
    recs = np.frombuffer(body[:count * _REC.itemsize], dtype=_REC)
    out = np.empty(count, dtype=OUT_DTYPE)
    out["t"] = ticks_to_unix(recs["ticks"])
    for f in ("x", "y", "pressure", "flags", "hover"):
        out[f] = recs[f]
    is_f = (out["flags"] & FILTERED) != 0
    return HaimLog(path, header, out[~is_f], out[is_f])


def raw_pen_is_the_tablets(log: HaimLog) -> bool:
    """False when the log's raw pen is the filter's output. Before the filter logged its own input, the Logger saw
    only that output whenever OTD's filter list had the filter before it."""
    if np.any(log.raw["flags"] & FILTER_INPUT):
        return True
    return not _filter_listed_before_logger(log.header)


def _filter_listed_before_logger(header: dict) -> bool:
    """Whether the header's OTD settings, in this tablet's profile, run the HoverAim filter before the Logger."""
    try:
        profiles = json.loads(header.get("OtdSettingsJson") or "{}")["Profiles"]
        filters = next(p["Filters"] for p in profiles if p.get("Tablet") == header.get("TabletName"))
        paths = [f.get("Path") for f in filters]
        on = [f.get("Path") for f in filters if f.get("Enable")]
    except (ValueError, KeyError, TypeError, AttributeError, StopIteration):
        return False  # no settings to tell by
    if FILTER_PATH not in on or LOGGER_PATH not in paths:
        return False
    return paths.index(FILTER_PATH) < paths.index(LOGGER_PATH)


def join_tracks(logs: list[HaimLog], max_gap_s: float = 600.0) -> list[HaimLog]:
    """Joins consecutive session files (a long break with the pen out of range splits a session) into one track."""
    logs = sorted((lg for lg in logs if len(lg.raw)), key=lambda lg: lg.span[0])
    out: list[HaimLog] = []
    for lg in logs:
        prev = out[-1] if out else None
        same = prev is not None and prev.header.get("OtdSettingsJson") == lg.header.get("OtdSettingsJson") \
            and prev.header.get("TabletName") == lg.header.get("TabletName")
        if same and 0 <= lg.span[0] - prev.span[1] <= max_gap_s:
            out[-1] = HaimLog(prev.path, prev.header, np.concatenate([prev.raw, lg.raw]),
                              np.concatenate([prev.filtered, lg.filtered]), prev.paths + lg.paths)
        else:
            out.append(lg)
    return out
