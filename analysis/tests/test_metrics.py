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


# ---------- one jump/stream rule ----------

def _old_playpre_jumps(objs, radius):  # score.PlayPre, as it was
    return [o for p, o in zip(objs, objs[1:])
            if p.kind != "slider" and np.hypot(o.x - p.x, o.y - p.y) > 4 * radius and o.time_ms - p.time_ms > 120]


def _old_playpre_hits(objs):
    return [o.time_ms for p, o in zip(objs, objs[1:]) if p.kind != "slider" and o.time_ms - p.time_ms <= 120]


def _old_features(objs, radius):  # tune._play_features, as it was: (jump count, stream share)
    t = np.array([o.time_ms for o in objs])
    xy = np.array([[o.x, o.y] for o in objs])
    gap = np.diff(t)
    dist = np.linalg.norm(np.diff(xy, axis=0), axis=1)
    not_slider = np.array([o.kind != "slider" for o in objs[:-1]])
    return int(np.sum(not_slider & (dist > 4 * radius) & (gap > 120))), float(np.mean(gap <= 120))


def _old_playrecord_jumps(objs, radius):
    return [o for p, o in zip(objs, objs[1:])
            if p.kind != "slider" and np.hypot(o.x - p.x, o.y - p.y) > 4 * radius and o.time_ms - p.time_ms > 120]


def _random_map(rng, n=2000, integer=False):
    radius = float(rng.choice([22.5, 27.2, 32.0, 36.4, 40.0]))
    gaps = rng.choice([100.0, 110.0, 119.0, 120.0, 121.0, 130.0, 140.0, 250.0], n)
    times = 1000.0 + np.cumsum(gaps)
    x = rng.uniform(0, 512, n)
    y = rng.uniform(0, 384, n)
    # some pairs exactly 4 radii apart (the boundary), along an axis
    for k in rng.integers(1, n, 120):
        x[k], y[k] = x[k - 1] + 4 * radius, y[k - 1]
        if x[k] > 512:
            x[k] = x[k - 1] - 4 * radius
    if integer:
        x, y = np.round(x), np.round(y)
    kinds = ["slider" if r < 0.2 else "circle" for r in rng.random(n)]
    return [HitObject(float(t), float(a), float(b), k) for t, a, b, k in zip(times, x, y, kinds)], radius


def test_jump_rule_matches_the_old_copies():
    from hoveraim.metrics import jump_mask, stream_gap_mask
    rng = np.random.default_rng(99)
    for i in range(50):
        objs, radius = _random_map(rng, integer=bool(i % 2))
        mask = jump_mask(objs, radius)
        want = _old_playpre_jumps(objs, radius)
        assert [o for o, m in zip(objs[1:], mask) if m] == want
        assert [o for o, m in zip(objs[1:], mask) if m] == _old_playrecord_jumps(objs, radius)
        jumps, share = _old_features(objs, radius)
        assert int(mask.sum()) == jumps
        sg = stream_gap_mask(objs)
        assert float(np.mean(sg)) == share
        assert [o.time_ms for p, o, m in zip(objs, objs[1:], sg) if m and p.kind != "slider"] == _old_playpre_hits(objs)


def test_jump_rule_boundaries():
    from hoveraim.metrics import JUMP_MIN_DIAMETERS, classify, jump_mask, stream_gap_mask
    assert JUMP_MIN_DIAMETERS == 2.0
    r = 30.0
    a = HitObject(0.0, 100.0, 100.0, "circle")
    for dist, gap, jump in [(4 * r, 200.0, False), (4 * r + 0.01, 200.0, True), (4 * r + 0.01, 120.0, False),
                            (4 * r + 0.01, 120.5, True)]:
        b = HitObject(gap, 100.0 + dist, 100.0, "circle")
        assert bool(jump_mask([a, b], r)[0]) is jump
        assert (classify(gap, dist, 2 * r) == "jump") is jump
    assert stream_gap_mask([a, HitObject(120.0, 0, 0, "circle")])[0]
    assert not stream_gap_mask([a, HitObject(120.5, 0, 0, "circle")])[0]
    assert not jump_mask([a], r).size and not stream_gap_mask([]).size
    slider = HitObject(0.0, 0.0, 0.0, "slider")
    assert not jump_mask([slider, HitObject(500.0, 400.0, 300.0, "circle")], r)[0]


# ---------- MovementTable ----------

def _same_row(a, b):
    for name in a.__dataclass_fields__:
        x, y = getattr(a, name), getattr(b, name)
        assert (x == y) or (isinstance(x, float) and np.isnan(x) and np.isnan(y)), name


def test_movement_table_round_trips_rows():
    from hoveraim.metrics import MovementTable, as_table
    kinds = ["stream", "spaced_stream", "jump", "slider", "other"]
    rows = [Movement(k + 1, kinds[k % 5], 10.0 * k, 1.0, 2.0, 100.0 + k, 0.5, -0.5, 0.1, 0.2,
                     hover=float("nan") if k % 2 else 12.0, area_w_mm=85.0, play=k % 3) for k in range(12)]
    rows.append(Movement(99, "jump", 1.0, 2.0, 3.0, 4.0, float("nan"), 6.0, 7.0, 8.0))
    table = MovementTable.from_rows(rows)
    assert len(table) == len(rows) and table.i.dtype == np.int64 and table.play.dtype == np.int64
    assert table.along.dtype == np.float64
    for a, b in zip(table, rows):
        _same_row(a, b)
    _same_row(table[3], rows[3])
    assert len(table[table.kind == "jump"]) == sum(r.kind == "jump" for r in rows)
    assert len(table.of_kind("stream", "spaced_stream")) == sum(r.kind in ("stream", "spaced_stream") for r in rows)
    assert len(table[2:5]) == 3
    assert len(MovementTable.concat([table, table])) == 2 * len(rows)
    assert as_table(table) is table and len(as_table(rows)) == len(rows)
    empty = MovementTable.empty()
    assert len(empty) == 0 and list(empty) == [] and len(MovementTable.concat([])) == 0
    assert len(empty.of_kind("jump")) == 0 and len(MovementTable.from_rows([])) == 0
    marked = table.with_play(7)
    assert set(marked.play.tolist()) == {7} and table.play.tolist() == [r.play for r in rows]


def test_movements_from_columns_match_the_old_rows():
    from _reference import movements_from_rows
    rng = np.random.default_rng(5)
    n = 400
    times = np.cumsum(rng.choice([60.0, 100.0, 120.0, 130.0, 300.0], n))
    targets = rng.uniform(0, 400, (n, 2))
    targets[40] = targets[39]            # zero distance: skipped
    targets[100:105] = np.round(targets[100:105])
    cursor = targets + rng.normal(0, 8, (n, 2))
    cursor[10] = np.nan                  # a gap in the pen: skipped
    cursor[200, 1] = np.inf
    kinds = ["slider" if i % 7 == 3 else "circle" for i in range(n)]
    mm = np.array([0.0731, 0.0689])
    from hoveraim.metrics import movements_from
    got = movements_from(targets, times, cursor, 31.5, mm, kinds=kinds)
    want = movements_from_rows(targets, times, cursor, 31.5, mm, kinds=kinds)
    assert len(got) == len(want) > 300
    assert {m.kind for m in want} >= {"slider", "jump", "stream", "other"}
    for a, b in zip(got, want):
        _same_row(a, b)
    # by column, bit for bit
    for name in Movement.__dataclass_fields__:
        col = getattr(got, name)
        ref = np.array([getattr(m, name) for m in want])
        assert col.shape == ref.shape
        if col.dtype.kind == "f":
            assert np.array_equal(col, ref, equal_nan=True), name
        else:
            assert np.array_equal(col, ref), name
    assert len(movements_from(targets[:1], times[:1], cursor[:1], 30.0, mm)) == 0


def test_measured_entry_is_compact():
    import pickle

    from _reference import movements_from_rows
    from test_speedups import _noisy_play

    from hoveraim.metrics import _mm_per_osupx, cursor_at, movements
    log, rep, bm, s = _noisy_play()
    table = movements(log, s, bm)
    assert len(table) > 100
    times = np.array([o.time_ms for o in bm.objects])
    targets = np.array([[o.x, o.y] for o in bm.objects])
    old_rows = movements_from_rows(targets, times, cursor_at(log, s, times), bm.radius_osupx, _mm_per_osupx(log, s),
                                   kinds=[o.kind for o in bm.objects])  # what the cache held before: Movement rows
    assert len(old_rows) == len(table)
    assert len(pickle.dumps(table)) <= 0.5 * len(pickle.dumps(old_rows))


def test_ideal_area_of_a_table_equals_the_old_rows_version():
    from hoveraim.metrics import MovementTable
    rng = np.random.default_rng(8)
    rows = []
    for k in range(300):
        rows.append(Movement(k + 1, "jump" if k % 3 else "stream", float(rng.uniform(20, 400)), float(rng.uniform(1, 30)),
                             float(rng.uniform(1, 20)), 300.0, 0.0, 0.0, float(rng.normal(0, 2)), float(rng.normal(0, 2)),
                             area_w_mm=[85.0, 90.0, float("nan")][k % 3], area_h_mm=[58.0, 60.0, float("nan")][k % 3]))
    a = ideal_area(rows, 80.0, 55.0)
    b = ideal_area(MovementTable.from_rows(rows), 80.0, 55.0)
    assert repr(a) == repr(b)


def test_movement_table_pickles_and_comes_back_the_same():
    import pickle

    from hoveraim.metrics import MovementTable
    rows = [Movement(k + 1, ["jump", "stream"][k % 2], 10.0 + k, 1.0, 2.0, 100.0, 0.5 * k, -0.5, 0.1, 0.2,
                     hover=float("nan"), area_w_mm=85.0, area_h_mm=58.0, radius_osupx=30.0, play=3) for k in range(9)]
    for table in (MovementTable.from_rows(rows), MovementTable.empty(), MovementTable.from_rows(rows[:1])):
        back = pickle.loads(pickle.dumps(table))
        assert len(back) == len(table)
        for name in Movement.__dataclass_fields__:
            a, b = getattr(table, name), getattr(back, name)
            assert a.dtype.kind == b.dtype.kind and np.array_equal(a, b, equal_nan=a.dtype.kind == "f"), name
        assert a.dtype == b.dtype
