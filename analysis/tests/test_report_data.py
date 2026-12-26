import json

import numpy as np
import pytest

from hoveraim.analyze import AnalysisResult
from hoveraim.metrics import OFFSETS_MS, Movement
from hoveraim.report_data import MAX_POINTS, aim, answers, build, circle, pen, sideways


def _mov(kind, along, across=0.0, dist=200.0, gap=300.0, hover=31.0, play=0, screen=True):
    m = Movement(1, kind, dist, dist * 0.1, 0.0, gap, along, across, 0.0, 0.0, hover=hover, play=play)
    if screen:
        m.err_osu_x, m.err_osu_y, m.radius_osupx = along, across, 30.0
    return m


def _jump(along, across=0.0, dist=200.0, gap=300.0, hover=31.0, play=0):
    return _mov("jump", along, across, dist, gap, hover, play)


def _res(movs, **kw):
    res = AnalysisResult()
    res.movements = list(movs)
    for k, v in kw.items():
        setattr(res, k, v)
    return res


def test_aim_answer_on_target():
    res = _res(_jump(a) for a in np.linspace(-1, 1, 40))
    assert answers(build(res))["aim"] == "You land on target on average."


def test_aim_answer_short_and_more_on_long():
    movs = [_jump(-3.0, dist=d) for d in np.linspace(100, 200, 60)] + \
           [_jump(-9.0, dist=d) for d in np.linspace(500, 600, 60)]
    a = answers(build(_res(movs)))["aim"]
    assert a.startswith("You fall short by about") and a.endswith("It grows on long jumps.")


def test_aim_answer_overshoot_without_growth():
    a = answers(build(_res(_jump(5.0, dist=d) for d in np.linspace(100, 600, 60))))["aim"]
    assert a == "You overshoot by about 5 osu!px on jumps."


def test_points_capped():
    rng = np.random.default_rng(1)
    res = _res(_jump(float(a), dist=float(d)) for a, d in zip(rng.normal(0, 5, 10_000), rng.uniform(100, 500, 10_000)))
    a = aim(res)
    assert len(a["points"]) == MAX_POINTS and a["total"] == 10_000
    assert aim(res) == a


def test_circle_skips_movements_without_screen_error():
    movs = [_jump(1.0) for _ in range(5)] + [_mov("jump", 1.0, screen=False) for _ in range(3)]
    c = circle(_res(movs))
    assert c["jump"]["total"] == 5
    assert c["jump"]["points"][0] == pytest.approx([1 / 30, 0.0, 1 / 30, 0.0], abs=1e-3)


def test_circle_answer_short_and_right():
    # across > 0 is the right of the path (osu! y points down)
    res = _res(_jump(-6.0, across=6.0) for _ in range(20))
    assert answers(build(res))["circle"] == "On jumps you hit slightly short and to the right of your path."


def test_sideways_needs_20_notes():
    res = _res(_mov("stream", 0.0, across=float(a), dist=40.0, gap=100.0) for a in np.linspace(-3, 3, 19))
    assert "stream" not in sideways(res)


def test_sideways_curve_and_answer():
    rng = np.random.default_rng(2)
    movs = [_mov("stream", 0.0, across=float(a), dist=40.0, gap=100.0) for a in rng.normal(0, 4, 300)] + \
           [_mov("spaced_stream", 0.0, across=float(a), dist=90.0, gap=100.0) for a in rng.normal(0, 8, 300)]
    s = sideways(_res(movs))
    assert len(s["stream"]["xs"]) == 101 and len(s["stream"]["density"]) == 101
    assert s["stream"]["q1"] < 0 < s["stream"]["q3"]
    a = answers(build(_res(movs)))["sideways"]
    assert a.startswith("Streams wander about") and a.endswith("spaced streams the most.")


def _profiles(jump_dip=29):
    jump = np.full((20, len(OFFSETS_MS)), 31.0)
    jump[:, (OFFSETS_MS >= -70) & (OFFSETS_MS <= -40)] = jump_dip
    return {"jump": jump, "stream": np.full((20, len(OFFSETS_MS)), 31.0)}


def test_pen_direction_lift():
    res = _res([_jump(0.0)], hover_profiles=_profiles())
    a = answers(build(res))["pen"]
    assert "On jumps you lift the pen about 2 steps" in a and "in streams you keep it at the same height" in a


def test_pen_direction_lower():
    jump = np.full((20, len(OFFSETS_MS)), 20.0)
    jump[:, (OFFSETS_MS >= -70) & (OFFSETS_MS <= -40)] = 31.0
    res = _res([_jump(0.0)], hover_profiles={"jump": jump})
    assert answers(build(res))["pen"].startswith("On jumps you lower the pen about 11 steps just before the hit")


def test_pen_without_hover():
    res = _res([_jump(0.0, hover=float("nan"))], hover_profiles={})
    p = pen(res)
    assert p["has_hover"] is False
    assert answers(build(res))["pen"] == "Your tablet does not report pen height."


def test_hover_unknown_ignored():
    movs = [_jump(1.0, hover=255.0) for _ in range(30)] + [_jump(1.0, hover=30.0) for _ in range(30)]
    profiles = {"jump": np.full((10, len(OFFSETS_MS)), 255.0)}
    p = pen(_res(movs, hover_profiles=profiles))
    assert [b[0] for b in p["accuracy"]] == [30]
    assert all(v is None or v != 255 for v in p["kinds"].get("jump", {}).get("median", []))


def test_empty_result():
    b = build(AnalysisResult())
    json.dumps(b, allow_nan=False)
    assert b["answers"]["aim"] == "No jumps measured yet."
    assert b["answers"]["sideways"] == "No streams measured yet."


def test_build_is_json_safe():
    res = _res([_jump(1.0)], shake={"hold": float("nan"), "stream": float("inf"), "by_hover": {30: float("nan")}})
    json.dumps(build(res), allow_nan=False)


def test_old_movements_without_new_fields_are_left_out_of_circle_only():
    movs = [_mov("jump", 2.0, screen=False) for _ in range(10)]
    b = build(_res(movs))
    assert b["circle"]["jump"]["total"] == 0 and b["aim"]["total"] == 10


# ---- tablet and playfield heatmaps -------------------------------------------------------------------------------

def _synced_play(name="a", tablet_name=None, shift_s=0.0, pressure=0):
    from dataclasses import replace as dc_replace

    from hoveraim.analyze import Play
    from hoveraim.beatmap import Beatmap, HitObject
    from hoveraim.sync import coarse_start, fine_sync
    from synth import make_play, osu_path
    log, rep = make_play()
    hits = np.arange(2000, 58000, 400.0)
    bm = Beatmap([HitObject(t, x, y, "circle") for t, (x, y) in zip(hits, osu_path(hits))], 4.0)
    sync = fine_sync(log, rep, coarse_start(rep))
    log.raw["pressure"] = pressure
    if tablet_name:
        log.header = dict(log.header, TabletName=tablet_name)
    if shift_s:
        sync = dc_replace(sync, start_wall=sync.start_wall + shift_s)
        log.raw["t"] += shift_s
    return Play(None, rep, log, bm, sync, label=name)


def test_tablet_grid_counts_samples_in_play_window():
    from hoveraim.report_data import play_window, tablet
    res = _res([], plays=[_synced_play()])
    t = tablet(res)[0]
    log = res.good_plays[0].log
    lo, hi = play_window(res.good_plays[0])
    inside = ((log.raw["t"] >= lo) & (log.raw["t"] <= hi)).sum()
    assert sum(map(sum, t["grid"])) == inside
    assert len(t["grid"]) == round(t["h_mm"]) and len(t["grid"][0]) == round(t["w_mm"])
    assert t["name"] == "Wacom CTL-472" and t["w_mm"] == 152.0


def test_two_tablets_listed_most_recent_first():
    from hoveraim.report_data import tablet
    res = _res([], plays=[_synced_play("old", "Old Tablet"), _synced_play("new", "New Tablet", shift_s=3600)])
    assert [x["name"] for x in tablet(res)] == ["New Tablet", "Old Tablet"]


def test_area_keeps_rotation():
    from hoveraim.report_data import tablet
    a = tablet(_res([], plays=[_synced_play()]))[0]["areas"][0]
    assert a["rotation"] == 180.0 and a["plays"] == 1
    assert (a["w"], a["h"]) == (85.0, 58.0) and a["x"] == pytest.approx(104.26364)


def test_playfield_cursor_counts_inside_512x384():
    from hoveraim.report_data import playfield
    pf = playfield(_res([], plays=[_synced_play()]))
    assert len(pf["cursor"]) == 48 and len(pf["cursor"][0]) == 64
    assert sum(map(sum, pf["cursor"])) > 0 and sum(map(sum, pf["circles"])) == 140


def test_touch_share_counts_pressure_in_play_window():
    from hoveraim.report_data import pen
    assert pen(_res([], plays=[_synced_play(pressure=0)]))["touch_share"] == 0.0
    assert pen(_res([], plays=[_synced_play(pressure=5)]))["touch_share"] == 1.0


def test_tablet_answer_names_use_and_where():
    a = build(_res([], plays=[_synced_play()]))["answers"]["tablet"]
    assert a.startswith("You use about ") and "% of your play area; your hand sits most near the " in a


def _with_suggestion(res, w=84.0, h=57.0, n=50):
    res.ideal_area = {"k_x": 0.0, "k_y": 0.0, "width_mm": w, "height_mm": h, "n": n,
                      "areas": [{"width_mm": 85.0, "height_mm": 58.0, "n": n}]}
    return res


def test_tablet_carries_the_suggested_area():
    from hoveraim.report_data import tablet
    t = tablet(_with_suggestion(_res([], plays=[_synced_play()])))[0]
    assert t["suggested"] == {"w": 84.0, "h": 57.0, "jumps": 50}


def test_only_the_tablet_in_use_gets_the_suggestion():
    from hoveraim.report_data import tablet
    res = _with_suggestion(_res([], plays=[_synced_play("old", "Old Tablet"), _synced_play("new", "New Tablet", shift_s=3600)]))
    assert [x.get("suggested") is not None for x in tablet(res)] == [True, False]


def test_no_suggestion_without_jumps():
    from hoveraim.report_data import tablet
    assert tablet(_res([], plays=[_synced_play()]))[0].get("suggested") is None


def test_tablet_answer_gives_the_suggested_area():
    a = build(_with_suggestion(_res([], plays=[_synced_play()])))["answers"]["tablet"]
    assert a.endswith("Your jumps suggest an area of 84.0 × 57.0 mm (you play on 85.0 × 58.0 mm).")


def test_sideways_answer_talks_about_streams_when_jumps_are_there_too():
    rng = np.random.default_rng(3)
    movs = [_jump(0.0, across=float(a)) for a in rng.normal(0, 6, 300)] + \
           [_mov("stream", 0.0, across=float(a), dist=40.0, gap=100.0) for a in rng.normal(0, 3, 300)]
    a = answers(build(_res(movs)))["sideways"]
    assert a.startswith("Streams wander about") and a.endswith("jumps the most.")


def test_pen_line_is_the_mean_without_unknown_values():
    rows = np.full((10, len(OFFSETS_MS)), 30.0)
    rows[:3, 0] = 28.0
    rows[3, 0] = 255.0
    p = pen(_res([_jump(0.0)], hover_profiles={"jump": rows}))
    assert p["kinds"]["jump"]["mean"][0] == pytest.approx((3 * 28 + 6 * 30) / 9, abs=1e-3)
    assert p["kinds"]["jump"]["median"][0] == 30.0


def test_aim_growth_needs_the_same_direction():
    # short on most jumps, but the longest ones overshoot: that is not "it grows"
    movs = [_jump(-3.0, dist=d) for d in np.linspace(100, 400, 84)] + \
           [_jump(6.0, dist=d) for d in np.linspace(500, 600, 36)]
    a = answers(build(_res(movs)))["aim"]
    assert a == "You fall short by about 3 osu!px on jumps."


def test_pen_limit_is_the_closest_value_the_tablet_reported():
    rows = np.full((10, len(OFFSETS_MS)), 27.0)
    rows[0, 5] = 29.0
    rows[1, 6] = 255.0
    movs = [_jump(1.0, hover=27.0) for _ in range(12)]
    p = pen(_res(movs, hover_profiles={"jump": rows}))
    assert p["limit"] == 29.0
