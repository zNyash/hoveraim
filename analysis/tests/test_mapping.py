import numpy as np
import pytest

from hoveraim.mapping import Playfield, area_from_header, screen_to_osu, tablet_to_screen
from synth import HEADER


def test_area_from_header():
    am = area_from_header(HEADER)
    assert am.tablet_w_mm == 85.0 and am.rotation_deg == 180.0
    assert am.units_per_mm_x == pytest.approx(100.0)


def test_tablet_to_screen_rotation_180():
    am = area_from_header(HEADER)
    c = np.array([[104.26364 * 100, 61.05454 * 100]])
    np.testing.assert_allclose(tablet_to_screen(am, c), [[960, 540]], atol=1e-3)
    right = c + np.array([[10 * 100, 0]])
    np.testing.assert_allclose(tablet_to_screen(am, right), [[960 - 10 / 85 * 1920, 540]], atol=1e-3)


def test_tablet_to_screen_rotation_0():
    h = dict(HEADER)
    h["OtdSettingsJson"] = h["OtdSettingsJson"].replace('"Rotation": 180.0', '"Rotation": 0.0')
    am = area_from_header(h)
    right = np.array([[(104.26364 + 10) * 100, 61.05454 * 100]])
    np.testing.assert_allclose(tablet_to_screen(am, right), [[960 + 10 / 85 * 1920, 540]], atol=1e-3)


def test_screen_to_osu():
    np.testing.assert_allclose(screen_to_osu(Playfield(), np.array([[384.0, 126.0]])), [[0, 0]])
    np.testing.assert_allclose(screen_to_osu(Playfield(), np.array([[384 + 2.25 * 512, 126 + 2.25 * 384]])),
                               [[512, 384]])


# --- osu!'s resolution from its config ------------------------------------------------------------------------

import os  # noqa: E402

from hoveraim.mapping import OsuResolution, osu_resolution, playfield_for, playfield_guess  # noqa: E402

CFG = "# osu! configuration\nWidth = {w}\nHeight = {h}\nWidthFullscreen = {fw}\nHeightFullscreen = {fh}\nFullscreen = {f}\n"


def _cfg(folder, name, w=1280, h=720, fw=1920, fh=1080, f=1, mtime=None):
    p = folder / f"osu!.{name}.cfg"
    p.write_text(CFG.format(w=w, h=h, fw=fw, fh=fh, f=f))
    if mtime is not None:
        os.utime(p, (mtime, mtime))
    return p


def test_cfg_fullscreen_uses_the_fullscreen_pair(tmp_path):
    _cfg(tmp_path, "ann", f=1)
    r = osu_resolution(tmp_path)
    assert (r.width, r.height, r.fullscreen, r.cfg.name) == (1920, 1080, True, "osu!.ann.cfg")


def test_cfg_windowed_uses_the_window_size(tmp_path):
    _cfg(tmp_path, "ann", f=0)
    r = osu_resolution(tmp_path)
    assert (r.width, r.height, r.fullscreen) == (1280, 720, False)


def test_several_cfgs_prefer_the_replays_player_then_the_newest(tmp_path):
    (tmp_path / "osu!.cfg").write_text("VolumeUniversal = 100\n")  # the shared cfg has no resolution
    _cfg(tmp_path, "ann", fw=1366, fh=768, mtime=1_000)
    _cfg(tmp_path, "bob", fw=2560, fh=1440, mtime=2_000)
    assert osu_resolution(tmp_path).width == 2560
    assert osu_resolution(tmp_path, "ANN").width == 1366  # names in replays and cfg files differ in case
    assert osu_resolution(tmp_path, "carl").width == 2560


def test_missing_or_broken_cfg_gives_no_resolution_and_the_1080p_guess(tmp_path):
    assert osu_resolution(tmp_path) is None
    (tmp_path / "osu!.ann.cfg").write_text("Width = big\n")
    assert osu_resolution(tmp_path) is None
    assert osu_resolution(None) is None
    assert playfield_guess(None) == Playfield()


def test_guess_centres_the_game_on_the_otd_display_area():
    am = area_from_header(HEADER)  # 1920x1080 at (960, 540)
    assert playfield_guess(OsuResolution(1920, 1080, True, None), am) == Playfield()
    pf = playfield_for(1366, 768)
    assert pf.scale == pytest.approx(1.6) and pf.x0 == pytest.approx((1366 - 819.2) / 2)
    assert pf.y0 == pytest.approx((768 - 614.4) / 2 + 12.8)
