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
