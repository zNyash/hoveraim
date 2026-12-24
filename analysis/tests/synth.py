"""Synthetic pen + replay data with a known time offset and playfield offset."""
import json
from datetime import datetime, timedelta, timezone

import numpy as np

from hoveraim.haimlog import OUT_DTYPE, HaimLog
from hoveraim.osr import Replay

SETTINGS = json.dumps({"Profiles": [{"AbsoluteModeSettings": {
    "Display": {"Width": 1920.0, "Height": 1080.0, "X": 960.0, "Y": 540.0, "Rotation": 0.0},
    "Tablet": {"Width": 85.0, "Height": 58.0, "X": 104.26364, "Y": 61.05454, "Rotation": 180.0},
}}]})

HEADER = {"Version": 1, "TabletName": "Wacom CTL-472", "DigitizerWidthMm": 152.0, "DigitizerHeightMm": 95.0,
          "DigitizerMaxX": 15200.0, "DigitizerMaxY": 9500.0, "StartUtcTicks": 0, "OtdSettingsJson": SETTINGS}

START = datetime(2026, 12, 23, 12, 0, 0, tzinfo=timezone.utc)


def osu_path(song_ms):
    s = np.asarray(song_ms) / 1000.0
    return np.stack([256 + 200 * np.sin(1.3 * s) * np.cos(0.31 * s), 192 + 150 * np.sin(2.1 * s + 0.4)], axis=-1)


def header_for_display(w, h, cx, cy):
    """HEADER with the OTD display area set to w x h centred at (cx, cy) on the desktop."""
    d = json.loads(SETTINGS)
    d["Profiles"][0]["AbsoluteModeSettings"]["Display"].update(Width=float(w), Height=float(h), X=float(cx), Y=float(cy))
    return {**HEADER, "OtdSettingsJson": json.dumps(d)}


def osu_to_units(osu, x0=384.0, y0=130.0, scale=2.25, display=(1920.0, 1080.0, 960.0, 540.0)):
    w, h, cx, cy = display
    screen = osu * scale + np.array([x0, y0])
    d = (screen - np.array([cx, cy])) / np.array([w, h]) * np.array([85.0, 58.0])
    mm = np.array([104.26364, 61.05454]) - d  # rotation 180
    return mm * 100.0  # 15200 units / 152 mm


def make_play(offset_s=0.137, y0=130.0, length_ms=60_000, gaps=(), pf=None, display=None):
    """Returns (log, replay). Wall time of song ms s = START + offset_s + s/1000.
    pf: where osu! drew the playfield (default 2.25 / 384 / y0); display: the OTD display area (w, h, cx, cy)."""
    start = START.timestamp()
    t = np.arange(start - 1.0, start + offset_s + length_ms / 1000 + 1.0, 1 / 133.0)
    song_of_t = (t - start - offset_s) * 1000.0
    keep = np.ones(len(t), bool)
    for g0, g1 in gaps:
        keep &= ~((song_of_t >= g0) & (song_of_t < g1))
    t, song_of_t = t[keep], song_of_t[keep]
    display = display or (1920.0, 1080.0, 960.0, 540.0)
    scale, x0, y0 = (pf.scale, pf.x0, pf.y0) if pf is not None else (2.25, 384.0, y0)
    units = osu_to_units(osu_path(song_of_t), x0, y0, scale, display)
    raw = np.zeros(len(t), OUT_DTYPE)
    raw["t"], raw["x"], raw["y"], raw["flags"], raw["hover"] = t, units[:, 0], units[:, 1], 1, 255
    log = HaimLog(None, header_for_display(*display), raw, np.zeros(0, OUT_DTYPE))

    song = np.arange(0, length_ms, 16.6)
    xy = osu_path(song)
    frames = np.column_stack([song, xy, np.zeros(len(song))])
    end = START + timedelta(milliseconds=float(song[-1]))
    return log, Replay(0, 20261118, "a" * 32, "NYASH", 0, end, frames)
