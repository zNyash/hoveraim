import numpy as np
import pytest

from _test_only import fit
from hoveraim.fit import BASE_DEFAULTS, PRESETS, fit_presets, stop_errors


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


def test_fit_never_touches_prediction():
    fitted, _, _ = fit([], dict(BASE_DEFAULTS), evaluate=_mock_eval([]))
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


def test_presets_never_touch_prediction():
    res = fit_presets([], dict(BASE_DEFAULTS, PredictionMs=2.0), evaluate=_lag_vs_hz_eval([]))
    for params, _ in res.values():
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
    from _test_only import lag_decel_ms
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
    from _test_only import _decel_mask, _lag, run_sim
    from hoveraim.fit import DEFAULT_SIM, _jump_end_mask, _raw_motion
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


def test_fit_phases_are_timed():
    from hoveraim.progress_line import Progress
    pr = Progress(out=None)
    fit_presets([], dict(BASE_DEFAULTS), evaluate=_lag_vs_hz_eval([]), progress=pr)
    pr.finish()
    names = [r["phase"] for r in pr.timings()]
    assert names == ["responsive", "balanced", "stable"]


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
    # calibration (two settings), then at most one confirm batch per preset on all plays: the best of its two
    # searches (braking free and braking off); all of them meet their budgets, so nothing falls back
    assert len(ev.full_calls[0]) == 2
    assert len(ev.full_calls) <= 1 + len(PRESETS)
    assert all(len(c) <= 2 for c in ev.full_calls[1:])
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


def test_confirm_falls_back_to_the_next_candidate():
    from hoveraim.fit import objective
    plays = _fake_plays()
    ev = _SampleEval(len(plays), heavy_only=True)  # calibration under-corrects heavy settings
    res = fit_presets(plays, dict(BASE_DEFAULTS), evaluate=ev)
    # calibration, the best of each preset (one batch per preset; stable's best was measured already), then one
    # more batch with the rest for stable, whose best failed
    assert [len(c) for c in ev.full_calls][:3] == [2, 1, 1] and len(ev.full_calls) == 4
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


def test_sim_defaults_and_fit_params_have_no_habit_keys():
    from hoveraim import fit as fit_mod
    assert not any("Habit" in k for k in fit_mod.BASE_DEFAULTS)
    assert not any(n.lower().startswith("habit") for n in dir(fit_mod))


# ---------- sliders must earn their place ----------

def _earn_eval(braking_stop=0.0, braking_shake=0.3, stream_wobble=0.0, stream_lag_relief=0.0, calls=None,
               light_only=False):
    """A fake filter. Heavier smoothing (lower Hz, lower release) is steadier and costs lag; braking costs lag at
    jump ends and lowers shake by `braking_shake` per unit, stop distance by `braking_stop` per unit (a share;
    light_only: only above 8 Hz). Stream steadiness lowers wobble by `stream_wobble` per unit (a share) and,
    with stream_lag_relief, lowers slow lag (so setting it to 0 can go over a budget)."""
    def evaluate(params):
        if calls is not None:
            calls.append(dict(params))
        hz, sr = params["ShakeSmoothingHz"], params["SpeedRelease"]
        bw, ss = params["BrakingWeight"], params["StreamSteadiness"]
        heavy = 1.0 / hz + 0.2 / (sr + 0.5)
        steady = 1 + 5 * heavy
        stop_gain = braking_stop * bw if (not light_only or hz > 8.0) else 0.0
        return {"stream_wobble_mm": 0.01 / steady * (1 - stream_wobble * ss),
                "jitter_hold_mm": 0.004 / (steady + braking_shake * bw),
                "stop_error_osupx": 8.0 * max(0.05, 1 - stop_gain), "jump_overshoot_mm": 0.5,
                "off_stream_wobble_mm": 0.01, "off_jitter_hold_mm": 0.004, "off_stop_error_osupx": 9.0,
                "lag_fast_ms": 6.0 * heavy, "lag_slow_ms": 24.0 * heavy * (1 - stream_lag_relief * ss),
                "lag_decel_ms": 6.0 * heavy + 1.0 * bw, "lag_start_ms": 8.0 * heavy}
    return evaluate


def test_braking_dropped_when_it_only_helps_shake():
    notes = {}
    res = fit_presets([], dict(BASE_DEFAULTS), evaluate=_earn_eval(braking_shake=0.5), sample_above=10**9,
                      notes=notes)
    for name in PRESETS:
        assert res[name][0]["BrakingWeight"] == 0, name
        assert notes[name][0].startswith("Braking off: it improved landing by only"), (name, notes[name])


def test_braking_kept_when_it_cuts_stop_distance():
    notes = {}
    res = fit_presets([], dict(BASE_DEFAULTS), evaluate=_earn_eval(braking_stop=0.05), sample_above=10**9,
                      notes=notes)
    assert res["balanced"][0]["BrakingWeight"] > 0
    assert notes["balanced"][0].startswith("Braking on: it brought stop distance down"), notes["balanced"]


def test_stream_steadiness_dropped_below_two_percent():
    notes = {}
    res = fit_presets([], dict(BASE_DEFAULTS), evaluate=_earn_eval(stream_wobble=0.011), sample_above=10**9,
                      notes=notes)
    for name in PRESETS:
        assert res[name][0]["StreamSteadiness"] == 0, name
    assert any(n.startswith("Stream steadiness off: it lowered stream wobble by only") for n in notes["balanced"])


def test_stream_steadiness_kept_when_it_lowers_wobble():
    notes = {}
    res = fit_presets([], dict(BASE_DEFAULTS), evaluate=_earn_eval(stream_wobble=0.5), sample_above=10**9,
                      notes=notes)
    assert res["balanced"][0]["StreamSteadiness"] > 0
    assert any(n.startswith("Stream steadiness on: it lowered stream wobble") for n in notes["balanced"])


def test_stream_steadiness_kept_when_zero_is_over_budget():
    # it barely lowers wobble, but it takes slow lag off: without it the setting goes over the budget
    notes = {}
    res = fit_presets([], dict(BASE_DEFAULTS), evaluate=_earn_eval(stream_wobble=0.005, stream_lag_relief=0.5),
                      sample_above=10**9, notes=notes)
    assert res["balanced"][0]["StreamSteadiness"] > 0
    assert any(n.startswith("Stream steadiness on") for n in notes["balanced"])


def test_no_braking_runs_one_search_and_never_sets_braking():
    calls, notes = [], {}
    res = fit_presets([], dict(BASE_DEFAULTS), evaluate=_earn_eval(braking_stop=0.05, calls=calls),
                      sample_above=10**9, no_braking=True, notes=notes)
    assert not any(c["BrakingWeight"] > 0 for c in calls)
    for name in PRESETS:
        assert res[name][0]["BrakingWeight"] == 0
        assert "Braking off (--no-braking)." in notes[name]


def test_no_stream_steadiness_locks_it_at_zero():
    calls, notes = [], {}
    res = fit_presets([], dict(BASE_DEFAULTS), evaluate=_earn_eval(stream_wobble=0.5, calls=calls),
                      sample_above=10**9, no_stream=True, notes=notes)
    assert not any(c["StreamSteadiness"] > 0 for c in calls)
    for name in PRESETS:
        assert res[name][0]["StreamSteadiness"] == 0
        assert "Stream steadiness off (--no-stream-steadiness)." in notes[name]


def test_only_balanced():
    calls = []
    res = fit_presets([], dict(BASE_DEFAULTS), evaluate=_earn_eval(calls=calls), sample_above=10**9,
                      only=["balanced"])
    assert list(res) == ["balanced"]
    assert res["balanced"][0] is not None


def test_only_keeps_the_usual_order():
    res = fit_presets([], dict(BASE_DEFAULTS), evaluate=_earn_eval(), sample_above=10**9,
                      only=["stable", "responsive"])
    assert list(res) == ["responsive", "stable"]


def test_only_refuses_an_unknown_preset():
    with pytest.raises(ValueError):
        fit_presets([], dict(BASE_DEFAULTS), evaluate=_earn_eval(), only=["fast"])


def test_looser_preset_never_shakier():
    from hoveraim.fit import objective
    notes = {}
    # braking only helps landing with light smoothing: responsive keeps it, heavier presets drop it
    res = fit_presets([], dict(BASE_DEFAULTS), evaluate=_earn_eval(braking_stop=0.05, light_only=True),
                      sample_above=10**9, notes=notes)
    assert res["responsive"][0]["BrakingWeight"] > 0, notes
    assert res["balanced"][0]["BrakingWeight"] == 0, notes
    order = ["responsive", "balanced", "stable"]
    for tight, loose in zip(order, order[1:]):
        b = PRESETS[loose]
        assert objective(res[loose][1], b) <= objective(res[tight][1], b)


@pytest.mark.parametrize("kw", [{}, {"no_braking": True}, {"no_stream": True}])
def test_each_preset_plans_the_steps_it_runs(kw):
    from hoveraim.progress_line import Progress

    class Spy(Progress):
        def __init__(self):
            super().__init__(out=None)
            self.planned, self.steps = {}, {}

        def plan(self, n):
            self.planned[self.current] = n
            super().plan(n)

        def step(self, text):
            self.steps[self.current] = self.steps.get(self.current, 0) + 1
            super().step(text)
    spy = Spy()
    fit_presets([], dict(BASE_DEFAULTS), evaluate=_earn_eval(), sample_above=10**9, progress=spy, **kw)
    assert spy.planned == spy.steps and set(spy.planned) == set(PRESETS)


def _slow_mask_loop(t, sp):
    """The loop _slow_mask used to be."""
    from hoveraim.fit import SLOW_BAND, SLOW_MIN_RUN_S
    band = (sp > SLOW_BAND[0]) & (sp <= SLOW_BAND[1])
    keep = np.zeros(len(t), bool)
    i = 0
    while i < len(t):
        if band[i]:
            j = i
            while j < len(t) and band[j]:
                j += 1
            if t[j - 1] - t[i] >= SLOW_MIN_RUN_S:
                keep[i:j] = True
            i = j
        else:
            i += 1
    return keep


def test_slow_mask_matches_loop():
    from hoveraim.fit import _slow_mask
    rng = np.random.default_rng(11)
    for n in (0, 1, 2, 7, 500, 5000):
        t = np.cumsum(rng.uniform(0.002, 0.008, n))
        for _ in range(5):
            sp = rng.choice([5.0, 12.0, 30.0, 60.0, 61.0, np.nan], n, p=[.1, .35, .3, .1, .1, .05])
            assert np.array_equal(_slow_mask(t, sp), _slow_mask_loop(t, sp))
    t = np.arange(40) * 0.01  # a run at the very start and one at the very end
    sp = np.where((np.arange(40) < 8) | (np.arange(40) >= 30), 20.0, 0.0)
    assert _slow_mask(t, sp).sum() == 18 and np.array_equal(_slow_mask(t, sp), _slow_mask_loop(t, sp))
