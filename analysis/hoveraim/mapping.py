"""Tablet units -> screen pixels (OTD absolute mode) -> osu! pixels (stable playfield)."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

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
    """stable at 1920x1080: 2.25 screen px per osu!px, centred; a starting guess, fitted per play by sync."""
    scale: float = 2.25
    x0: float = 384.0
    y0: float = 126.0


def playfield_for(width: float, height: float, origin: tuple[float, float] = (0.0, 0.0)) -> Playfield:
    """Where osu! stable draws its 512x384 playfield in a game window of width x height whose top-left corner is
    at `origin` on the desktop: scaled to the window height (480 osu!px tall), centred, then 8 osu!px down."""
    s = float(height) / 480.0
    return Playfield(s, origin[0] + (float(width) - 512.0 * s) / 2.0, origin[1] + (float(height) - 384.0 * s) / 2.0 + 8.0 * s)


@dataclass(frozen=True)
class OsuResolution:
    width: int
    height: int
    fullscreen: bool
    cfg: Path


def read_cfg(path: Path) -> dict[str, str]:
    """osu!'s `Key = Value` config file as a dict (later lines win); unreadable lines are skipped."""
    out = {}
    for line in Path(path).read_text(encoding="utf-8-sig", errors="replace").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, _, v = line.partition("=")
            out[k.strip()] = v.strip()
    return out


def _resolution_of(path: Path) -> OsuResolution | None:
    try:
        cfg = read_cfg(path)
    except OSError:
        return None
    full = cfg.get("Fullscreen", "1").strip() in ("1", "True", "true")
    keys = ("WidthFullscreen", "HeightFullscreen") if full else ("Width", "Height")
    try:
        w, h = int(float(cfg[keys[0]])), int(float(cfg[keys[1]]))
    except (KeyError, ValueError):
        try:  # a cfg that only has the other pair
            w, h = int(float(cfg["Width"])), int(float(cfg["Height"]))
        except (KeyError, ValueError):
            return None
    if w < 320 or h < 240:
        return None
    return OsuResolution(w, h, full, Path(path))


def osu_resolution(osu_dir: Path | None, player: str | None = None) -> OsuResolution | None:
    """The game resolution from osu!.<username>.cfg in the osu! folder: the file for `player` (the name in the
    replay) when there is one, else the most recently changed. None when there is no usable cfg."""
    if osu_dir is None:
        return None
    try:
        files = [f for f in Path(osu_dir).glob("osu!.*.cfg") if f.is_file()]
    except OSError:
        return None
    if player:
        mine = [f for f in files if f.name[len("osu!."):-len(".cfg")].lower() == player.lower()]
        if mine:
            files = mine
    for f in sorted(files, key=lambda f: f.stat().st_mtime, reverse=True):
        r = _resolution_of(f)
        if r is not None:
            return r
    return None


def playfield_guess(res: OsuResolution | None, am: "AreaMap | None" = None) -> Playfield:
    """Starting playfield for sync: from the game resolution, with the game window taken to be centred on the
    OTD display area (exact for fullscreen and borderless windows on the mapped monitor). Without a resolution:
    1920x1080 at the desktop origin."""
    if res is None:
        return Playfield()
    origin = (0.0, 0.0) if am is None else (am.disp_cx - res.width / 2.0, am.disp_cy - res.height / 2.0)
    return playfield_for(res.width, res.height, origin)


def screen_to_osu(pf: Playfield, xy: np.ndarray) -> np.ndarray:
    return (np.asarray(xy, dtype=float) - np.array([pf.x0, pf.y0])) / pf.scale


def osu_to_screen(pf: Playfield, xy: np.ndarray) -> np.ndarray:
    return np.asarray(xy, dtype=float) * pf.scale + np.array([pf.x0, pf.y0])
