import json
import json as _json
from pathlib import Path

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
    from conftest import synced_copy
    from synth import osu_path
    log, rep, sync = synced_copy()
    hits = np.arange(2000, 58000, 400.0)
    bm = Beatmap([HitObject(t, x, y, "circle") for t, (x, y) in zip(hits, osu_path(hits))], 4.0)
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
    assert {k: t["suggested"][k] for k in ("w", "h", "jumps")} == {"w": 84.0, "h": 57.0, "jumps": 50}
    a = t["areas"][0]
    assert (t["suggested"]["x"], t["suggested"]["y"]) == (a["x"], a["y"])  # placement fine: same centre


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


# ---- aim by spot and where the area should sit ---------------------------------------------------------------------

AREA = {"w": 85.0, "h": 58.0, "x": 76.0, "y": 47.5, "rotation": 0.0, "plays": 30}


def _spot_jump(x, y, along_mm, play=0):
    m = _jump(0.0, play=play)
    m.target_x, m.target_y, m.along_mm = float(x), float(y), float(along_mm)
    m.area_w_mm, m.area_h_mm = 85.0, 58.0
    return m


PLAYS = 6  # the jumps of _rows are spread over this many plays


def _rows(top, middle, bottom, n=60, noise=0.3, left=None, right=None, plays=PLAYS, play_sd=0.0):
    """n jumps per spot, spread over `plays` plays; reach error per row (and per column when left/right are given).
    play_sd: each play gets its own offset with this spread (plays differ more than jumps within one)."""
    rng = np.random.default_rng(7)
    offsets = rng.normal(0, play_sd, plays) if play_sd else np.zeros(plays)
    out = []
    for r, ry in enumerate((60.0, 192.0, 320.0)):
        for c, cx in enumerate((80.0, 256.0, 430.0)):
            base = (top, middle, bottom)[r]
            if c == 0 and left is not None:
                base += left
            if c == 2 and right is not None:
                base += right
            out += [_spot_jump(cx, ry, base + e + offsets[i % plays], play=i % plays)
                    for i, e in enumerate(rng.normal(0, noise, n))]
    return out


def test_spot_errors_is_three_by_three_top_row_first():
    from hoveraim.report_data import spot_errors
    s = spot_errors(_rows(-1.0, 0.0, 0.0), AREA)
    assert len(s) == 3 and all(len(r) == 3 for r in s)
    assert s[0][1]["n"] == 60 and s[0][1]["err_mm"] == pytest.approx(-1.0, abs=0.1)
    assert s[2][1]["err_mm"] == pytest.approx(0.0, abs=0.1)


def test_spot_errors_leaves_out_other_areas_and_non_jumps():
    from hoveraim.report_data import spot_errors
    other = _spot_jump(80, 60, -5.0)
    other.area_w_mm = 70.0
    stream = _spot_jump(80, 60, -5.0)
    stream.kind = "stream"
    s = spot_errors([other, stream, _spot_jump(80, 60, -1.0)], AREA)
    assert s[0][0]["n"] == 1 and s[0][0]["err_mm"] == pytest.approx(-1.0)


def test_stopping_short_on_top_moves_the_area_down():
    from hoveraim.report_data import placement, spot_errors
    p = placement(spot_errors(_rows(-1.0, -0.2, 0.0), AREA), AREA, 152.0, 95.0)
    assert not p.get("fine")
    assert p["move_y_mm"] == pytest.approx(1.0, abs=0.15) and p["move_x_mm"] == 0.0
    assert p["y"] == pytest.approx(47.5 + p["move_y_mm"]) and p["x"] == 76.0  # OTD Y grows downwards
    assert p["words"].startswith(f"Move your area {p['move_y_mm']:.1f} mm down (OTD: X 76.0, Y {p['y']:.1f})")
    assert "you stop short on the top row by" in p["words"] and "more than on the bottom" in p["words"]


def test_turned_180_the_words_follow_how_you_hold_it():
    from hoveraim.report_data import placement, spot_errors
    area = dict(AREA, rotation=180.0)
    p = placement(spot_errors(_rows(-1.0, -0.2, 0.0), area), area, 152.0, 95.0)
    assert "mm down" in p["words"] and p["move_y_mm"] > 0
    assert p["y"] == pytest.approx(47.5 - p["move_y_mm"])  # down as you hold it is up in OTD's numbers


def test_stopping_short_on_the_left_moves_it_right():
    from hoveraim.report_data import placement, spot_errors
    p = placement(spot_errors(_rows(0.0, 0.0, 0.0, left=-1.0), AREA), AREA, 152.0, 95.0)
    assert p["move_x_mm"] == pytest.approx(1.0, abs=0.15) and p["move_y_mm"] == 0.0
    assert p["x"] > 76.0 and "mm right" in p["words"] and "on the left" in p["words"]


@pytest.mark.parametrize("rows,n", [((-0.3, 0.0, 0.0), 60), ((-1.0, 0.0, 0.0), 15)])
def test_small_or_thin_differences_look_fine(rows, n):
    from hoveraim.report_data import placement, spot_errors
    p = placement(spot_errors(_rows(*rows, n=n), AREA), AREA, 152.0, 95.0)
    assert p["fine"] and p["words"] == "Your area's placement looks fine."


def test_noisy_difference_looks_fine():
    from hoveraim.report_data import placement, spot_errors
    p = placement(spot_errors(_rows(-0.6, 0.0, 0.0, noise=8.0), AREA), AREA, 152.0, 95.0)
    assert p["fine"]


def test_big_difference_is_capped_at_5mm():
    from hoveraim.report_data import placement, spot_errors
    p = placement(spot_errors(_rows(-9.0, 0.0, 0.0), AREA), AREA, 152.0, 95.0)
    assert p["move_y_mm"] == 5.0


def test_move_is_clamped_inside_the_tablet():
    from hoveraim.report_data import placement, spot_errors
    area = dict(AREA, y=95.0 - 29.0 - 1.0)  # 1 mm from the bottom edge
    p = placement(spot_errors(_rows(-3.0, 0.0, 0.0), area), area, 152.0, 95.0)
    assert p["move_y_mm"] == pytest.approx(1.0) and p["y"] == pytest.approx(95.0 - 29.0)
    assert p["words"].startswith("Move your area 1.0 mm down") and "edge" in p["words"]


def test_area_against_the_edge_cannot_move_and_says_so():
    from hoveraim.report_data import placement, spot_errors
    area = dict(AREA, y=95.0 - 29.0)
    p = placement(spot_errors(_rows(-3.0, 0.0, 0.0), area), area, 152.0, 95.0)
    assert p["fine"] and "edge" in p["words"]


def test_placement_check_line_needs_ten_plays_on_two_placements():
    from hoveraim.report_data import placement_check
    a = {"w": 85.0, "h": 58.0, "x": 76.0, "y": 47.5, "rotation": 0.0, "plays": 12, "aim_mm": -0.8}
    b = dict(a, x=80.0, plays=11, aim_mm=-0.2)
    line = placement_check([a, b])
    assert line.startswith("Aim per placement:")
    assert "X 76.0, Y 47.5 (12 plays): 0.8 mm short" in line and "X 80.0, Y 47.5 (11 plays): 0.2 mm short" in line
    assert placement_check([a, dict(b, plays=9)]) == ""
    assert placement_check([a]) == ""


def test_tablet_entry_has_spots_and_placement_and_the_answer_says_it():
    res = _res([], plays=[_synced_play()])
    t = build(res)["tablet"][0]
    assert len(t["spots"]) == 3 and t["placement"]["fine"]  # the synthetic play has no jumps to speak of
    assert "playfield_mm" in t and len(t["playfield_mm"]) == 4


def test_answer_line_includes_the_move_sentence():
    res = _res(_rows(-1.0, -0.2, 0.0), plays=[_synced_play()] * PLAYS)
    d = build(res)
    t = d["tablet"][0]
    assert not t["placement"].get("fine"), t["placement"]
    assert t["placement"]["words"] in d["answers"]["tablet"]


# ---- area merging and labels ---------------------------------------------------------------------------------------

def _play_on_area(name, dx=0.0, dy=0.0, dw=0.0, shift_s=0.0):
    import json as _json
    p = _synced_play(name, shift_s=shift_s)
    otd = _json.loads(p.log.header["OtdSettingsJson"])
    t = otd["Profiles"][0]["AbsoluteModeSettings"]["Tablet"]
    t["X"] += dx
    t["Y"] += dy
    t["Width"] += dw
    p.log.header = dict(p.log.header, OtdSettingsJson=_json.dumps(otd))
    return p


def test_areas_within_half_a_mm_are_one_area():
    from hoveraim.report_data import tablet
    res = _res([], plays=[_play_on_area("a"), _play_on_area("b", dx=0.3, dw=0.2), _play_on_area("c", dy=0.4)])
    (a,) = tablet(res)[0]["areas"]
    assert a["plays"] == 3


def test_other_areas_are_named_by_how_they_differ():
    from hoveraim.report_data import tablet
    plays = [_play_on_area(str(i)) for i in range(3)] + [_play_on_area("low", dy=-1.5)]
    areas = tablet(_res([], plays=plays))[0]["areas"]
    assert [a["plays"] for a in areas] == [3, 1]
    # the synthetic tablet is held turned 180°: a smaller OTD Y is further down as you hold it
    assert areas[1]["label"] == "85.0 × 58.0 mm, 1.5 mm lower (1 play)"
    assert "label" not in areas[0] or areas[0]["label"] is None


def test_suggested_box_moves_with_the_placement():
    res = _with_suggestion(_res(_rows(-1.0, -0.2, 0.0), plays=[_synced_play()] * PLAYS))
    t = build(res)["tablet"][0]
    assert (t["suggested"]["x"], t["suggested"]["y"]) == (t["placement"]["x"], t["placement"]["y"])
    assert t["suggested"]["w"] == 84.0


def test_placement_alone_still_gives_a_suggested_box():
    res = _res(_rows(-1.0, -0.2, 0.0), plays=[_synced_play()] * PLAYS)
    t = build(res)["tablet"][0]
    a = t["areas"][0]
    assert t["suggested"]["w"] == a["w"] and t["suggested"]["jumps"] == 0
    assert t["suggested"]["y"] == t["placement"]["y"]



def test_jumps_from_one_play_are_never_enough():
    from hoveraim.report_data import placement, spot_errors
    p = placement(spot_errors(_rows(-1.0, -0.2, 0.0, plays=1), AREA), AREA, 152.0, 95.0)
    assert p["fine"]


def test_plays_that_disagree_make_it_noise():
    from hoveraim.report_data import placement, spot_errors
    # tiny spread inside a play, but each play sits somewhere else: the difference isn't clear
    p = placement(spot_errors(_rows(-0.8, 0.0, 0.0, noise=0.05, play_sd=3.0), AREA), AREA, 152.0, 95.0)
    assert p["fine"]


@pytest.mark.parametrize("rot,dx,dy", [(90.0, -1, 0), (270.0, 1, 0)])
def test_turned_90_and_270_move_along_the_right_otd_axis(rot, dx, dy):
    from hoveraim.report_data import placement, spot_errors
    area = dict(AREA, rotation=rot)
    p = placement(spot_errors(_rows(-1.0, -0.2, 0.0), area), area, 152.0, 95.0)
    assert "mm down" in p["words"] and p["move_y_mm"] > 0
    # down as you hold it: OTD's tablet x goes by -sin(rot), y by cos(rot)
    assert np.sign(round(p["x"] - area["x"], 6)) == dx and np.sign(round(p["y"] - area["y"], 6)) == dy


def _on(area, movs):
    for m in movs:
        m.area_w_mm, m.area_h_mm = area["w"], area["h"]
    return movs


def test_the_drawn_size_stays_on_the_tablet_when_it_moves():
    from hoveraim.report_data import placement, spot_errors
    area = {"w": 100.0, "h": 60.0, "x": 76.0, "y": 58.0, "rotation": 0.0, "plays": 30}
    p = placement(spot_errors(_on(area, _rows(-3.0, 0.0, 0.0)), area), area, 152.0, 95.0, size=(100.0, 70.0))
    assert p["y"] == pytest.approx(60.0) and f"Y {p['y']:.1f}" in p["words"] and "edge" in p["words"]
    # at Y 62 a 70 mm tall box can't go down at all: no move, and it says why
    area = dict(area, y=62.0)
    p = placement(spot_errors(_on(area, _rows(-3.0, 0.0, 0.0)), area), area, 152.0, 95.0, size=(100.0, 70.0))
    assert p["fine"] and "edge" in p["words"]


def test_an_area_already_past_the_edge_is_not_moved_the_other_way():
    from hoveraim.report_data import placement, spot_errors
    area = {"w": 100.0, "h": 60.0, "x": 76.0, "y": 70.0, "rotation": 0.0, "plays": 30}
    p = placement(spot_errors(_on(area, _rows(-3.0, 0.0, 0.0)), area), area, 152.0, 95.0)
    assert "up" not in p["words"].split("(")[0] and p.get("move_y_mm", 0.0) == 0.0
    assert "edge" in p["words"]


def test_a_bigger_suggested_size_is_kept_on_the_tablet():
    from hoveraim.report_data import tablet
    t = tablet(_with_suggestion(_res([], plays=[_synced_play()]), w=85.0, h=70.0))[0]
    sg = t["suggested"]
    assert sg["y"] + sg["h"] / 2 <= t["h_mm"] + 1e-9 and sg["y"] - sg["h"] / 2 >= -1e-9


# ---- the chart data stays the same when it is built faster -----------------------------------------------------------

REFERENCE = Path(__file__).parent / "data" / "report_data_reference.json"


def reference_result(n_plays=6, per_play=150):
    """A made-up result with every kind of movement, two tablets, two areas, pressure, hover profiles and shake."""
    import copy
    import json as _json
    from dataclasses import replace as dc_replace

    base = _synced_play("base")
    rng = np.random.default_rng(42)
    plays, movs = [], []
    for i in range(n_plays):
        log = copy.copy(base.log)
        log.raw = base.log.raw.copy()
        shift = 3600.0 * i
        log.raw["t"] += shift
        log.raw["pressure"] = rng.choice([0, 0, 4], len(log.raw))
        header = dict(base.log.header)
        if i >= n_plays // 2:
            header["TabletName"] = "Other Tablet"
        if i % 3 == 2:
            otd = _json.loads(header["OtdSettingsJson"])
            otd["Profiles"][0]["AbsoluteModeSettings"]["Tablet"]["X"] += 2.0
            header["OtdSettingsJson"] = _json.dumps(otd)
        log.header = header
        sync = dc_replace(base.sync, start_wall=base.sync.start_wall + shift)
        plays.append(dc_replace(base, log=log, sync=sync, label=f"p{i}"))
        for j in range(per_play):
            kind = ("jump", "stream", "spaced_stream", "slider", "other")[int(rng.integers(0, 5))]
            m = Movement(j, kind, float(rng.uniform(20, 500)), float(rng.uniform(1, 30)), float(rng.uniform(1, 20)),
                         float(rng.uniform(80, 500)), float(rng.normal(-2, 6)), float(rng.normal(0, 5)),
                         float(rng.normal()), float(rng.normal()),
                         hover=float(rng.choice([255, 255, 20, 24, 28, 31])), area_w_mm=85.0, area_h_mm=58.0,
                         err_osu_x=float(rng.normal(0, 8)), err_osu_y=float(rng.normal(0, 8)),
                         radius_osupx=float(rng.choice([30.0, 36.0])), target_x=float(rng.uniform(0, 512)),
                         target_y=float(rng.uniform(0, 384)), along_mm=float(rng.normal(-0.5, 1.0)), play=i)
            if j % 29 == 0:
                m.err_osu_x = float("nan")
            movs.append(m)
    res = _res(movs, plays=plays)
    res.hours_logged = 3.5
    res.shake = {"hold": 0.21, "stream": 0.33, "by_hover": {0: 0.2, 4: 0.25, 20: 0.3, 28: 0.35, 254: 0.4}}
    res.ideal_area = {"n": 120, "width_mm": 80.3, "height_mm": 55.2}
    for k in ("jump", "stream", "spaced_stream", "slider"):
        rows = rng.choice([255.0, 20.0, 24.0, 28.0, 31.0], (40, len(OFFSETS_MS)))
        res.hover_profiles[k] = rows
    return res


def _close(a, b, path="root"):
    if isinstance(a, dict):
        assert isinstance(b, dict) and a.keys() == b.keys(), path
        for k in a:
            _close(a[k], b[k], f"{path}.{k}")
    elif isinstance(a, list):
        assert isinstance(b, list) and len(a) == len(b), path
        for i, (x, y) in enumerate(zip(a, b)):
            _close(x, y, f"{path}[{i}]")
    elif isinstance(a, float) or isinstance(b, float):
        assert a is not None and b is not None and np.isclose(a, b, rtol=1e-9, atol=1e-9), (path, a, b)
    else:
        assert a == b, (path, a, b)


def test_build_matches_reference():
    got = _json.loads(_json.dumps(build(reference_result()), allow_nan=False))
    _close(_json.loads(REFERENCE.read_text()), got)


def test_the_synced_play_fixture_is_a_copy_each_time(synced_synthetic_play):
    from conftest import synced_master
    log, rep, sync = synced_synthetic_play
    master = synced_master()
    assert log is not master[0] and sync == master[2]
    log.raw["pressure"] = 9
    assert not (master[0].raw["pressure"] == 9).any()
