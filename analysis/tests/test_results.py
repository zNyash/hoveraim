from datetime import datetime, timezone

import numpy as np
import pytest

from hoveraim.beatmap import MOD_DT, Beatmap, HitObject
from hoveraim.osr import Replay
from hoveraim.results import hit_window_50_ms, replay_results, tap_offsets, tap_stats

END = datetime(2026, 12, 24, tzinfo=timezone.utc)
CIRCLES = [1000.0 + 300.0 * i for i in range(50)]


def _bm(times=CIRCLES, od=8.0):
    return Beatmap([HitObject(t, 256, 192, "circle") for t in times], 4.0, "T", "V", od)


def _replay(press_times, mods=0, hold_ms=40.0, key=1):
    rows = [(0.0, 256, 192, 0)]
    for p in press_times:
        rows += [(p, 256, 192, key), (p + hold_ms, 256, 192, 0)]
    rows.sort()
    return Replay(0, 1, "a" * 32, "P", mods, END, np.array(rows, float), (50, 0, 0, 0), 50)


def test_hit_window():
    assert hit_window_50_ms(8) == pytest.approx(119.5)


def test_constant_early_presses():
    off = tap_offsets(_replay([t - 12 for t in CIRCLES]), _bm())
    assert len(off) == 50
    s = tap_stats(off)
    assert s["tap_mean_ms"] == pytest.approx(-12)
    assert s["ur"] == pytest.approx(0, abs=1e-9)
    assert s["taps"] == 50


def test_alternating_offsets_give_ur_50():
    presses = [t + (5 if i % 2 else -5) for i, t in enumerate(CIRCLES)]
    s = tap_stats(tap_offsets(_replay(presses), _bm()))
    assert s["ur"] == pytest.approx(50, rel=0.03)
    assert s["tap_mean_ms"] == pytest.approx(0)


def test_held_key_counts_once():
    # one long hold across two circles 300 ms apart: only the first circle gets a press
    rows = np.array([(0.0, 0, 0, 0), (995.0, 0, 0, 1), (1200.0, 0, 0, 1), (1400.0, 0, 0, 1), (1500.0, 0, 0, 0)])
    r = Replay(0, 1, "a" * 32, "P", 0, END, rows)
    off = tap_offsets(r, _bm([1000.0, 1300.0]))
    np.testing.assert_allclose(off, [-5.0])


def test_switching_keys_while_held_is_a_new_press():
    rows = np.array([(0.0, 0, 0, 0), (995.0, 0, 0, 1), (1290.0, 0, 0, 1 | 8), (1400.0, 0, 0, 0)])
    r = Replay(0, 1, "a" * 32, "P", 0, END, rows)
    np.testing.assert_allclose(tap_offsets(r, _bm([1000.0, 1300.0])), [-5.0, -10.0])


def test_press_outside_window_is_ignored():
    off = tap_offsets(_replay([1000.0 - 150]), _bm([1000.0]))
    assert len(off) == 0


def test_dt_converts_to_real_ms():
    off = tap_offsets(_replay([t - 12 for t in CIRCLES], mods=MOD_DT), _bm())
    assert tap_stats(off)["tap_mean_ms"] == pytest.approx(-8)


def test_few_taps_give_nan():
    s = tap_stats(np.array([1.0, 2.0, 3.0]))
    assert np.isnan(s["ur"]) and np.isnan(s["tap_mean_ms"]) and s["taps"] == 3


def test_replay_results_fields():
    res = replay_results(_replay([t - 12 for t in CIRCLES]), _bm())
    assert res["counts"] == [50, 0, 0, 0]
    assert res["accuracy"] == pytest.approx(1.0)
    assert res["max_combo"] == 50
    assert res["tap_mean_ms"] == pytest.approx(-12)
    assert res["ur_source"] == "replay estimate"


def test_relax_and_autopilot_have_no_tap_timing():
    for mods in (128, 8192):
        res = replay_results(_replay([t - 12 for t in CIRCLES], mods=mods), _bm())
        assert np.isnan(res["ur"]) and np.isnan(res["tap_mean_ms"])
        assert res["counts"] == [50, 0, 0, 0]


def test_no_circles_gives_nan():
    bm = Beatmap([HitObject(1000.0, 1, 1, "slider")], 4.0)
    res = replay_results(_replay([1000.0]), bm)
    assert np.isnan(res["ur"]) and res["taps"] == 0
    empty = Replay(0, 1, "a" * 32, "P", 0, END, np.zeros((0, 4)))
    assert np.isnan(replay_results(empty, _bm())["ur"])
