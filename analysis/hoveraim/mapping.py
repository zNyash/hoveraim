"""Tablet units -> screen pixels (OTD absolute mode) -> osu! pixels (stable playfield)."""
from __future__ import annotations

import json
from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class AreaMap:
    tablet_w_mm: float
    tablet_h_mm: float
    tablet_cx_mm: float
    tablet_cy_mm: float
    rotation_deg: float
    disp_w: float
    disp_h: float
    disp_cx: float
    disp_cy: float
    units_per_mm_x: float
    units_per_mm_y: float

    @property
    def px_per_mm(self) -> tuple[float, float]:
        return self.disp_w / self.tablet_w_mm, self.disp_h / self.tablet_h_mm


def area_from_header(header: dict) -> AreaMap:
    settings = json.loads(header.get("OtdSettingsJson") or "{}")
    profiles = settings.get("Profiles") or []
    name = header.get("TabletName")
    usable = [pr for pr in profiles if "AbsoluteModeSettings" in pr]
    if not usable:
        raise ValueError("log header has no OTD absolute-mode area settings")
    a = next((pr for pr in usable if pr.get("Tablet") == name), usable[0])["AbsoluteModeSettings"]
    d, t = a["Display"], a["Tablet"]
    return AreaMap(
        float(t["Width"]), float(t["Height"]), float(t["X"]), float(t["Y"]), float(t.get("Rotation", 0.0)),
        float(d["Width"]), float(d["Height"]), float(d["X"]), float(d["Y"]),
        float(header["DigitizerMaxX"]) / float(header["DigitizerWidthMm"]),
        float(header["DigitizerMaxY"]) / float(header["DigitizerHeightMm"]),
    )


def tablet_to_screen(am: AreaMap, xy_units: np.ndarray) -> np.ndarray:
    xy = np.asarray(xy_units, dtype=float)
    mm = xy / np.array([am.units_per_mm_x, am.units_per_mm_y])
    d = mm - np.array([am.tablet_cx_mm, am.tablet_cy_mm])
    th = np.deg2rad(-am.rotation_deg)
    c, s = np.cos(th), np.sin(th)
    d = np.stack([c * d[..., 0] - s * d[..., 1], s * d[..., 0] + c * d[..., 1]], axis=-1)
    scale = np.array([am.disp_w / am.tablet_w_mm, am.disp_h / am.tablet_h_mm])
    return d * scale + np.array([am.disp_cx, am.disp_cy])


@dataclass(frozen=True)
class Playfield:
    """stable at 1920x1080: 2.25 screen px per osu!px, centred; y0 is a starting guess and gets fitted."""
    scale: float = 2.25
    x0: float = 384.0
    y0: float = 126.0


def screen_to_osu(pf: Playfield, xy: np.ndarray) -> np.ndarray:
    return (np.asarray(xy, dtype=float) - np.array([pf.x0, pf.y0])) / pf.scale


def osu_to_screen(pf: Playfield, xy: np.ndarray) -> np.ndarray:
    return np.asarray(xy, dtype=float) * pf.scale + np.array([pf.x0, pf.y0])
