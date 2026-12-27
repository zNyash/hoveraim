import numpy as np
import pytest

from hoveraim.beatmap import Beatmap, HitObject
from hoveraim.metrics import Movement, ideal_area, jitter_rms, movements_from, shake
from hoveraim.sync import coarse_start, fine_sync
from synth import make_play

MM = np.array([0.1, 0.1])  # mm per osu!px on each axis (test value)


def test_along_positive_on_overaim():
    targets = np.array([[0.0, 0.0], [100.0, 0.0]])
    cursor = np.array([[0.0, 0.0], [110.0, 3.0]])
    (m,) = movements_from(targets, np.array([0.0, 300.0]), cursor, radius=36.0, mm_per_osupx=MM)
    assert m.along == pytest.approx(10)
    assert m.across == pytest.approx(3)
    assert m.err_x_mm == pytest.approx(1.0)  # overaim on x is positive


def test_overaim_positive_when_moving_left():
    targets = np.array([[100.0, 0.0], [0.0, 0.0]])
    cursor = np.array([[100.0, 0.0], [-10.0, 0.0]])
    (m,) = movements_from(targets, np.array([0.0, 300.0]), cursor, radius=36.0, mm_per_osupx=MM)
    assert m.along == pytest.approx(10)
    assert m.err_x_mm == pytest.approx(1.0)


def _kind(gap, dist):
    targets = np.array([[0.0, 0.0], [dist, 0.0]])
    (m,) = movements_from(targets, np.array([0.0, gap]), targets.copy(), radius=36.0, mm_per_osupx=MM)
    return m.kind


def test_classification():
    assert _kind(100, 50) == "stream"
    assert _kind(100, 120) == "spaced_stream"
    assert _kind(300, 200) == "jump"
    assert _kind(300, 100) == "other"


def _mov(dx_mm, ex_mm, dy_mm=0.0, ey_mm=0.0, area=(float("nan"), float("nan"))):
    return Movement(1, "jump", 0.0, dx_mm, dy_mm, 300.0, 0.0, 0.0, ex_mm, ey_mm,
                    area_w_mm=area[0], area_h_mm=area[1])


def test_ideal_area_proportional_overaim():
    movs = [_mov(d, 0.05 * d, dy_mm=d / 2, ey_mm=0.0) for d in np.linspace(5, 40, 30)]
    ia = ideal_area(movs, area_w_mm=85.0, area_h_mm=58.0)
    assert ia["k_x"] == pytest.approx(0.05)
    assert ia["width_mm"] == pytest.approx(85 * 1.05)
    assert ia["k_y"] == pytest.approx(0.0, abs=1e-9)
    assert ia["n"] == 30


def test_ideal_area_uses_the_area_each_jump_was_played_on():
    # The same hand, played on two areas: on 85 mm it overaims 5%, on 80 mm it overaims 11.5625%.
    # Both point at the same ideal width, 89.25 mm.
    k80 = 89.25 / 80 - 1
    movs = [_mov(d, 0.05 * d, area=(85.0, 58.0)) for d in np.linspace(5, 40, 30)] + \
           [_mov(d, k80 * d, area=(80.0, 58.0)) for d in np.linspace(5, 40, 30)]
    ia = ideal_area(movs, area_w_mm=85.0, area_h_mm=58.0)
    assert ia["width_mm"] == pytest.approx(89.25)
    assert ia["height_mm"] == pytest.approx(58.0)
    assert ia["areas"] == [{"width_mm": 85.0, "height_mm": 58.0, "n": 30},
                           {"width_mm": 80.0, "height_mm": 58.0, "n": 30}]


def test_jitter_zero_on_straight_line():
    t = np.arange(0, 2, 1 / 133)
    xy = np.column_stack([10 + 30 * t, 5 + 10 * t])
    assert jitter_rms(t, xy, np.ones(len(t), bool)) < 0.01


def test_jitter_measures_noise():
    rng = np.random.default_rng(1)
    t = np.arange(0, 5, 1 / 133)
    xy = np.full((len(t), 2), 50.0) + rng.normal(0, 0.1, (len(t), 2))
    assert 0.08 < jitter_rms(t, xy, np.ones(len(t), bool)) < 0.2


def test_shake_on_synthetic_play_is_small():
    log, rep = make_play()
    s = fine_sync(log, rep, coarse_start(rep))
    bm = Beatmap([HitObject(5000, 256, 192, "circle"), HitObject(9000, 256, 192, "circle")], 4.0)
    sh = shake(log, s, bm)
    assert sh["hold"] < 0.05
    assert sh["by_hover"] == {}


def test_shake_by_hover_uses_2_unit_buckets():
    log, rep = make_play()
    log.raw["hover"] = np.where(np.arange(len(log.raw)) % 2 == 0, 28, 31)
    s = fine_sync(log, rep, coarse_start(rep))
    bm = Beatmap([HitObject(t, 256, 192, "circle") for t in range(2000, 58000, 400)], 4.0)
    assert set(shake(log, s, bm)["by_hover"]) == {28, 30}


def test_report_says_which_areas_the_suggestion_came_from():
    from hoveraim.analyze import AnalysisResult
    from hoveraim.report import report_html
    res = AnalysisResult()
    res.ideal_area = {"k_x": 0.0, "k_y": 0.0, "width_mm": 84.0, "height_mm": 57.0, "n": 50,
                      "areas": [{"width_mm": 85.0, "height_mm": 58.0, "n": 30},
                                {"width_mm": 83.1, "height_mm": 55.9, "n": 20}]}
    html = report_html(res)
    assert "85.0 × 58.0 mm (30 jumps)" in html
    assert "83.1 × 55.9 mm (20 jumps)" in html
    assert "Suggested area: <strong>" not in html  # shown under "Where does your hand go?" now


def _line_with_sideways_sine(amp_mm, hz=30.0, speed=60.0, seconds=2.0):
    t = np.arange(0, seconds, 0.001)
    xy = np.column_stack([speed * t, amp_mm * np.sin(2 * np.pi * hz * t)])
    return t, xy


def test_stream_wobble_sees_fast_sideways_shake():
    from hoveraim.metrics import stream_wobble_rms
    t, xy = _line_with_sideways_sine(0.02)
    mask = np.ones(len(t), bool)
    assert stream_wobble_rms(t, xy, mask) == pytest.approx(0.02 / np.sqrt(2), rel=0.25)
    t, xy = _line_with_sideways_sine(0.0)
    assert stream_wobble_rms(t, xy, mask) < 0.002


def test_stream_wobble_nan_without_streams():
    from hoveraim.metrics import stream_wobble_rms
    t, xy = _line_with_sideways_sine(0.02)
    assert np.isnan(stream_wobble_rms(t, xy, np.zeros(len(t), bool)))


def test_movement_keeps_screen_error_and_radius():
    t = np.array([[0.0, 0.0], [100.0, 0.0]])
    times = np.array([0.0, 300.0])
    cur = np.array([[0.0, 0.0], [95.0, 3.0]])
    m, = movements_from(t, times, cur, 30.0, np.array([0.1, 0.1]))
    assert m.err_osu_x == pytest.approx(-5.0) and m.err_osu_y == pytest.approx(3.0)
    assert m.radius_osupx == 30.0 and m.along == pytest.approx(-5.0)


def test_movement_knows_its_target_and_reach_error_in_mm():
    targets = np.array([[0.0, 0.0], [100.0, 50.0]])
    cursor = np.array([[0.0, 0.0], [90.0, 45.0]])  # stopped short along the jump
    (m,) = movements_from(targets, np.array([0.0, 300.0]), cursor, radius=36.0, mm_per_osupx=np.array([0.1, 0.2]))
    assert (m.target_x, m.target_y) == (100.0, 50.0)
    # in tablet mm the jump is (10, 10) and the miss (-1, -1): sqrt(2) mm short
    assert m.along_mm == pytest.approx(-np.sqrt(2))


def test_box_mean_matches_convolve():
    from scipy.ndimage import uniform_filter1d
    rng = np.random.default_rng(5)
    for n, w in ((300, 27), (61, 5), (1000, 101), (27, 27), (28, 5)):
        x = rng.normal(size=n)
        old = np.convolve(x, np.ones(w) / w, mode="same")
        new = uniform_filter1d(x, w, mode="constant", cval=0.0)
        assert np.allclose(new, old, rtol=0, atol=1e-12)


def test_motion_axis_normal_matches_the_convolve_version():
    from hoveraim.metrics import AXIS_WINDOW_S, _smooth, _window, motion_axis_normal
    rng = np.random.default_rng(6)
    t = np.arange(2000) / 266.0
    xy = np.cumsum(rng.normal(size=(2000, 2)), axis=0) * 0.1
    v = _smooth(t, xy, deriv=1)
    w = _window(t, AXIS_WINDOW_S)
    k = np.ones(w) / w
    mxx, mxy, myy = (np.convolve(a, k, mode="same") for a in (v[:, 0] * v[:, 0], v[:, 0] * v[:, 1], v[:, 1] * v[:, 1]))
    th = 0.5 * np.arctan2(2 * mxy, mxx - myy)
    old = np.column_stack([-np.sin(th), np.cos(th)])
    assert np.allclose(motion_axis_normal(t, xy), old, rtol=0, atol=1e-9)
