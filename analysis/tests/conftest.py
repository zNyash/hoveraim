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
              mods: int = 0, mode: int = 0, version: int = 20261118,
              counts: tuple[int, int, int, int] = (100, 0, 0, 0), max_combo: int = 100) -> Path:
    data = lzma.compress(frames.encode(), format=lzma.FORMAT_ALONE)
    b = bytearray()
    b += struct.pack("<Bi", mode, version)
    b += _str(md5) + _str("NYASH") + _str("r" * 32)
    c300, c100, c50, miss = counts
    b += struct.pack("<6H", c300, c100, c50, 0, 0, miss)
    b += struct.pack("<iHBi", 1000, max_combo, 0, mods)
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
        out.append(f"{t - prev:g}|{x:g}|{y:g}|{int(k)}")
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


def filetime_name(md5: str, dt: datetime) -> str:
    ft = to_ticks(dt) - to_ticks(datetime(1601, 1, 1, tzinfo=timezone.utc))
    return f"{md5}-{ft}.osr"


def write_osudb(path: Path, maps: list[tuple[str, str, str]], version: int = 20261118) -> Path:
    """maps: (md5, folder, osu file name). Writes a minimal stable osu!.db."""
    b = bytearray(struct.pack("<ii?q", version, 1, True, 0) + _str("NYASH") + struct.pack("<i", len(maps)))
    for md5, folder, osu in maps:
        for s in ["a", "a", "t", "t", "c", "d", "audio.mp3"]:
            b += _str(s)
        b += _str(md5) + _str(osu)
        b += struct.pack("<B3Hq4fd", 4, 1, 1, 0, 0, 9, 4, 5, 8, 1.4)
        for _ in range(4):
            b += struct.pack("<i", 1) + b"\x08" + struct.pack("<i", 0) + b"\x0c" + struct.pack("<f", 5.0)
        b += struct.pack("<3i", 1000, 1000, 0)
        b += struct.pack("<i", 1) + struct.pack("<dd?", 300.0, 0.0, True)
        b += struct.pack("<3i4BHfB", 1, 1, 0, 9, 9, 9, 9, 0, 0.7, 0)
        b += _str("") + _str("") + struct.pack("<H", 0) + _str("")
        b += struct.pack("<?q?", False, 0, False) + _str(folder) + struct.pack("<q", 0)
        b += struct.pack("<5?iB", False, False, False, False, False, 0, 0)
    b += struct.pack("<i", 0)
    path.write_bytes(bytes(b))
    return path


@pytest.fixture(autouse=True)
def _own_data_dir(tmp_path_factory, monkeypatch):
    """Every test gets its own HoverAim data folder, so a remembered osu! folder on this PC never leaks in."""
    d = tmp_path_factory.mktemp("hoveraim-data")
    monkeypatch.setenv("XDG_DATA_HOME", str(d))
    monkeypatch.setenv("LOCALAPPDATA", str(d))
    return d


@pytest.fixture(autouse=True)
def _no_real_logs(_own_data_dir, monkeypatch):
    """cli's default folders were worked out at import, before _own_data_dir: point them at the test's own folder,
    so no test can mark or delete logs in this PC's real HoverAim folder."""
    import hoveraim.cli as cli
    monkeypatch.setattr(cli, "DATA", _own_data_dir / "hoveraim")
    for name, rel in (("DEFAULT_LOGS", "logs"), ("DEFAULT_REPORT", "report.html"),
                      ("DEFAULT_PROGRESS", "progress.html"), ("DEFAULT_CACHE", "cache/plays")):
        monkeypatch.setattr(cli, name, _own_data_dir / "hoveraim" / rel)


def _refuse(*a, **k):
    raise AssertionError(f"a test tried a real system call: {a!r}")


@pytest.fixture(autouse=True)
def _no_real_otd(tmp_path_factory, monkeypatch):
    """No test reaches this PC's OpenTabletDriver settings, its saved tunes, its processes or systemd: OTD's
    folder points at a temp folder, saved tunes default to the test's data folder, and the default process runner
    sees no processes and refuses to run, kill or start anything."""
    import hoveraim.history as history
    import hoveraim.otd_process as otd_process
    cfg = tmp_path_factory.mktemp("config")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(cfg))
    monkeypatch.setattr(history, "DEFAULT_FITS", cfg.parent / (cfg.name + "-fits"))
    monkeypatch.setattr(otd_process, "DEFAULT", otd_process.Runner(
        run=_refuse, which=lambda name: None, processes=lambda: [], kill=_refuse, spawn=_refuse,
        sleep=lambda s: None, exists=lambda p: False, env={}))


@pytest.fixture(autouse=True)
def _no_real_update_check(monkeypatch):
    """No test asks GitHub for the newest release: the update check's default opener refuses, so the check is
    silent (as if offline) unless a test hands it a fake opener or fake fetch."""
    import hoveraim.update as update

    def offline(*a, **k):
        raise OSError("a test tried a real update check")
    monkeypatch.setattr(update, "_default_opener", lambda: offline)


_SYNCED = None


def synced_master():
    """(log, replay, sync) of the synthetic play, synced once per process: the 801-step scan is the slow part of
    most tests that only need a synced play. Never change it: take synced_copy()."""
    global _SYNCED
    if _SYNCED is None:
        from hoveraim.sync import coarse_start, fine_sync
        from synth import make_play
        log, rep = make_play()
        _SYNCED = (log, rep, fine_sync(log, rep, coarse_start(rep)))
    return _SYNCED


def synced_copy():
    """A deep copy of synced_master(), safe to change."""
    import copy
    return copy.deepcopy(synced_master())


@pytest.fixture(scope="session")
def _synced_synthetic_master():
    return synced_master()


@pytest.fixture
def synced_synthetic_play(_synced_synthetic_master):
    """(log, replay, sync) of the synthetic play, a fresh copy for each test."""
    return synced_copy()
