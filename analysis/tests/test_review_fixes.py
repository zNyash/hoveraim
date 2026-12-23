"""Tests for the whole-branch review findings."""
import json
import struct

import numpy as np
import pytest

from hoveraim.fit import lag_fast_ms, lag_slow_ms
from hoveraim.haimlog import read_haim
from hoveraim.mapping import area_from_header
from hoveraim.metrics import across_jitter_rms, jitter_rms, movements_from, still_mask
from synth import HEADER

R = 1 / 133.0


# ---- finding 3: shake scores must not measure the path's shape ----

def _zigzag(t):
    phase = (t * 4) % 1.0
    x = np.where(phase < 0.5, phase * 20, (1 - phase) * 20)
    return np.column_stack([20 + x, np.full_like(t, 30.0)])


def test_across_jitter_ignores_zigzag_shape():
    t = np.arange(0, 3, R)
    assert across_jitter_rms(t, _zigzag(t), np.ones(len(t), bool)) < 0.01


def test_across_jitter_measures_sideways_noise():
    t = np.arange(0, 3, R)
    xy = _zigzag(t) + np.column_stack([np.zeros(len(t)), np.random.default_rng(3).normal(0, 0.1, len(t))])
    assert 0.05 < across_jitter_rms(t, xy, np.ones(len(t), bool)) < 0.15


def _brake_stop(t):
    x = np.where(t < 0.1, 3000 * t**2, np.where(t < 0.2, 30 + 600 * (t - 0.1) - 3000 * (t - 0.1) ** 2, 60.0))
    return np.column_stack([x, np.zeros_like(t)])


def test_still_mask_excludes_braking_motion():
    t = np.arange(0, 0.6, R)
    xy = _brake_stop(t)
    m = still_mask(t, xy)
    assert not m[(t > 0.05) & (t < 0.17)].any()
    assert m[t > 0.35].all()
    assert jitter_rms(t, xy, m) < 0.01


# ---- finding 4: lag scores ----

def test_lag_fast_ignores_braking():
    t = np.arange(0, 0.4, 0.001)
    raw_t = np.arange(0, 0.4, R)
    raw = _brake_stop(raw_t * 0.5) * 4  # 0 -> 1200 -> 0 mm/s over 0.4 s
    sim = _brake_stop(t * 0.5) * 4
    braking = t >= 0.2
    lagged = _brake_stop(np.clip(t - 0.006, 0, None) * 0.5) * 4
    sim[braking] = lagged[braking]  # 6 ms behind only while braking
    assert lag_fast_ms(t, sim, raw_t, raw, min_speed=150) <= 0.5


def test_lag_slow_ignores_a_still_noisy_pen():
    t = np.arange(0, 3, 0.001)
    raw_t = np.arange(0, 3, R)
    raw = np.full((len(raw_t), 2), 50.0) + np.random.default_rng(4).normal(0, 0.07, (len(raw_t), 2))
    sim = np.full((len(t), 2), 50.0)
    assert np.isnan(lag_slow_ms(t, sim, raw_t, raw))


def test_lag_slow_measures_real_slow_motion():
    t = np.arange(0, 2, 0.001)
    raw_t = np.arange(0, 2, R)
    raw = np.column_stack([30 * raw_t, np.zeros_like(raw_t)])
    sim = np.column_stack([30 * (t - 0.005), np.zeros_like(t)])
    assert lag_slow_ms(t, sim, raw_t, raw) == pytest.approx(5.0, abs=0.5)


# ---- finding 6: movements out of sliders ----

def test_movement_after_slider_is_slider_kind():
    targets = np.array([[0.0, 0.0], [300.0, 0.0], [0.0, 0.0]])
    movs = movements_from(targets, np.array([0.0, 400.0, 800.0]), targets.copy(), radius=36.0,
                          mm_per_osupx=np.array([0.1, 0.1]), kinds=["circle", "slider", "circle"])
    assert [m.kind for m in movs] == ["jump", "slider"]


# ---- finding 8: bad input ----

def test_area_from_header_picks_matching_tablet_profile():
    s = json.loads(HEADER["OtdSettingsJson"])
    other = {"Tablet": "XP-Pen Deco", "AbsoluteModeSettings": {
        "Display": {"Width": 100.0, "Height": 100.0, "X": 50.0, "Y": 50.0},
        "Tablet": {"Width": 10.0, "Height": 10.0, "X": 5.0, "Y": 5.0, "Rotation": 0.0}}}
    mine = dict(s["Profiles"][0], Tablet="Wacom CTL-472")
    h = dict(HEADER, OtdSettingsJson=json.dumps({"Profiles": [other, mine]}))
    assert area_from_header(h).tablet_w_mm == 85.0


def test_read_haim_short_file_raises_valueerror(tmp_path):
    p = tmp_path / "short.haim"
    p.write_bytes(b"HAIM" + struct.pack("<H", 1))
    with pytest.raises(ValueError):
        read_haim(p)
