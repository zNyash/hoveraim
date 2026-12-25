import numpy as np
import pytest

from hoveraim.fit import BASE_DEFAULTS, PRESETS, fit, fit_presets, stop_errors


def _mock_eval(calls):
    def evaluate(params):
        calls.append(dict(params))
        hz = params["ShakeSmoothingHz"]
        return {"jitter_hold_mm": hz, "jitter_stream_mm": 0.0, "stop_error_osupx": 0.0,
                "lag_fast_ms": 1.0, "lag_slow_ms": 9.0 if hz < 2.0 else 5.0}
    return evaluate


def test_fit_rejects_sets_over_lag_budget():
    calls = []
    fitted, before, after = fit([], dict(BASE_DEFAULTS), evaluate=_mock_eval(calls))
    assert fitted["ShakeSmoothingHz"] >= 2.0
    assert after["lag_slow_ms"] <= 8.0
    assert any(c["ShakeSmoothingHz"] < 2.0 for c in calls)  # it did try lower values


def test_fit_never_touches_habit_strength_or_prediction():
    fitted, _, _ = fit([], dict(BASE_DEFAULTS), evaluate=_mock_eval([]))
    assert fitted["HabitStrength"] == 0
    assert fitted["PredictionEnabled"] is False
    assert fitted["PredictionMs"] == 0


def _lag_vs_hz_eval(calls):
    # heavier smoothing (lower Hz) = less jitter, more slow lag
    def evaluate(params):
        calls.append(dict(params))
        hz = params["ShakeSmoothingHz"]
        return {"jitter_hold_mm": hz, "jitter_stream_mm": 0.0, "stop_error_osupx": 0.0,
                "lag_fast_ms": 0.0, "lag_slow_ms": 20.0 / hz}
    return evaluate


def test_presets_respect_their_budgets():
    res = fit_presets([], dict(BASE_DEFAULTS), evaluate=_lag_vs_hz_eval([]))
    assert set(res) == set(PRESETS)
    hz = {name: res[name][0]["ShakeSmoothingHz"] for name in PRESETS}
    assert hz["stable"] < hz["balanced"] < hz["responsive"]
    for name, (fast, slow, *_) in PRESETS.items():
        m = res[name][1]
        assert m["lag_fast_ms"] <= fast and m["lag_slow_ms"] <= slow


def test_looser_presets_are_never_shakier():
    # a basin only a tight-budget search walks into: looser presets must still end up at least as steady
    from hoveraim.fit import objective

    def evaluate(params):
        hz, sr = params["ShakeSmoothingHz"], params["SpeedRelease"]
        jit = 1.0 if (4 <= hz <= 6.5 and sr >= 0.75) else 2.0 + hz / 10
        return {"jitter_hold_mm": jit, "lag_fast_ms": 0.0, "lag_slow_ms": 20.0 / hz}
    res = fit_presets([], dict(BASE_DEFAULTS), evaluate=evaluate)
    order = ["responsive", "balanced", "stable"]
    for tight, loose in zip(order, order[1:]):
        b = PRESETS[loose]
        assert objective(res[loose][1], b) <= objective(res[tight][1], b)


def test_presets_share_evaluations():
    calls = []
    fit_presets([], dict(BASE_DEFAULTS), evaluate=_lag_vs_hz_eval(calls))
    keys = [tuple(sorted((k, str(v)) for k, v in c.items())) for c in calls]
    assert len(keys) == len(set(keys))


def test_preset_with_no_feasible_setting_is_none():
    def evaluate(params):
        return {"jitter_hold_mm": 1.0, "lag_fast_ms": 99.0, "lag_slow_ms": 99.0}
    res = fit_presets([], dict(BASE_DEFAULTS), evaluate=evaluate)
    assert all(res[name] == (None, {}) for name in PRESETS)


def test_presets_never_touch_habit_strength_or_prediction():
    res = fit_presets([], dict(BASE_DEFAULTS, HabitStrength=0.3, PredictionMs=2.0), evaluate=_lag_vs_hz_eval([]))
    for params, _ in res.values():
        assert params["HabitStrength"] == 0.3
        assert params["PredictionMs"] == 2.0
        assert params["PredictionEnabled"] is False


def test_score_stop_error():
    # cursor slows to a stop 5 osu!px past the circle centre at the hit time
    t = np.arange(0, 1000, 1.0)
    target = np.array([300.0, 200.0])
    x = np.where(t < 500, 100 + 205 * (1 - np.exp(-(t / 100))), 305.0)
    cursor = np.column_stack([x, np.full_like(t, 200.0)])
    errs = stop_errors(t, cursor, np.array([target]), np.array([500.0]))
    assert errs[0] == pytest.approx(5.0, abs=0.5)


def test_base_defaults_match_csharp():
    from hoveraim.fit import DEFAULT_SIM, sim_defaults
    if not DEFAULT_SIM.exists():
        pytest.skip("HoverAim.Sim not built (dotnet build -c Release)")
    cs = sim_defaults()
    assert cs.keys() == BASE_DEFAULTS.keys()
    for k, v in BASE_DEFAULTS.items():
        assert cs[k] == (pytest.approx(v) if isinstance(v, float) else v), k


def test_evaluator_scores_synthetic_play_with_real_sim(tmp_path):
    from hoveraim.fit import DEFAULT_SIM, make_evaluator
    if not DEFAULT_SIM.exists():
        pytest.skip("HoverAim.Sim not built")
    from test_cli import _osu_dir
    from hoveraim.cli import analyze
    res = analyze(*_osu_dir(tmp_path))
    m = make_evaluator(res.good_plays)(dict(BASE_DEFAULTS))
    # the synthetic path peaks near 60 mm/s: no jump-speed samples. The defaults are the "stable" preset's
    # measured values, so slow lag must meet that preset's 15 ms budget.
    assert np.isnan(m["lag_fast_ms"])
    assert 0 < m["lag_slow_ms"] <= 15.0
    assert np.isfinite(m["jitter_hold_mm"])
    assert "stream_shape_mm" in m


def test_stop_error_ignores_brief_pauses_mid_jump():
    # a jerky cursor (moves 4 ms, holds 4 ms, like 133 Hz reports) must not "stop" mid-jump
    t = np.arange(0, 1000, 1.0)
    target = np.array([300.0, 200.0])
    smooth_x = np.where(t < 500, 100 + 205 * (1 - np.exp(-(t / 100))), 305.0)
    held = (t.astype(int) % 8) >= 4
    x = smooth_x.copy()
    for i in np.flatnonzero(held):
        x[i] = x[i - 1]
    cursor = np.column_stack([x, np.full_like(t, 200.0)])
    errs = stop_errors(t, cursor, np.array([target]), np.array([500.0]))
    assert errs[0] == pytest.approx(5.0, abs=1.0)


def test_evaluator_lag_is_what_smoothing_adds(tmp_path):
    # with smoothing switched off the filter only glides between reports: that is the zero point
    from hoveraim.fit import DEFAULT_SIM, PASSTHROUGH, make_evaluator
    if not DEFAULT_SIM.exists():
        pytest.skip("HoverAim.Sim not built")
    from test_cli import _osu_dir
    from hoveraim.cli import analyze
    res = analyze(*_osu_dir(tmp_path))
    ev = make_evaluator(res.good_plays)
    assert abs(ev(dict(BASE_DEFAULTS, **PASSTHROUGH))["lag_slow_ms"]) < 0.5
    assert ev(dict(BASE_DEFAULTS))["lag_slow_ms"] > 0.5


def test_objective_weighs_each_steadiness_measure_against_smoothing_off():
    from hoveraim.fit import objective
    m = {"stream_wobble_mm": 0.1, "off_stream_wobble_mm": 0.2, "jitter_hold_mm": 0.0025, "off_jitter_hold_mm": 0.005,
         "stop_error_osupx": 10.0, "off_stop_error_osupx": 10.0, "lag_fast_ms": 0.0, "lag_slow_ms": 0.0}
    assert objective(m) == pytest.approx(0.5 + 0.5 + 1.0)
    # lag along the path and sideways stream shake are reported, not scored
    assert objective(dict(m, stream_shape_mm=5.0, jitter_stream_mm=3.0)) == objective(m)
    assert objective(dict(m, lag_slow_ms=99.0)) == np.inf


def _heavier_is_steadier(params):
    """Lower Hz / release = heavier: steadier, more lag, and more rounding-off along the path."""
    hz, sr = params["ShakeSmoothingHz"], params["SpeedRelease"]
    heavy = 1.0 / hz + 0.2 / (sr + 0.5)
    return {"stream_wobble_mm": 0.01 / (1 + 5 * heavy), "jitter_hold_mm": 0.004 / (1 + 5 * heavy),
            "stop_error_osupx": 8.0 + 1.0 / (1 + heavy), "stream_shape_mm": 0.5 * heavy,
            "off_stream_wobble_mm": 0.01, "off_jitter_hold_mm": 0.004, "off_stop_error_osupx": 9.0,
            "lag_fast_ms": 6.0 * heavy, "lag_slow_ms": 24.0 * heavy}


def test_presets_go_as_heavy_as_their_lag_budget_allows():
    from hoveraim.fit import SEARCH
    assert SEARCH["ShakeSmoothingHz"][1] >= 20 and SEARCH["SpeedRelease"][1] >= 3
    res = fit_presets([], dict(BASE_DEFAULTS), evaluate=_heavier_is_steadier)
    heavy = {}
    for name, (fast, slow, *_) in PRESETS.items():
        params, m = res[name]
        assert params is not None, name
        assert m["lag_fast_ms"] <= fast and m["lag_slow_ms"] <= slow
        heavy[name] = m["lag_slow_ms"]
        # close to the budget: lighter settings would be shakier, and nothing stops it but the budget
        assert m["lag_fast_ms"] > 0.8 * fast or m["lag_slow_ms"] > 0.8 * slow, name
    assert heavy["stable"] > heavy["balanced"] > heavy["responsive"]
    assert res["stable"][1]["stream_wobble_mm"] < res["balanced"][1]["stream_wobble_mm"] \
        < res["responsive"][1]["stream_wobble_mm"]


def test_unmeasured_lag_counts_as_over_budget():
    from hoveraim.fit import objective
    ok = {"jitter_hold_mm": 1.0, "lag_fast_ms": 0.5, "lag_slow_ms": 1.0}
    assert np.isfinite(objective(ok))
    assert objective(dict(ok, lag_fast_ms=float("nan"))) == np.inf
    assert objective(dict(ok, lag_slow_ms=float("nan"))) == np.inf


def test_presets_budget_end_of_jump_lag():
    from hoveraim.fit import LAG_KEYS, objective
    assert LAG_KEYS == ("lag_fast_ms", "lag_slow_ms", "lag_decel_ms", "lag_start_ms")
    assert {n: b[2] for n, b in PRESETS.items()} == {"responsive": 2.0, "balanced": 5.0, "stable": 10.0}
    m = {"jitter_hold_mm": 1.0, "lag_fast_ms": 0.5, "lag_slow_ms": 1.0, "lag_decel_ms": 3.0}
    assert objective(m, PRESETS["responsive"]) == np.inf
    assert np.isfinite(objective(m, PRESETS["balanced"]))


def _braking_helps(params):
    """Braking steadies the stop and costs lag only at the end of a jump."""
    hz, sr, bw = params["ShakeSmoothingHz"], params["SpeedRelease"], params["BrakingWeight"]
    heavy = 1.0 / hz + 0.2 / (sr + 0.5)
    steady = 1 + 5 * heavy + bw
    return {"stream_wobble_mm": 0.01 / steady, "jitter_hold_mm": 0.004 / steady, "stop_error_osupx": 8.0,
            "lag_fast_ms": 6.0 * heavy, "lag_slow_ms": 24.0 * heavy, "lag_decel_ms": 6.0 * heavy + 2.5 * bw}


def test_braking_is_held_back_by_the_end_of_jump_budget():
    res = fit_presets([], dict(BASE_DEFAULTS), evaluate=_braking_helps)
    bw = {n: res[n][0]["BrakingWeight"] for n in PRESETS}
    for name, budget in PRESETS.items():
        assert res[name][1]["lag_decel_ms"] <= budget[2]
    assert bw["responsive"] < 1.0 and bw["responsive"] <= bw["balanced"] <= bw["stable"]


def _jumps(n=6, dist=60.0, move_s=0.2, rest_s=0.4, hz=133.0):
    """Back-and-forth jumps along x (minimum-jerk, `move_s` long) with `rest_s` holds between them, sampled at
    `hz`. Returns raw_t, raw_mm, the wall times each jump starts and when it should land (its hit time)."""
    period = move_s + rest_s
    t = np.arange(0.0, n * period + 0.5, 1.0 / hz)
    x = np.zeros(len(t))
    starts, hits = [], []
    for k in range(n):
        t0 = 0.3 + k * period
        starts.append(t0)
        hits.append(t0 + move_s)
        tau = np.clip((t - t0) / move_s, 0, 1)
        step = dist * (10 * tau**3 - 15 * tau**4 + 6 * tau**5)
        x = np.where(t >= t0, (dist * (k % 2) + (step if k % 2 == 0 else -step)), x)
    return t, np.column_stack([x, np.zeros(len(t))]), np.array(starts), np.array(hits)


def test_lag_decel_measures_the_final_approach_of_jumps():
    from hoveraim.fit import lag_decel_ms
    raw_t, raw, starts, hits = _jumps()
    t = np.arange(raw_t[0], raw_t[-1], 0.001)
    x = np.interp(t, raw_t, raw[:, 0])
    late = np.column_stack([np.interp(t - 0.006, t, x), np.zeros(len(t))])  # the output trails by 6 ms
    assert lag_decel_ms(t, late, raw_t, raw, starts, hits, 150.0) == pytest.approx(6.0, abs=1.0)


def test_jump_end_mask_covers_slow_final_approach_and_leaves_out_streams_and_holds():
    from hoveraim.fit import _jump_end_mask, _raw_motion
    raw_t, raw, starts, hits = _jumps(n=2)
    # after the jumps: a stream (wiggling at ~100 mm/s, no jump target in it), then a hold
    t_end = raw_t[-1]
    st = np.arange(t_end, t_end + 1.0, 1 / 133.0)[1:]
    sx = raw[-1, 0] + 3.0 * np.sin(2 * np.pi * 6 * (st - t_end))
    hold_t = np.arange(st[-1], st[-1] + 0.5, 1 / 133.0)[1:]
    raw_t = np.concatenate([raw_t, st, hold_t])
    raw = np.vstack([raw, np.column_stack([sx, np.zeros(len(st))]),
                     np.column_stack([np.full(len(hold_t), sx[-1]), np.zeros(len(hold_t))])])
    t = np.arange(raw_t[0], raw_t[-1], 0.001)
    pos, vel, sp, acc = _raw_motion(t, raw_t, raw)
    m = _jump_end_mask(t, sp, acc, starts, hits, 150.0)
    for a, h in zip(starts, hits):
        w = (t >= a) & (t <= h + 0.05)
        peak = np.flatnonzero(w)[np.argmax(sp[w])]
        approach = w & (t > t[peak]) & (sp > 25) & (sp < 140) & (acc < -2000)
        assert approach.sum() > 10 and m[approach].all()  # the slow end of the jump is in
        assert not m[w & (t < t[peak])].any()  # speeding up is not
    assert not m[(sp <= 20) | (sp > 150)].any()  # only the final approach, not jump speeds or standing still
    assert not m[t > hits[-1] + 0.05].any()  # nothing from the stream or the hold after the jumps


def _sim_jump_lag(tmp_path, params_list):
    from conftest import write_haim
    from hoveraim.fit import DEFAULT_SIM, _decel_mask, _jump_end_mask, _lag, _raw_motion, run_sim
    from hoveraim.haimlog import UNIX_EPOCH_TICKS
    raw_t, raw, starts, hits = _jumps(n=10, dist=50.0, move_s=0.18)
    upmm = 100.0  # the default test header: 15200 units over 152 mm
    t0 = 1.8e9
    recs = [(int(round((t0 + t) * 1e7)) + UNIX_EPOCH_TICKS, float(x * upmm + 2000), float(y * upmm + 2000), 0, 1, 255)
            for t, (x, y) in zip(raw_t, raw)]
    log = write_haim(tmp_path / "j.haim", recs)
    out = []
    for p in params_list:
        st, su = run_sim(DEFAULT_SIM, log, p, t0 + raw_t[0], t0 + raw_t[-1])
        k = (st > t0 + 0.2) & (st < t0 + raw_t[-1] - 0.2)
        t, mm = st[k] - t0, (su[k] - 2000) / upmm
        pos, vel, sp, acc = _raw_motion(t, raw_t, raw)
        out.append((_lag(pos, vel, sp, mm, _jump_end_mask(t, sp, acc, starts, hits, 150.0)),
                    _lag(pos, vel, sp, mm, _decel_mask(sp, acc, 150.0))))
    return out


def test_braking_shows_up_as_jump_end_lag(tmp_path):
    from hoveraim.fit import DEFAULT_SIM, PASSTHROUGH
    if not DEFAULT_SIM.exists():
        pytest.skip("HoverAim.Sim not built")
    base = dict(BASE_DEFAULTS, ShakeSmoothingHz=6.0, SpeedRelease=0.2)
    off, bw0, bw4 = _sim_jump_lag(tmp_path, [dict(base, **PASSTHROUGH), dict(base, BrakingWeight=0.0),
                                             dict(base, BrakingWeight=4.0)])
    new_cost = (bw4[0] - off[0]) - (bw0[0] - off[0])
    old_cost = (bw4[1] - off[1]) - (bw0[1] - off[1])
    assert new_cost > 2.0  # heavy braking clearly costs lag as the jump ends...
    assert new_cost > 3 * abs(old_cost)  # ...which the jump-speed-only measure barely saw


def test_overshoot_is_how_far_past_the_rest_point_the_landing_went():
    from hoveraim.fit import overshoots_mm
    t = np.arange(0, 0.4, 0.001)
    # lands at 50 mm along a diagonal, swings 2 mm past it, then settles back
    s = np.where(t < 0.2, 52 * np.sin(np.pi / 2 * t / 0.2), 50 + 2 * np.exp(-(t - 0.2) / 0.02))
    u = np.array([0.6, 0.8])
    mm = s[:, None] * u
    rest = np.array([350])
    assert overshoots_mm(mm, rest, np.array([[100, 400]]))[0] == pytest.approx(2.0, abs=0.05)
    creep = (50 * (1 - np.exp(-t / 0.05)))[:, None] * u  # comes in without passing the rest point
    assert overshoots_mm(creep, rest, np.array([[100, 400]]))[0] == pytest.approx(0.0, abs=0.05)
    assert np.isnan(overshoots_mm(mm, np.array([-1]), np.array([[100, 400]]))[0])  # no rest point
    assert np.isnan(overshoots_mm(mm, rest, np.array([[349, 400]]))[0])  # barely moved: no direction


def test_smoothing_is_searched_on_a_log_scale_with_fine_last_steps():
    from hoveraim.fit import SEARCH, _candidates, _narrow
    lo, hi = SEARCH["ShakeSmoothingHz"]
    c = _candidates("ShakeSmoothingHz", lo, hi, 5)
    assert c[0] == pytest.approx(lo) and c[-1] == pytest.approx(hi) and len(c) >= 7
    assert np.allclose(c[1:] / c[:-1], c[1] / c[0])  # evenly spaced ratios
    for cur in (5.8, 18.8):
        r = (lo, hi)
        for _ in range(2):  # the third pass searches this range
            r = _narrow("ShakeSmoothingHz", cur, *r)
            assert r[0] <= cur <= r[1]
        last = _candidates("ShakeSmoothingHz", *r, 5)
        assert np.max(last[1:] / last[:-1]) < 1.15
    sr = _candidates("SpeedRelease", 0.0, 1.0, 5)
    assert np.allclose(sr, np.linspace(0.0, 1.0, 5))
    assert _narrow("SpeedRelease", 0.5, 0.0, 1.0) == pytest.approx((0.25, 0.75))


# ---------- habit curve ----------

def test_habit_groups_equal_count():
    from hoveraim.fit import habit_groups
    d = np.random.default_rng(0).uniform(12, 66, 3000)
    edges = habit_groups(d)
    assert len(edges) == 9
    k = np.searchsorted(edges[1:-1], d, "right")
    counts = np.bincount(k, minlength=8)
    assert len(counts) == 8 and counts.max() - counts.min() <= 1
    assert len(habit_groups(d[:500])) == 2  # one group
    assert len(habit_groups(d[:299])) == 0  # too few: no fit


def _habit_play(short_px=5.0):
    """A map of long jumps and a filter output that lands `short_px` osu!px short of every jump target, along
    the jump, at its hit time. Returns (play, sim_t, sim_units)."""
    from hoveraim.analyze import Play
    from hoveraim.beatmap import Beatmap, HitObject
    from hoveraim.mapping import Playfield
    from hoveraim.sync import PlaySync
    from synth import START, make_play, osu_to_units
    log, _ = make_play()
    rng = np.random.default_rng(3)
    times = np.arange(2000.0, 56000.0, 600.0)
    xs = np.where(np.arange(len(times)) % 2 == 0, 60.0, 452.0) + rng.uniform(-30, 30, len(times))
    ys = rng.uniform(40, 340, len(times))
    bm = Beatmap([HitObject(float(t), float(x), float(y), "circle") for t, x, y in zip(times, xs, ys)], 4.0)
    sync = PlaySync(None, None, START.timestamp(), 1.0, 0.137, 0.0, Playfield(2.25, 384.0, 130.0), 0.0, True)
    play = Play(None, None, log, bm, sync, song_range=(0.0, 58000.0))
    pts = np.column_stack([xs, ys])
    land = pts.copy()
    d = pts[1:] - pts[:-1]
    land[1:] = pts[1:] - short_px * d / np.linalg.norm(d, axis=1)[:, None]
    w0, w1 = sync.wall_of_song([0.0, 58000.0])
    t = np.arange(w0 - 0.5, w1 + 0.5, 0.001)
    song = (t - START.timestamp() - 0.137) * 1000.0
    kt = np.repeat(times, 2) + np.tile([-20.0, 20.0], len(times))  # rests on each landing point around its hit
    cur = np.column_stack([np.interp(song, kt, np.repeat(land[:, j], 2)) for j in range(2)])
    return play, t, osu_to_units(cur)


def test_score_habit_sums():
    from hoveraim.fit import PlayPre, habit_errors, habit_groups, score
    play, t, units = _habit_play()
    pre = PlayPre(play)
    assert len(pre.jump_hand_mm) == len(pre.jump_targets) > 50
    assert np.all((pre.jump_hand_mm > 20) & (pre.jump_hand_mm < 60))
    assert np.allclose(np.linalg.norm(pre.jump_dir, axis=1), 1.0)
    edges = habit_groups(pre.jump_hand_mm[pre.jump_in_play], max_points=3, min_per=10)
    assert len(edges) == 4
    m = score(t, units, play, pre, edges=edges)
    assert sum(m[f"habit_n_{k}"] for k in range(3)) == pre.jump_in_play.sum()
    assert np.allclose(habit_errors(m), -5.0, atol=0.05)
    # only the first half simulated: the jumps it has no output for are left out, not counted as 0
    half = t < t[0] + 30.0
    m2 = score(t[half], units[half], play, pre, edges=edges)
    n2 = sum(m2[f"habit_n_{k}"] for k in range(3))
    assert 0 < n2 < pre.jump_in_play.sum()
    assert np.allclose(habit_errors(m2)[np.isfinite(habit_errors(m2))], -5.0, atol=0.05)
    assert not any(k.startswith("habit_") for k in score(t, units, play, pre))  # no edges, no habit keys


def test_combine_sums_habit_keys():
    from types import SimpleNamespace

    from hoveraim.fit import Evaluator, habit_errors
    a = {"jitter_hold_mm": 1.0, "lag_fast_ms": 2.0, "habit_sum_0": -20.0, "habit_n_0": 10.0}
    b = {"jitter_hold_mm": 3.0, "lag_fast_ms": 4.0, "habit_sum_0": -30.0, "habit_n_0": 30.0}
    base = [{"lag_fast_ms": 1.0, "habit_sum_0": 99.0, "habit_n_0": 1.0}] * 2
    out = Evaluator._combine(SimpleNamespace(_baseline=base), [a, b])
    assert out["habit_sum_0"] == -50.0 and out["habit_n_0"] == 40.0
    assert habit_errors(out)[0] == pytest.approx(-1.25)
    assert out["jitter_hold_mm"] == pytest.approx(2.0) and out["lag_fast_ms"] == pytest.approx(2.0)


def _linear_habit_eval(a, calls=None):
    """Group k lands a[k] osu!px off with the curve flat at 1; each +1 on its point's multiplier (more braking)
    lands it 10 osu!px shorter."""
    def evaluate(params):
        if calls is not None:
            calls.append(params)
        assert params["HabitStrength"] == 1.0
        assert len(params["_HabitEdges"]) == len(a) + 1
        h = [p["Multiplier"] for p in params["HabitCurve"]]
        out = {"jitter_hold_mm": 1.0}
        for k, ak in enumerate(a):
            out[f"habit_sum_{k}"] = 100.0 * (ak - 10.0 * (h[k] - 1.0))
            out[f"habit_n_{k}"] = 100.0
        return out
    return evaluate


EDGES4 = np.array([10.0, 18.0, 24.0, 33.0, 66.0])
MEDS4 = np.array([15.0, 21.0, 28.0, 41.0])


def test_sim_fit_finds_zero_crossing():
    from hoveraim.fit import fit_habit_curve_sim
    calls = []
    info = {}
    curve = fit_habit_curve_sim(_linear_habit_eval([-5.0] * 4, calls), EDGES4, MEDS4,
                                dict(BASE_DEFAULTS, BrakingWeight=1.5), info=info)
    assert [p["TravelMm"] for p in curve] == list(MEDS4)
    assert all(p["Multiplier"] == pytest.approx(0.5, abs=0.05) for p in curve)
    assert len(calls) <= 12  # 9 sweep values and at most 3 refinement curves
    assert len(info["sweep"]) == 9 and info["errors"].shape == (9, 4)
    assert info["errors"][4] == pytest.approx([-5.0] * 4)  # the flat x1 curve


def test_sim_fit_clips_to_range():
    from hoveraim.fit import fit_habit_curve_sim
    curve = fit_habit_curve_sim(_linear_habit_eval([-30.0, -30.0, 30.0, 30.0]), EDGES4, MEDS4, dict(BASE_DEFAULTS))
    # 0, 0, 2, 2 before smoothing pulls the two interior points toward their neighbours
    assert [p["Multiplier"] for p in curve] == pytest.approx([0.0, 0.5, 1.5, 2.0])
    # all short, all long: smoothing has nothing to pull them with
    assert all(p["Multiplier"] == 0.0 for p in fit_habit_curve_sim(_linear_habit_eval([-30.0] * 4), EDGES4, MEDS4,
                                                                   dict(BASE_DEFAULTS)))
    assert all(p["Multiplier"] == 2.0 for p in fit_habit_curve_sim(_linear_habit_eval([30.0] * 4), EDGES4, MEDS4,
                                                                   dict(BASE_DEFAULTS)))


def test_sim_fit_smooths_interior_points():
    from hoveraim.fit import fit_habit_curve_sim
    # alone each point would go to 0.5, 1.0, 1.5, 1.0: interior ones are pulled toward their neighbours
    curve = fit_habit_curve_sim(_linear_habit_eval([-5.0, 0.0, 5.0, 0.0]), EDGES4, MEDS4, dict(BASE_DEFAULTS))
    m = [p["Multiplier"] for p in curve]
    assert m == pytest.approx([0.5, 0.25 * 0.5 + 0.5 * 1.0 + 0.25 * 1.5, 0.25 * 1.0 + 0.5 * 1.5 + 0.25 * 1.0, 1.0])


def test_sim_fit_too_few_jumps_flat():
    from hoveraim.fit import FLAT_CURVE, fit_habit_curve_sim
    calls = []
    curve = fit_habit_curve_sim(_linear_habit_eval([], calls), np.zeros(0), np.zeros(0), dict(BASE_DEFAULTS))
    assert curve == FLAT_CURVE == [{"TravelMm": 0.0, "Multiplier": 1.0}, {"TravelMm": 200.0, "Multiplier": 1.0}]
    assert calls == []


def test_habit_fit_params():
    from hoveraim.fit import habit_fit_params
    base = dict(BASE_DEFAULTS)
    stable = dict(base, ShakeSmoothingHz=3.0, BrakingWeight=1.5)
    p = habit_fit_params(base, {"stable": (stable, {})})
    assert p == dict(stable, HabitStrength=1.0)
    for presets in ({"stable": (None, {})}, {"stable": (dict(stable, BrakingWeight=0.0), {})}, {}):
        assert habit_fit_params(base, presets) == dict(base, BrakingWeight=1.0, HabitStrength=1.0)


def test_fit_phases_are_timed():
    from hoveraim.fit import fit_habit_curve_sim
    from hoveraim.progress_line import Progress
    pr = Progress(out=None)
    fit_presets([], dict(BASE_DEFAULTS), evaluate=_lag_vs_hz_eval([]), progress=pr)
    fit_habit_curve_sim(_linear_habit_eval([-5.0] * 4), EDGES4, MEDS4, dict(BASE_DEFAULTS), progress=pr)
    pr.finish()
    names = [r["phase"] for r in pr.timings()]
    assert names == ["responsive", "balanced", "stable", "habit sweep", "habit refine"]


def test_workers_report_each_result_to_the_parent():
    from hoveraim.fit import _Workers
    seen = []
    w = _Workers(2, ([], [], None, None))
    try:
        out = w.run([(k % 2, abs, (-k,)) for k in range(5)], on_result=seen.append)
    finally:
        w.close()
    assert out == [0, 1, 2, 3, 4] and sorted(seen) == [0, 1, 2, 3, 4]


# ---------- sample search ----------

def _fake_plays(n_maps=40, per_map=3, seed=0):
    """Plays with made-up maps: varied stream share, jump count and length; several plays per map."""
    from types import SimpleNamespace

    from hoveraim.beatmap import Beatmap, HitObject
    rng = np.random.default_rng(seed)
    plays = []
    for m in range(n_maps):
        stream = rng.uniform(0, 0.9)
        objs, t, x = [], 1000.0, 100.0
        for _ in range(int(rng.integers(100, 600))):
            if rng.random() < stream:
                t += 100.0
                x = x + 20.0 if x < 400 else 100.0
            else:
                t += 400.0
                x = 100.0 if x > 250 else 400.0
            objs.append(HitObject(t, x, 192.0, "circle"))
        bm = Beatmap(objs, 4.0, title=f"map{m}")
        for k in range(per_map):
            end = objs[-1].time_ms * (1.0 - 0.3 * k / per_map)
            plays.append(SimpleNamespace(beatmap=bm, song_range=(0.0, end), replay=SimpleNamespace(beatmap_md5=f"{m:032d}"),
                                         tosu=None, name=f"p{m}-{k}"))
    return plays


def test_pick_sample_is_deterministic_capped_and_covers_extremes():
    from hoveraim.fit import _play_features, pick_sample
    plays = _fake_plays()
    a = pick_sample(plays)
    assert len(a) == 28 and len(set(a)) == 28
    assert a == pick_sample(list(plays))
    maps = [plays[i].replay.beatmap_md5 for i in a]
    assert max(maps.count(m) for m in maps) <= 2
    assert len(set(maps)) == 28  # distinct maps first: there are 40
    f = np.array([_play_features(p) for p in plays])  # stream share, jumps, length
    assert int(np.argmax(f[:, 2])) in a and int(np.argmax(f[:, 0])) in a
    few = _fake_plays(n_maps=10)  # 30 plays on 10 maps: at most 2 each
    b = pick_sample(few)
    assert len(b) == 20
    assert max([few[i].replay.beatmap_md5 for i in b].count(m) for m in {few[i].replay.beatmap_md5 for i in b}) <= 2


class _SampleEval:
    """lag grows with heavier smoothing; on all plays it is 15% higher than on the sample, so the sample's best
    setting can be over budget on all plays. heavy_only: 15% higher only below 8 Hz."""

    def __init__(self, n, heavy_only=False):
        self.n = n
        self.heavy_only = heavy_only
        self.subsets = []
        self.full_calls = []

    def _m(self, p, factor):
        hz = p["ShakeSmoothingHz"]
        return {"jitter_hold_mm": hz, "lag_fast_ms": 0.0, "lag_slow_ms": factor * 20.0 / hz, "lag_decel_ms": 0.0}

    def many(self, plist, plays=None):
        if plays is None:
            self.full_calls.append(list(plist))
        return [self._m(p, 1.0 if plays is not None or (self.heavy_only and p["ShakeSmoothingHz"] >= 8) else 1.15)
                for p in plist]

    def __call__(self, p):
        return self.many([p])[0]

    def subset(self, idx):
        self.subsets.append(list(idx))
        ev = self

        class Sub:
            def many(self, plist):
                return ev.many(plist, plays=idx)

            def __call__(self, p):
                return ev.many([p], plays=idx)[0]
        return Sub()


def test_sample_search_confirms_on_all_plays():
    from hoveraim.fit import objective
    plays = _fake_plays()
    ev = _SampleEval(len(plays))
    res = fit_presets(plays, dict(BASE_DEFAULTS), evaluate=ev)
    assert len(ev.subsets) == 1 and len(ev.subsets[0]) == 28
    assert len(ev.full_calls) == 2  # calibration (two settings) and one confirm batch on all plays
    assert len(ev.full_calls[0]) == 2
    assert len(ev.full_calls[1]) <= 3  # each preset's best first: all of them meet their budgets
    for name, budget in PRESETS.items():
        params, m = res[name]
        assert params is not None, name
        assert m["lag_slow_ms"] == pytest.approx(1.15 * 20.0 / params["ShakeSmoothingHz"])  # all-plays metrics
        assert np.isfinite(objective(m, budget)), name
    # lag is 15% higher on all plays: calibrated on two settings, the sample search aims for 4.0 ms on all plays
    # (5.75 Hz), not 4.0 ms on the sample (5 Hz, over budget on all plays), and not the lightest fallback (20 Hz)
    assert 5.75 * 0.999 < res["responsive"][0]["ShakeSmoothingHz"] < 7.0


def test_no_sampling_with_40_plays_or_fewer():
    plays = _fake_plays(n_maps=20, per_map=2)
    ev = _SampleEval(len(plays))
    fit_presets(plays, dict(BASE_DEFAULTS), evaluate=ev)
    assert ev.subsets == []


def test_sim_fit_without_crossing_takes_the_end_closest_to_zero():
    from hoveraim.fit import _zero_crossing
    xs = np.linspace(0, 2, 9)
    # all short, a little noisy, slightly closer to 0 in the middle than at either end: the low end wins (spec)
    e = np.array([-9.54, -9.52, -9.52, -9.52, -9.54, -9.57, -9.61, -9.66, -9.72])
    assert _zero_crossing(xs, e) == 0.0
    assert _zero_crossing(xs, -e[::-1]) == 2.0
    assert _zero_crossing(xs, np.linspace(-1, 1, 9)) == pytest.approx(1.0)


def test_confirm_falls_back_to_the_next_candidate():
    from hoveraim.fit import objective
    plays = _fake_plays()
    ev = _SampleEval(len(plays), heavy_only=True)  # calibration under-corrects heavy settings
    res = fit_presets(plays, dict(BASE_DEFAULTS), evaluate=ev)
    assert len(ev.full_calls) == 3  # calibration, the best of each preset, then the rest for the ones that failed
    for name, budget in PRESETS.items():
        params, m = res[name]
        assert params is not None and np.isfinite(objective(m, budget)), name


def _start_track(delay_s=0.0, hz=1000.0):
    """Pen still 0.3 s, then a smooth 30 mm move over 0.15 s, then still. Cursor = pen delayed by delay_s."""
    t = np.arange(0, 1.0, 1 / hz)
    u = np.clip((t - 0.3) / 0.15, 0, 1)
    x = 30.0 * (10 * u**3 - 15 * u**4 + 6 * u**5)
    raw = np.column_stack([x, np.zeros_like(x)])
    cur = np.column_stack([np.interp(t - delay_s, t, x), np.zeros_like(x)])
    return t, raw, cur


def test_start_lag_measures_a_known_delay():
    from hoveraim.fit import _start_lag, _starts_prep
    t, raw, cur = _start_track(0.008)
    prep = _starts_prep(t, raw, t[0], t[-1])
    assert prep and len(prep) == 1
    assert abs(_start_lag(prep, t, cur) - 8.0) < 1.0


def test_start_lag_works_at_133_hz():
    from hoveraim.fit import _start_lag, _starts_prep
    t, raw, cur = _start_track(0.008, hz=133.0)
    prep = _starts_prep(t, raw, t[0], t[-1])
    assert prep and abs(_start_lag(prep, t, cur) - 8.0) < 8.0  # one report gap of resolution


def test_no_starts_when_the_pen_never_leaves_rest():
    from hoveraim.fit import _start_lag, _starts_prep
    t = np.arange(0, 1.0, 0.001)
    raw = np.column_stack([0.05 * np.sin(2 * np.pi * 9 * t), np.zeros_like(t)])
    assert _starts_prep(t, raw, t[0], t[-1]) is None
    assert np.isnan(_start_lag(None, t, raw))


def test_a_start_too_close_to_the_end_is_skipped():
    from hoveraim.fit import _starts_prep
    t, raw, _ = _start_track()
    cut = t < 0.42  # the move starts at 0.3 s: less than 200 ms of track after it
    assert _starts_prep(t[cut], raw[cut], t[0], t[cut][-1]) is None


def test_presets_budget_jump_start_lag():
    from hoveraim.fit import LAG_KEYS, objective
    assert LAG_KEYS[3] == "lag_start_ms"
    assert {n: b[3] for n, b in PRESETS.items()} == {"responsive": 4.0, "balanced": 7.0, "stable": 10.0}
    m = {"jitter_hold_mm": 1.0, "lag_fast_ms": 0.5, "lag_slow_ms": 1.0, "lag_decel_ms": 1.0, "lag_start_ms": 8.0}
    assert objective(m, PRESETS["balanced"]) == np.inf
    assert np.isfinite(objective(m, PRESETS["stable"]))


def test_no_jump_starts_anywhere_limits_nothing():
    from hoveraim.fit import Evaluator, objective
    ms = [{"jitter_hold_mm": 1.0, "lag_fast_ms": 0.5, "lag_slow_ms": 1.0, "lag_decel_ms": 1.0,
           "lag_start_ms": float("nan")} for _ in range(3)]
    base = [{"jitter_hold_mm": 2.0, "lag_fast_ms": 0.0, "lag_slow_ms": 0.0, "lag_decel_ms": 0.0,
             "lag_start_ms": float("nan")} for _ in range(3)]
    out = Evaluator._combine(object.__new__(Evaluator), ms, base)
    assert "lag_start_ms" not in out
    assert np.isfinite(objective(out, PRESETS["responsive"]))
