import os

import pytest
from datetime import timedelta

import numpy as np

from conftest import filetime_name, frames_text, to_ticks, write_haim, write_osr, write_osudb
from hoveraim.cli import analyze
from hoveraim.haimlog import UNIX_EPOCH_TICKS
from hoveraim.report import write_report
from synth import START, make_play, osu_path

posix_only = pytest.mark.skipif(os.name != "posix", reason="Linux process behaviour (fork, nice, shell-script fakes)")

MD5 = "m" * 32


def _osu_dir(tmp_path, split_gap=None, log_until_ms=None, osu_text=None, replay=True, tosu=False, extra_replays=True,
            tosu_end_ms=58000):
    log, rep = make_play()
    osu = tmp_path / "osu"
    (osu / "Songs" / "f").mkdir(parents=True)
    (osu / "Data" / "r").mkdir(parents=True)
    times = np.arange(2000, 58000, 400.0)
    pts = osu_path(times)
    lines = [f"{x:.1f},{y:.1f},{t:.0f},1,0,0:0:0:0:" for (x, y), t in zip(pts, times)]
    (osu / "Songs" / "f" / "map.osu").write_text(osu_text or ("osu file format v14\n\n[Difficulty]\nCircleSize:4\n\n"
                                                 "[HitObjects]\n" + "\n".join(lines) + "\n"))
    write_osudb(osu / "osu!.db", [(MD5, "f", "map.osu")])
    r = osu / "Data" / "r"
    text = frames_text([tuple(f) for f in rep.frames])
    if replay:
        write_osr(r / filetime_name(MD5, rep.end_utc), text, end_utc=rep.end_utc, md5=MD5)
    if extra_replays:
        end2 = rep.end_utc - timedelta(seconds=1)
        write_osr(r / filetime_name("x" * 32, end2), text, end_utc=end2, md5="x" * 32)
        end3 = rep.end_utc - timedelta(seconds=2)
        write_osr(r / filetime_name(MD5, end3), text, end_utc=end3, md5=MD5, mode=1)
    if tosu:
        import json
        plays = tmp_path / "plays"
        plays.mkdir()
        t0 = START.timestamp() + 0.137 + 0.030  # tosu sees song time ~30 ms late
        rows = [{"t": t0 + s / 1000, "state": 2, "md5": MD5, "live": s, "mods": 0, "rate": 1.0,
                 "failed": s >= tosu_end_ms - 1000, "paused": False, "mode": 0, "player": "NYASH"}
                for s in range(0, tosu_end_ms, 150)]
        rows.append(dict(rows[-1], state=0, t=rows[-1]["t"] + 2))
        (plays / "tosu-2026-12-23.jsonl").write_text("\n".join(json.dumps(x) for x in rows) + "\n")
    logs = tmp_path / "logs"
    logs.mkdir()
    recs = [(int(round(t * 1e7)) + UNIX_EPOCH_TICKS, x, y, 0, 1, 255)
            for t, x, y in zip(log.raw["t"], log.raw["x"], log.raw["y"])]
    start_ticks = int(round((START.timestamp() + 0.137) * 1e7)) + UNIX_EPOCH_TICKS
    if log_until_ms is not None:  # pen leaves range near the end of the map and never comes back
        recs = [r for r in recs if r[0] < start_ticks + log_until_ms * 10_000]
    if split_gap is not None:  # a long break with the pen out of range: the logger starts a new file
        g0, g1 = (start_ticks + split_gap[0] * 10_000, start_ticks + split_gap[1] * 10_000)
        write_haim(logs / "a.haim", [r for r in recs if r[0] < g0], header=log.header)
        write_haim(logs / "b.haim", [r for r in recs if r[0] >= g1], header=log.header)
    else:
        write_haim(logs / "s.haim", recs, header=log.header)
    return osu, logs


def test_analyze_skips_missing_beatmap_and_other_modes(tmp_path):
    osu, logs = _osu_dir(tmp_path)
    res = analyze(osu, logs)
    assert len([p for p in res.plays if p.sync.ok]) == 1
    assert len(res.skipped) == 2
    joined = "\n".join(res.skipped)
    assert "not in osu!.db" in joined and "mode" in joined
    assert len(res.movements) > 50


def test_report_is_self_contained(tmp_path):
    osu, logs = _osu_dir(tmp_path)
    out = tmp_path / "report.html"
    write_report(analyze(osu, logs), out)
    html = out.read_text()
    assert '<img src="data:image/png;base64,' in html
    assert "<script src=\"http" not in html and "<link" not in html
    assert "for information only" in html


def test_analyze_joins_sessions_split_by_a_break(tmp_path):
    osu, logs = _osu_dir(tmp_path, split_gap=(20_000, 27_000))
    res = analyze(osu, logs)
    assert len(res.good_plays) == 1, res.skipped


def test_analyze_uses_play_when_pen_left_range_before_the_end(tmp_path):
    osu, logs = _osu_dir(tmp_path, log_until_ms=52_000)
    res = analyze(osu, logs)
    assert len(res.good_plays) == 1, res.skipped


def test_analyze_skips_malformed_beatmap(tmp_path):
    osu, logs = _osu_dir(tmp_path, osu_text="osu file format v14\n\n[Difficulty]\nCircleSize:abc\n\n[HitObjects]\nx,y,z,w\n")
    res = analyze(osu, logs)
    assert res.good_plays == []
    assert any("could not be read" in s for s in res.skipped)


def test_analyze_uses_tosu_play_when_there_is_no_replay(tmp_path):
    osu, logs = _osu_dir(tmp_path, replay=False, tosu=True, extra_replays=False)
    res = analyze(osu, logs, plays_dir=tmp_path / "plays")
    (p,) = res.good_plays
    assert p.source == "tosu" and p.failed
    assert len(res.movements) > 50


def test_analyze_does_not_double_count_replay_and_tosu(tmp_path):
    osu, logs = _osu_dir(tmp_path, replay=True, tosu=True, extra_replays=False)
    res = analyze(osu, logs, plays_dir=tmp_path / "plays")
    assert [p.source for p in res.good_plays] == ["replay"]


def test_tosu_failed_play_is_measured_only_up_to_the_fail(tmp_path):
    # pen keeps moving after the fail (menus, next map); notes after the fail must not be scored
    osu, logs = _osu_dir(tmp_path, replay=False, tosu=True, extra_replays=False, tosu_end_ms=25000)
    res = analyze(osu, logs, plays_dir=tmp_path / "plays")
    (p,) = res.good_plays
    times = [p.beatmap.objects[m.i].time_ms for m in res.movements]
    assert len(times) > 40 and max(times) <= 25000


def _presets():
    m = {"lag_fast_ms": 0.5, "lag_slow_ms": 3.0, "jitter_hold_mm": 0.01, "jitter_stream_mm": 0.002,
         "stream_wobble_mm": 0.008, "stream_shape_mm": 0.2, "stop_error_osupx": 10.0}
    p = {"ShakeSmoothingHz": 8.25, "SpeedRelease": 0.9, "BrakingWeight": 0.0, "StreamSteadiness": 0.0}
    return {"responsive": (p, m), "balanced": (dict(p, ShakeSmoothingHz=7.0), m),
            "stable": (dict(p, ShakeSmoothingHz=6.0, SpeedRelease=0.2), m)}


def test_format_presets_lists_sliders_per_preset():
    from hoveraim.cli import format_presets
    out = format_presets(_presets())
    for word in ("responsive", "balanced", "stable", "Shake smoothing"):
        assert word in out
    for hz in ("8.2", "7.0", "6.0"):
        assert hz in out


def test_format_presets_marks_infeasible():
    from hoveraim.cli import format_presets
    pr = _presets()
    pr["responsive"] = (None, {})
    assert "no setting met this budget" in format_presets(pr)


def test_presets_section_has_no_params_file_instructions():
    from hoveraim.report import presets_section
    html = presets_section({"ShakeSmoothingHz": 6.0}, _presets(),
                           [{"TravelMm": 12.5, "Multiplier": 0.5}], "/x/params.json")
    assert "Params file" not in html
    assert "type these into OTD" in html


def test_format_presets_keeps_columns_apart_when_infeasible():
    from hoveraim.cli import format_presets
    pr = _presets()
    pr["responsive"] = (None, {})
    out = format_presets(pr)
    assert out.count("no setting met this budget") == 1  # explained once, not on every row
    shake = next(line for line in out.splitlines() if line.startswith("Shake smoothing"))
    cells = shake.split()
    assert "7.0" in cells and "6.0" in cells  # values stay separate tokens


def test_fit_saves_only_the_habit_curve_and_says_when_it_applies(tmp_path, monkeypatch, capsys):
    import json
    import hoveraim.cli as cli
    import hoveraim.fit as fit_mod
    osu, logs = _osu_dir(tmp_path)
    monkeypatch.setattr(fit_mod, "fit_presets", lambda plays, base, **kw: _presets())
    out = tmp_path / "params.json"
    rc = cli.main(["fit", "--osu", str(osu), "--logs", str(logs), "--plays", str(tmp_path / "none"),
                   "--out", str(tmp_path / "r.html"), "--params-out", str(out), "--fits-dir", str(tmp_path / "fits")])
    if rc == 1 and "not found" in capsys.readouterr().out:
        import pytest
        pytest.skip("HoverAim.Sim not built")
    assert rc == 0
    assert set(json.loads(out.read_text())) == {"HabitCurve"}
    assert json.loads(out.read_text())["HabitCurve"] == fit_mod.FLAT_CURVE  # a short test map: too few jumps
    printed = capsys.readouterr().out
    assert "next time OTD applies settings" in printed
    assert "at least 300" in printed
    saved = list((tmp_path / "fits").glob("*.json"))
    assert len(saved) == 1 and saved[0].with_suffix(".html").is_file()
    assert str(saved[0]) in printed
    (play,) = json.loads(saved[0].read_text())["plays"]
    assert play["key"].endswith(".osr") and (osu / "Data" / "r" / play["key"]).is_file()
    assert play["logs"] == ["s.haim"]


class _FakeHabitEvaluator:
    """Stands in for the simulator: 900 jumps; with the curve flat at 1 the short ones land 4 osu!px short and the
    long ones 4 long, and each +1 on a point's multiplier lands its group 8 osu!px shorter."""

    def __init__(self, *a, **kw):
        self.closed = False
        self.calls = 0

    def habit_distances(self):
        return np.linspace(12.0, 66.0, 900)

    def many(self, plist):
        out = []
        for p in plist:
            self.calls += 1
            assert p["HabitStrength"] == 1.0 and p["BrakingWeight"] == 1.0  # stable preset has no braking
            groups = len(p["_HabitEdges"]) - 1
            m = {}
            for k, pt in enumerate(p["HabitCurve"]):
                a = -4.0 + 8.0 * k / max(groups - 1, 1)
                m[f"habit_sum_{k}"] = 10.0 * (a - 8.0 * (pt["Multiplier"] - 1.0))
                m[f"habit_n_{k}"] = 10.0
            out.append(m)
        return out

    def __call__(self, p):
        return self.many([p])[0]

    def close(self):
        self.closed = True

    def terminate(self):
        self.closed = True


def test_fit_saves_the_simulated_habit_curve(tmp_path, monkeypatch, capsys):
    import json
    import hoveraim.cli as cli
    import hoveraim.fit as fit_mod
    osu, logs = _osu_dir(tmp_path)
    seen = {}

    def fake_presets(plays, base, **kw):
        seen["evaluate"] = kw.get("evaluate")
        return _presets()
    ev = _FakeHabitEvaluator()
    monkeypatch.setattr(fit_mod, "fit_presets", fake_presets)
    monkeypatch.setattr(fit_mod, "make_evaluator", lambda *a, **kw: ev)
    out = tmp_path / "params.json"
    rc = cli.main(["fit", "--osu", str(osu), "--logs", str(logs), "--plays", str(tmp_path / "none"),
                   "--out", str(tmp_path / "r.html"), "--params-out", str(out), "--fits-dir", str(tmp_path / "fits")])
    printed = capsys.readouterr().out
    if rc == 1 and "not found" in printed:
        import pytest
        pytest.skip("HoverAim.Sim not built")
    assert rc == 0
    assert seen["evaluate"] is ev and ev.closed  # one evaluator for the presets and the curve
    curve = json.loads(out.read_text())["HabitCurve"]
    assert len(curve) == 3 and all(set(p) == {"TravelMm", "Multiplier"} for p in curve)
    mm = [p["TravelMm"] for p in curve]
    assert mm == sorted(mm) and 12 < mm[0] < mm[-1] < 66
    mult = [p["Multiplier"] for p in curve]
    assert all(0.0 <= m <= 2.0 for m in mult) and mult[0] < 1.0 < mult[-1]
    assert ev.calls <= 12
    assert "does nothing unless Habit correction and Braking weight are above 0" in printed
    report = (tmp_path / "r.html").read_text()
    assert "Habit curve" in report and "300 jumps" in report
    saved = json.loads(next((tmp_path / "fits").glob("*.json")).read_text())
    assert saved["habit_curve"] == curve
    phases = [r["phase"] for r in saved["timings"]]
    assert phases[:2] == ["analyze", "loading plays"] and "habit sweep" in phases and "habit refine" in phases
    assert "sim sets" in printed and "habit sweep" in printed  # the timing table
    assert "sim sets" in report


def test_fit_threads_choice_reaches_analyze_and_the_search(tmp_path, monkeypatch, capsys):
    import hoveraim.cli as cli
    import hoveraim.fit as fit_mod
    from hoveraim.parallel import threads_from
    osu, logs = _osu_dir(tmp_path)
    seen = {}
    real_analyze = cli.analyze

    def spy_analyze(*a, **kw):
        seen["analyze"] = kw.get("threads")
        return real_analyze(*a, **kw)

    def spy_presets(plays, base, **kw):
        seen["fit"] = kw.get("threads")
        return _presets()
    monkeypatch.setattr(cli, "analyze", spy_analyze)
    monkeypatch.setattr(fit_mod, "fit_presets", spy_presets)
    rc = cli.main(["fit", "--osu", str(osu), "--logs", str(logs), "--plays", str(tmp_path / "none"), "--threads",
                   "quarter", "--out", str(tmp_path / "r.html"), "--params-out", str(tmp_path / "p.json"),
                   "--fits-dir", str(tmp_path / "fits")])
    out = capsys.readouterr().out
    if rc == 1 and "not found" in out:
        import pytest
        pytest.skip("HoverAim.Sim not built")
    assert seen == {"analyze": threads_from("quarter"), "fit": threads_from("quarter")}
    assert "low priority" in out


def test_threads_default_is_half_and_bad_values_are_refused(tmp_path, monkeypatch, capsys):
    import pytest

    import hoveraim.cli as cli
    from hoveraim.parallel import threads_from
    from hoveraim.analyze import AnalysisResult
    seen = {}
    monkeypatch.setattr(cli, "analyze", lambda *a, **kw: seen.setdefault("t", kw["threads"]) and AnalysisResult())
    monkeypatch.setattr("hoveraim.report.write_report", lambda res, out: out)
    with pytest.raises(SystemExit):
        cli.main(["analyze", "--threads", "lots"])
    assert "full, half, quarter or a number" in capsys.readouterr().err
    osu = tmp_path / "osu"; osu.mkdir(); (osu / "osu!.db").write_bytes(b"")
    assert cli.main(["analyze", "--osu", str(osu), "--out", str(tmp_path / "r.html")]) == 0
    assert seen["t"] == threads_from("half")


def test_analyze_gives_the_same_result_on_several_workers(tmp_path):
    osu, logs = _osu_dir(tmp_path, tosu=True)
    one = analyze(osu, logs, tmp_path / "plays", threads=1)
    many = analyze(osu, logs, tmp_path / "plays", threads=3)
    assert [(p.name, p.sync) for p in one.plays] == [(p.name, p.sync) for p in many.plays]
    assert repr(one.shake) == repr(many.shake) and one.skipped == many.skipped
    assert [(m.i, m.along, m.across) for m in one.movements] == [(m.i, m.along, m.across) for m in many.movements]


def _sync_boom(*a, **k):
    raise ValueError("no match")


@posix_only
def test_replay_sync_failure_is_recorded_on_several_workers(tmp_path, monkeypatch):
    import hoveraim.analyze as an
    osu, logs = _osu_dir(tmp_path)
    _, rep = make_play()  # a second replay of the map, so the syncs really go to workers
    end2 = rep.end_utc - timedelta(milliseconds=500)
    write_osr(osu / "Data" / "r" / filetime_name(MD5, end2), frames_text([tuple(f) for f in rep.frames]),
              end_utc=end2, md5=MD5)
    monkeypatch.setattr(an, "fine_sync", _sync_boom)  # forked workers see it too
    res = analyze(osu, logs, threads=3)
    assert len(res.sync_failed) == 2
    f = res.sync_failed[0]
    assert f["source"] == "replay" and f["key"].endswith(".osr") and f["md5"] and f["beatmap"] is not None
    assert f["end"] > f["start"] and f["log"] is not None and "mods" in f
    assert any("sync failed (no match)" in s for s in res.skipped)


def test_fit_stopped_with_ctrl_c_says_so(tmp_path, monkeypatch, capsys):
    import hoveraim.cli as cli
    import hoveraim.fit as fit_mod
    osu, logs = _osu_dir(tmp_path)

    def stop(*a, **k):
        raise KeyboardInterrupt
    monkeypatch.setattr(fit_mod, "fit_presets", stop)
    rc = cli.main(["fit", "--osu", str(osu), "--logs", str(logs), "--plays", str(tmp_path / "none"), "--out",
                   str(tmp_path / "r.html"), "--params-out", str(tmp_path / "p.json"), "--fits-dir", str(tmp_path / "f")])
    out = capsys.readouterr().out
    if rc == 1 and "not found" in out:
        import pytest
        pytest.skip("HoverAim.Sim not built")
    assert rc == 130 and "Stopped" in out
    assert not (tmp_path / "p.json").exists() and not (tmp_path / "f").exists()


def test_report_says_stop_distance_barely_moves():
    from hoveraim.report import presets_section
    html = presets_section({}, _presets(), [{"TravelMm": 10.0, "Multiplier": 1.0}], "p.json")
    assert "barely moves" in html and "jump ends" in html


def test_preset_table_labels_leave_a_gap_before_the_values():
    from hoveraim.cli import METRIC_ROWS, PRESET_ROWS, format_presets
    assert all(len(label) < 24 for _, label, _ in PRESET_ROWS + METRIC_ROWS)
    for line in format_presets(_presets()).splitlines()[1:]:
        if line.strip():
            assert "  " in line.rstrip()  # label and first value never run together


def test_fit_table_shows_jump_start_lag():
    from hoveraim.cli import METRIC_ROWS, format_presets
    assert ("lag_start_ms", "Added lag, starts (ms)", "{:.1f}") in METRIC_ROWS
    p = {"ShakeSmoothingHz": 5.0, "SpeedRelease": 0.3, "BrakingWeight": 1.0, "StreamSteadiness": 0.2}
    text = format_presets({"balanced": (p, {"lag_start_ms": 6.4}), "stable": (p, {})})
    assert "Added lag, starts (ms)" in text and "6.4" in text and "–" in text


def test_report_lists_jump_start_lag():
    from hoveraim.report import METRICS
    assert any(k == "lag_start_ms" for k, _ in METRICS)
