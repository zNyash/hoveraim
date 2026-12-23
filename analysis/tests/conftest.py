"""Builders for small .osr and .haim files used by the tests."""
import json
import lzma
import struct
from datetime import datetime, timezone
from pathlib import Path

import pytest

NET_EPOCH = datetime(1, 1, 1, tzinfo=timezone.utc)


def _uleb(n: int) -> bytes:
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def _str(s: str | None) -> bytes:
    if s is None:
        return b"\x00"
    raw = s.encode()
    return b"\x0b" + _uleb(len(raw)) + raw


def to_ticks(dt: datetime) -> int:
    d = dt - NET_EPOCH
    return (d.days * 86400 + d.seconds) * 10_000_000 + d.microseconds * 10


def write_osr(path: Path, frames: str, *, end_utc: datetime, md5: str = "a" * 32,
              mods: int = 0, mode: int = 0, version: int = 20261118) -> Path:
    data = lzma.compress(frames.encode(), format=lzma.FORMAT_ALONE)
    b = bytearray()
    b += struct.pack("<Bi", mode, version)
    b += _str(md5) + _str("NYASH") + _str("r" * 32)
    b += struct.pack("<6H", 100, 0, 0, 0, 0, 0)
    b += struct.pack("<iHBi", 1000, 100, 0, mods)
    b += _str("")
    b += struct.pack("<q", to_ticks(end_utc))
    b += struct.pack("<i", len(data)) + data
    b += struct.pack("<q", 0)
    path.write_bytes(bytes(b))
    return path


def frames_text(song_points: list[tuple[float, float, float, int]]) -> str:
    """song_points: (song_ms, x, y, keys) with increasing song_ms; adds stable's setup/seed frames."""
    out = ["0|256|-500|0", "16486|256|-500|0"]
    prev = 16486.0
    for t, x, y, k in song_points:
        out.append(f"{t - prev:g}|{x:g}|{y:g}|{k}")
        prev = t
    out.append("-12345|0|0|1691384")
    return ",".join(out) + ","


def write_haim(path: Path, records: list[tuple[int, float, float, int, int, int]], header: dict | None = None,
               tail: bytes = b"") -> Path:
    h = {
        "Version": 1, "TabletName": "Wacom CTL-472", "DigitizerWidthMm": 152.0, "DigitizerHeightMm": 95.0,
        "DigitizerMaxX": 15200.0, "DigitizerMaxY": 9500.0,
        "StartUtcTicks": records[0][0] if records else 0, "OtdSettingsJson": "",
    }
    if header:
        h.update(header)
    js = json.dumps(h).encode()
    b = bytearray(b"HAIM" + struct.pack("<HI", 1, len(js)) + js)
    for r in records:
        b += struct.pack("<qffHBB", *r)
    b += tail
    path.write_bytes(bytes(b))
    return path


@pytest.fixture
def osu_dir() -> Path:
    return Path.home() / "Games" / "osu!"
