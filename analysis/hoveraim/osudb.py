"""osu! stable osu!.db reader: beatmap MD5 -> .osu path."""
from __future__ import annotations

import struct
from pathlib import Path


class _R:
    def __init__(self, data: bytes):
        self.d, self.i = data, 0

    def take(self, fmt: str):
        v = struct.unpack_from("<" + fmt, self.d, self.i)
        self.i += struct.calcsize("<" + fmt)
        return v[0] if len(v) == 1 else v

    def skip(self, n: int):
        self.i += n

    def string(self) -> str:
        if self.d[self.i] == 0x00:
            self.i += 1
            return ""
        self.i += 1  # 0x0b
        n = s = 0
        while True:
            b = self.d[self.i]
            self.i += 1
            n |= (b & 0x7F) << s
            s += 7
            if not b & 0x80:
                break
        out = self.d[self.i:self.i + n].decode("utf-8", "replace")
        self.i += n
        return out


def load_osudb(path: Path | str) -> dict[str, Path]:
    path = Path(path)
    songs = path.parent / "Songs"
    r = _R(path.read_bytes())
    version = r.take("i")
    r.take("i")       # folder count
    r.take("?")       # account unlocked
    r.take("q")       # unlock date
    r.string()        # player
    count = r.take("i")
    float_stars = version >= 20250107
    out: dict[str, Path] = {}
    for _ in range(count):
        if version < 20191106:
            r.take("i")  # entry size
        for _s in range(7):  # artist, artist U, title, title U, creator, difficulty, audio
            r.string()
        md5 = r.string()
        osu_file = r.string()
        r.take("B")      # ranked status
        r.take("3H")     # circles, sliders, spinners
        r.take("q")      # last modified
        if version < 20140609:
            r.take("4B")
        else:
            r.take("4f")  # AR CS HP OD
        r.take("d")      # slider velocity
        if version >= 20140609:
            for _m in range(4):  # star ratings per mode
                n = r.take("i")
                r.skip(n * (1 + 4 + 1 + (4 if float_stars else 8)))
        r.take("3i")     # drain, total, preview
        n = r.take("i")
        r.skip(n * 17)   # timing points
        r.take("3i")     # beatmap id, set id, thread id
        r.take("4B")     # grades
        r.take("H")      # local offset
        r.take("f")      # stack leniency
        r.take("B")      # mode
        r.string()       # source
        r.string()       # tags
        r.take("H")      # online offset
        r.string()       # title font
        r.take("?")      # unplayed
        r.take("q")      # last played
        r.take("?")      # osz2
        folder = r.string()
        r.take("q")      # last checked
        r.take("5?")     # ignore sound/skin, disable storyboard/video, visual override
        if version < 20140609:
            r.take("H")
        r.take("i")      # last modification time
        r.take("B")      # mania scroll speed
        if md5 and osu_file:
            out[md5] = songs / folder / osu_file
    return out
