"""osu! stable replay (.osr) reader."""
from __future__ import annotations

import lzma
import struct
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

NET_EPOCH = datetime(1, 1, 1, tzinfo=timezone.utc)
FILETIME_EPOCH = datetime(1601, 1, 1, tzinfo=timezone.utc)
SEED_FRAME = -12345


@dataclass
class Replay:
    mode: int
    version: int
    beatmap_md5: str
    player: str
    mods: int
    end_utc: datetime
    frames: np.ndarray  # N x 4: song_ms, x, y, keys
    counts: tuple[int, int, int, int] = (0, 0, 0, 0)  # 300, 100, 50, miss
    max_combo: int = 0

    @property
    def accuracy(self) -> float:
        c300, c100, c50, miss = self.counts
        total = c300 + c100 + c50 + miss
        if total == 0:
            return float("nan")
        return (300 * c300 + 100 * c100 + 50 * c50) / (300 * total)

    @property
    def song_length_ms(self) -> float:
        return float(self.frames[-1, 0]) if len(self.frames) else 0.0


class _Buf:
    def __init__(self, data: bytes):
        self.d, self.i = data, 0

    def take(self, fmt: str):
        v = struct.unpack_from("<" + fmt, self.d, self.i)
        self.i += struct.calcsize("<" + fmt)
        return v[0] if len(v) == 1 else v

    def uleb(self) -> int:
        r = s = 0
        while True:
            b = self.d[self.i]
            self.i += 1
            r |= (b & 0x7F) << s
            s += 7
            if not b & 0x80:
                return r

    def string(self) -> str | None:
        if self.take("B") != 0x0B:
            return None
        n = self.uleb()
        s = self.d[self.i:self.i + n].decode("utf-8", "replace")
        self.i += n
        return s

    def raw(self, n: int) -> bytes:
        b = self.d[self.i:self.i + n]
        self.i += n
        return b


def _ticks_to_dt(ticks: int, epoch: datetime) -> datetime:
    return epoch + timedelta(microseconds=ticks // 10)


def _parse_frames(text: str) -> np.ndarray:
    rows = []
    t = 0.0
    started = False
    for part in text.split(","):
        if not part:
            continue
        w, x, y, k = part.split("|")
        w = float(w)
        if w == SEED_FRAME:
            continue
        t += w
        if not started:
            # stable writes setup frames, then a negative-w frame that rewinds to song time
            if w < 0:
                started = True
                rows.append((t, float(x), float(y), int(k)))
            continue
        rows.append((t, float(x), float(y), int(k)))
    return np.array(rows, dtype=float).reshape(-1, 4)


def read_osr(path: Path | str) -> Replay:
    b = _Buf(Path(path).read_bytes())
    mode = b.take("B")
    version = b.take("i")
    md5 = b.string() or ""
    player = b.string() or ""
    b.string()  # replay md5
    c300, c100, c50, _geki, _katu, miss = b.take("6H")
    b.take("i")  # score
    max_combo = b.take("H")
    b.take("B")  # perfect
    mods = b.take("i")
    b.string()  # life bar
    ticks = b.take("q")
    n = b.take("i")
    text = lzma.decompress(b.raw(n)).decode() if n > 0 else ""
    return Replay(mode, version, md5, player, mods, _ticks_to_dt(ticks, NET_EPOCH), _parse_frames(text),
                  (c300, c100, c50, miss), max_combo)


def filetime_from_name(path: Path | str) -> datetime:
    """Data/r/<md5>-<ticks>.osr: ticks are a Windows FILETIME (100 ns since 1601, UTC)."""
    stem = Path(path).stem
    return _ticks_to_dt(int(stem.rsplit("-", 1)[1]), FILETIME_EPOCH)
