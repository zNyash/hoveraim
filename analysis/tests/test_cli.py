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
    for bad in ('src="http', "src='http", 'href="http', "@import", "url(http", "<link"):
        assert bad not in html
    assert '<script type="application/json" id="hoveraim-data">' in html and "@font-face" in html
    assert "for information only" in html


def test_movements_know_their_play(tmp_path):
    osu, logs = _osu_dir(tmp_path)
    res = analyze(osu, logs)
    assert res.movements and all(0 <= m.play < len(res.good_plays) for m in res.movements)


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
    html = presets_section({"ShakeSmoothingHz": 6.0}, _presets())
    assert "Params file" not in html and "params.json" not in html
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


def test_fit_writes_no_params_file_and_prints_no_habit_lines(tmp_path, monkeypatch, capsys):
    import json
    import hoveraim.cli as cli
    import hoveraim.fit as fit_mod
    osu, logs = _osu_dir(tmp_path)
    monkeypatch.setattr(fit_mod, "fit_presets", lambda plays, base, **kw: _presets())
    rc = cli.main(["fit", "--osu", str(osu), "--logs", str(logs), "--plays", str(tmp_path / "none"),
                   "--out", str(tmp_path / "r.html"), "--fits-dir", str(tmp_path / "fits")])
    printed = capsys.readouterr().out
    if rc == 1 and "not found" in printed:
        pytest.skip("HoverAim.Sim not built")
    assert rc == 0
    assert not list(tmp_path.rglob("params.json"))
    assert "habit" not in printed.lower()
    assert "Habit" not in (tmp_path / "r.html").read_text()
    saved = list((tmp_path / "fits").glob("*.json"))
    assert len(saved) == 1 and saved[0].with_suffix(".html").is_file()
    assert str(saved[0]) in printed
    raw = json.loads(saved[0].read_text())
    assert "habit_curve" not in raw
    (play,) = raw["plays"]
    assert play["key"].endswith(".osr") and (osu / "Data" / "r" / play["key"]).is_file()
    assert play["logs"] == ["s.haim"]


class _FakeEvaluator:
    """Stands in for the simulators: fit_presets is faked too, so it only has to be closed."""

    def __init__(self, *a, **kw):
        self.closed = False

    def close(self):
        self.closed = True

    def terminate(self):
        self.closed = True


def test_fit_uses_one_evaluator_and_saves_the_phase_timings(tmp_path, monkeypatch, capsys):
    import json
    import hoveraim.cli as cli
    import hoveraim.fit as fit_mod
    osu, logs = _osu_dir(tmp_path)
    seen = {}

    def fake_presets(plays, base, **kw):
        seen["evaluate"] = kw.get("evaluate")
        return _presets()
    ev = _FakeEvaluator()
    monkeypatch.setattr(fit_mod, "fit_presets", fake_presets)
    monkeypatch.setattr(fit_mod, "make_evaluator", lambda *a, **kw: ev)
    rc = cli.main(["fit", "--osu", str(osu), "--logs", str(logs), "--plays", str(tmp_path / "none"),
                   "--out", str(tmp_path / "r.html"), "--fits-dir", str(tmp_path / "fits")])
    printed = capsys.readouterr().out
    if rc == 1 and "not found" in printed:
        pytest.skip("HoverAim.Sim not built")
    assert rc == 0
    assert seen["evaluate"] is ev and ev.closed
    saved = json.loads(next((tmp_path / "fits").glob("*.json")).read_text())
    phases = [r["phase"] for r in saved["timings"]]
    assert phases[:2] == ["analyze", "loading plays"] and not any("habit" in ph for ph in phases)
    assert "sim sets" in printed  # the timing table
    assert "sim sets" in (tmp_path / "r.html").read_text()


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
                   "quarter", "--out", str(tmp_path / "r.html"),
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
    monkeypatch.setattr("hoveraim.report.write_report", lambda res, out, *a: out)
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
                   str(tmp_path / "r.html"), "--fits-dir", str(tmp_path / "f")])
    out = capsys.readouterr().out
    if rc == 1 and "not found" in out:
        import pytest
        pytest.skip("HoverAim.Sim not built")
    assert rc == 130 and "Stopped" in out
    assert not (tmp_path / "f").exists()


def test_report_says_stop_distance_barely_moves():
    from hoveraim.report import presets_section
    html = presets_section({}, _presets())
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


def test_fit_no_longer_offers_params_out():
    import hoveraim.cli as cli
    with pytest.raises(SystemExit):
        cli.main(["fit", "--params-out", "x.json"])


# ---------- the command line: names, help, typos, tune flags, report, apply ----------

def test_top_help_lists_groups_not_aliases(capsys):
    import hoveraim.cli as cli
    with pytest.raises(SystemExit) as e:
        cli.main(["-h"])
    assert e.value.code == 0
    out = capsys.readouterr().out
    for title in ("Tune and see", "Record", "Setup"):
        assert f"{title}:" in out
    lines = [ln.split() for ln in out.splitlines() if ln.startswith("  ")]
    names = [ln[0] for ln in lines if ln]
    for name in ("tune", "apply", "report", "presets", "progress", "record", "doctor", "set-osu", "clean", "menu",
                 "completion"):
        assert name in names, name
    assert "fit" not in names and "analyze" not in names
    assert out.index("tune") < out.index("record") < out.index("doctor")


def test_commands_table_matches_the_parser():
    import hoveraim.cli as cli
    groups = [g for g, _, _ in cli.COMMANDS]
    assert [n for _, n, _ in cli.COMMANDS] == ["tune", "apply", "report", "presets", "progress", "record", "doctor",
                                               "set-osu", "clean", "menu", "completion"]
    assert set(groups) == {"Tune and see", "Record", "Setup"}
    assert cli.ALIASES == {"fit": "tune", "analyze": "report"}


def _subparsers(parser):
    import argparse
    (sp,) = [a for a in parser._actions if isinstance(a, argparse._SubParsersAction)]
    return sp.choices


def test_every_option_has_help():
    import argparse
    import hoveraim.cli as cli
    subs = _subparsers(cli.build_parser())
    for name, p in subs.items():
        assert p.description, name
        if name not in cli.ALIASES:
            assert p.epilog and "hoveraim " in p.epilog, name  # examples
        for a in p._actions:
            if isinstance(a, argparse._HelpAction):
                continue
            assert a.help and a.help.strip(), (name, a.dest)


def test_command_help_shows_defaults_and_examples(capsys):
    import hoveraim.cli as cli
    with pytest.raises(SystemExit):
        cli.main(["tune", "-h"])
    out = capsys.readouterr().out
    assert "--no-braking" in out and "--no-stream-steadiness" in out and "--preset" in out
    assert "Examples:" in out and "hoveraim tune --preset balanced" in out
    assert "(default: " in out


def test_aliases_accept_new_options():
    import hoveraim.cli as cli
    a = cli.build_parser().parse_args(["fit", "--no-braking"])
    assert a.no_braking is True
    b = cli.build_parser().parse_args(["analyze", "--out", "x.html"])
    assert str(b.out) == "x.html"


def test_typo_suggests_closest(capsys):
    import hoveraim.cli as cli
    assert cli.main(["tun"]) == 2
    err = capsys.readouterr().err
    assert "hoveraim: unknown command 'tun'. Did you mean 'tune'?" in err
    assert "Tune and see" in err  # then the list
    assert cli.main(["zzzzzz"]) == 2
    err = capsys.readouterr().err
    assert "unknown command 'zzzzzz'." in err and "Did you mean" not in err


def _tune_env(tmp_path, monkeypatch, presets=None, notes=None):
    """tune with fake simulator, analysis and fit: returns the kwargs fit_presets got."""
    import hoveraim.cli as cli
    import hoveraim.fit as fit_mod
    from hoveraim.analyze import AnalysisResult
    seen = {}

    def fake_presets(plays, base, **kw):
        seen.update(kw)
        if kw.get("notes") is not None and notes:
            kw["notes"].update(notes)
        pr = presets if presets is not None else _presets()
        only = kw.get("only")
        return {n: v for n, v in pr.items() if only is None or n in only}
    res = AnalysisResult()
    monkeypatch.setattr(AnalysisResult, "good_plays", property(lambda self: [object()]))

    def fake_report(res, out, extra=""):
        out.write_text(extra)
        return out
    monkeypatch.setattr("hoveraim.report.write_report", fake_report)
    sim = tmp_path / "sim"
    sim.write_text("")
    monkeypatch.setattr(fit_mod, "fit_presets", fake_presets)
    monkeypatch.setattr(fit_mod, "make_evaluator", lambda *a, **kw: _FakeEvaluator())
    monkeypatch.setattr(fit_mod, "sim_defaults", lambda *a, **kw: {"ShakeSmoothingHz": 6.0})
    monkeypatch.setattr(cli, "analyze", lambda *a, **kw: res)
    monkeypatch.setattr(cli, "_play_entries", lambda plays: [{"key": "a.osr", "logs": ["s.haim"]}])
    osu = tmp_path / "osu"
    osu.mkdir()
    (osu / "osu!.db").write_bytes(b"")
    base = ["--osu", str(osu), "--sim", str(sim), "--out", str(tmp_path / "r.html"), "--fits-dir",
            str(tmp_path / "fits")]
    return seen, base


def test_tune_passes_flags_to_fit_presets(tmp_path, monkeypatch, capsys):
    import hoveraim.cli as cli
    seen, base = _tune_env(tmp_path, monkeypatch)
    assert cli.main(["tune", *base, "--no-braking", "--no-stream-steadiness", "--preset", "balanced",
                     "--preset", "stable"]) == 0
    assert seen["no_braking"] is True and seen["no_stream"] is True
    assert seen["only"] == ["balanced", "stable"] and isinstance(seen["notes"], dict)
    import json
    saved = json.loads(next((tmp_path / "fits").glob("*.json")).read_text())
    assert list(saved["presets"]) == ["balanced", "stable"]  # a partial tune saves only its presets


def test_tune_prints_notes_and_ends_with_apply_hint(tmp_path, monkeypatch, capsys):
    import hoveraim.cli as cli
    _, base = _tune_env(tmp_path, monkeypatch,
                        notes={"balanced": ["Braking off: it improved landing by only 0.1% (needs 2%)."]})
    assert cli.main(["tune", *base]) == 0
    out = capsys.readouterr().out
    assert "Braking off: it improved landing by only 0.1% (needs 2%)." in out
    last = out.strip().splitlines()[-1]
    assert last.startswith("To use one: hoveraim apply balanced")
    assert "responsive" in last and "stable" in last
    assert "Braking off: it improved landing" in (tmp_path / "r.html").read_text()


def test_tune_hint_names_only_the_fitted_presets(tmp_path, monkeypatch, capsys):
    import hoveraim.cli as cli
    _, base = _tune_env(tmp_path, monkeypatch)
    assert cli.main(["tune", *base, "--preset", "stable"]) == 0
    last = capsys.readouterr().out.strip().splitlines()[-1]
    assert last == "To use one: hoveraim apply stable"


def test_old_fit_name_still_tunes(tmp_path, monkeypatch, capsys):
    import hoveraim.cli as cli
    seen, base = _tune_env(tmp_path, monkeypatch)
    assert cli.main(["fit", *base, "--no-braking"]) == 0
    assert seen["no_braking"] is True


def _saved_fit(fits, when, presets=None, notes=None):
    from datetime import datetime
    from hoveraim.history import save_fit
    return save_fit(fits, presets or _presets(), ["a.osr"], None, datetime.fromisoformat(when), notes=notes)


def test_report_keeps_latest_presets(tmp_path, monkeypatch, capsys):
    import hoveraim.cli as cli
    from hoveraim.analyze import AnalysisResult
    fits = tmp_path / "fits"
    _saved_fit(fits, "2026-12-24T09:00:00")
    _saved_fit(fits, "2026-12-26T09:00:00", {"balanced": _presets()["balanced"]},
               notes={"balanced": ["Stream steadiness off: it lowered stream wobble by only 0.8% (needs 2%)."]})
    monkeypatch.setattr(cli, "analyze", lambda *a, **kw: AnalysisResult())
    osu = tmp_path / "osu"
    osu.mkdir()
    (osu / "osu!.db").write_bytes(b"")
    out = tmp_path / "r.html"
    assert cli.main(["report", "--osu", str(osu), "--out", str(out), "--fits-dir", str(fits)]) == 0
    html = out.read_text()
    assert 'id="presets"' in html and "Responsive" in html and "Stable" in html
    assert "lowered stream wobble by only 0.8%" in html
    assert str(out) in capsys.readouterr().out


def _otd_file(tmp_path):
    import json
    p = tmp_path / "OpenTabletDriver" / "settings.json"
    p.parent.mkdir()
    p.write_text(json.dumps({"Profiles": [{"Tablet": "Wacom CTL-472", "Filters": [
        {"Path": "HoverAim.Plugin.HoverAimFilter", "Enable": True,
         "Settings": [{"Property": "ShakeSmoothingHz", "Value": 6.0}, {"Property": "PredictionEnabled",
                                                                       "Value": True}]}]}]}))
    return p


class _LiveRunner:
    """A fake machine where OTD's daemon runs and its console client works."""

    def __init__(self, ux=False):
        import subprocess
        from hoveraim.otd_process import Proc, Runner
        self.calls = []
        procs = [Proc(1, "otd-daemon", "/usr/bin/otd-daemon", ["/usr/bin/otd-daemon"])]
        if ux:
            procs.append(Proc(2, "otd-gui", "/usr/bin/otd-gui", ["/usr/bin/otd-gui"]))

        def run(args, timeout=None):
            self.calls.append(list(args))
            return subprocess.CompletedProcess(args, 0, "", "")

        def refuse(*a):
            raise AssertionError(a)
        self.runner = Runner(run=run, which={"otd": "/usr/bin/otd"}.get, processes=lambda: procs, kill=refuse,
                             spawn=refuse, sleep=lambda s: None, platform="linux", exists=lambda p: False, env={})


def test_apply_writes_and_reports(tmp_path, capsys):
    import io
    import hoveraim.cli as cli
    from hoveraim import paths
    fits = tmp_path / "fits"
    saved = _saved_fit(fits, "2026-12-26T21:05:00")
    otd = _otd_file(tmp_path)
    live = _LiveRunner(ux=True)
    out = io.StringIO()
    assert cli.apply_preset("balanced", settings=otd, runner=live.runner, fits_dir=fits, out=out) == 0
    text = out.getvalue()
    assert "2026-12-26 21:05" in text and "Wacom CTL-472" in text
    assert "7.0" in text  # balanced's shake smoothing
    assert "applied live" in text
    assert "reopen it before pressing Save" in text  # OTD's window is open
    assert ["/usr/bin/otd", "loadsettings", str(otd)] in live.calls
    last = paths.load_settings()["last_apply"]
    assert last["preset"] == "balanced" and last["fit"] == str(saved) and last["when"]


def test_apply_command_line(tmp_path, monkeypatch, capsys):
    import hoveraim.cli as cli
    import hoveraim.otd_process as otd_process
    fits = tmp_path / "fits"
    _saved_fit(fits, "2026-12-26T21:05:00")
    otd = _otd_file(tmp_path)
    monkeypatch.setattr(otd_process, "DEFAULT", _LiveRunner().runner)
    assert cli.main(["apply", "stable", "--fits-dir", str(fits), "--otd-settings", str(otd)]) == 0
    assert "applied live" in capsys.readouterr().out


def test_apply_from_a_chosen_fit_file(tmp_path):
    import io
    import hoveraim.cli as cli
    fits = tmp_path / "fits"
    old = _saved_fit(fits, "2026-12-24T09:00:00")
    pr = _presets()
    _saved_fit(fits, "2026-12-26T09:00:00", {"balanced": (dict(pr["balanced"][0], ShakeSmoothingHz=4.5),
                                                          pr["balanced"][1])})
    otd = _otd_file(tmp_path)
    out = io.StringIO()
    assert cli.apply_preset("balanced", fit_file=old, settings=otd, runner=_LiveRunner().runner, out=out) == 0
    from hoveraim.otd_apply import read_back
    assert read_back(otd)[0][1]["ShakeSmoothingHz"] == 7.0


def test_apply_preset_missing_from_every_tune(tmp_path):
    import io
    import hoveraim.cli as cli
    otd = _otd_file(tmp_path)
    before = otd.read_text()
    out = io.StringIO()
    assert cli.apply_preset("balanced", settings=otd, runner=_LiveRunner().runner, fits_dir=tmp_path / "none",
                            out=out) == 1
    assert "No saved tune has the balanced preset" in out.getvalue() and "hoveraim tune" in out.getvalue()
    assert otd.read_text() == before


def test_apply_without_the_filter_explains(tmp_path):
    import io
    import json
    import hoveraim.cli as cli
    fits = tmp_path / "fits"
    _saved_fit(fits, "2026-12-26T21:05:00")
    otd = _otd_file(tmp_path)
    otd.write_text(json.dumps({"Profiles": [{"Tablet": "X", "Filters": []}]}))
    out = io.StringIO()
    assert cli.apply_preset("balanced", settings=otd, runner=_LiveRunner().runner, fits_dir=fits, out=out) == 1
    assert "HoverAim Filter" in out.getvalue()


def test_apply_undo_nothing_to_undo(tmp_path):
    import io
    import hoveraim.cli as cli
    otd = _otd_file(tmp_path)
    out = io.StringIO()
    assert cli.apply_preset(None, undo=True, settings=otd, runner=_LiveRunner().runner, out=out) == 0
    assert "Nothing to undo" in out.getvalue()


def test_apply_then_undo(tmp_path):
    import io
    import hoveraim.cli as cli
    from hoveraim import paths
    from hoveraim.otd_apply import read_back
    fits = tmp_path / "fits"
    _saved_fit(fits, "2026-12-26T21:05:00")
    otd = _otd_file(tmp_path)
    live = _LiveRunner()
    cli.apply_preset("balanced", settings=otd, runner=live.runner, fits_dir=fits, out=io.StringIO())
    out = io.StringIO()
    assert cli.apply_preset(None, undo=True, settings=otd, runner=live.runner, out=out) == 0
    assert read_back(otd)[0][1]["ShakeSmoothingHz"] == 6.0
    assert "applied live" in out.getvalue()
    assert "last_apply" not in paths.load_settings()


def test_apply_needs_a_preset_or_undo(capsys):
    import hoveraim.cli as cli
    assert cli.main(["apply"]) == 2
    assert "hoveraim apply balanced" in capsys.readouterr().out


def test_no_old_command_names_in_messages():
    import re
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    files = list((root / "analysis" / "hoveraim").glob("*.py")) + list((root / "packaging" / "scripts").glob("*")) \
        + [root / "README.md", root / "packaging" / "INSTALL.txt"]
    bad = []
    for f in files:
        for i, line in enumerate(f.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if re.search(r"hoveraim (fit|analyze)\b|first fit\b", line):
                bad.append(f"{f.relative_to(root)}:{i}: {line.strip()}")
    assert bad == []


def test_apply_from_a_tune_before_the_braking_test_sets_braking_off(tmp_path):
    import io
    import json
    import hoveraim.cli as cli
    from hoveraim.otd_apply import read_back
    fits = tmp_path / "fits"
    pr = _presets()
    pr["balanced"] = (dict(pr["balanced"][0], BrakingWeight=4.0), pr["balanced"][1])
    old = _saved_fit(fits, "2026-12-24T09:00:00", pr)
    raw = json.loads(old.read_text())
    for e in raw["presets"].values():
        e.pop("notes", None)  # saved before tunes tested braking
    old.write_text(json.dumps(raw))
    otd = _otd_file(tmp_path)
    out = io.StringIO()
    assert cli.apply_preset("balanced", settings=otd, runner=_LiveRunner().runner, fits_dir=fits, out=out) == 0
    assert read_back(otd)[0][1]["BrakingWeight"] == 0.0
    assert "before tunes tested braking" in out.getvalue() and "hoveraim tune" in out.getvalue()


def test_apply_keeps_braking_a_new_tune_kept(tmp_path):
    import io
    import hoveraim.cli as cli
    from hoveraim.otd_apply import read_back
    fits = tmp_path / "fits"
    pr = _presets()
    pr["balanced"] = (dict(pr["balanced"][0], BrakingWeight=1.5), pr["balanced"][1])
    _saved_fit(fits, "2026-12-26T09:00:00", pr, notes={"balanced": ["Braking on: it brought stop distance down 3.0%."]})
    otd = _otd_file(tmp_path)
    assert cli.apply_preset("balanced", settings=otd, runner=_LiveRunner().runner, fits_dir=fits,
                            out=io.StringIO()) == 0
    assert read_back(otd)[0][1]["BrakingWeight"] == 1.5


class _BrokenServiceRunner:
    """OTD runs under an active systemd unit, its console client fails and the restart fails too."""

    def __init__(self):
        import subprocess
        from hoveraim.otd_process import Proc, Runner

        def run(args, timeout=None):
            ok = args[:3] == ["systemctl", "--user", "is-active"]
            return subprocess.CompletedProcess(args, 0 if ok else 1, "active\n" if ok else "", "")

        def refuse(*a):
            raise AssertionError(a)
        self.runner = Runner(run=run, which={"otd": "/usr/bin/otd", "systemctl": "/usr/bin/systemctl"}.get,
                             processes=lambda: [Proc(1, "otd-daemon", "/usr/bin/otd-daemon", None)], kill=refuse,
                             spawn=refuse, sleep=lambda s: None, platform="linux", exists=lambda p: False, env={})


def _after_write_says_how_to_undo(text, otd):
    from hoveraim.otd_apply import backups
    (b,) = backups(otd)
    assert str(b) in text and "hoveraim apply --undo" in text and "new values" in text
    assert "Traceback" not in text


def test_apply_live_failing_after_the_write_says_how_to_undo(tmp_path):
    import io
    import hoveraim.cli as cli
    from hoveraim.otd_apply import read_back
    fits = tmp_path / "fits"
    _saved_fit(fits, "2026-12-26T21:05:00")
    otd = _otd_file(tmp_path)
    out = io.StringIO()
    assert cli.apply_preset("balanced", settings=otd, runner=_BrokenServiceRunner().runner, fits_dir=fits,
                            out=out) == 1
    text = out.getvalue()
    assert "Couldn't restart the OpenTabletDriver service" in text
    _after_write_says_how_to_undo(text, otd)
    assert read_back(otd)[0][1]["ShakeSmoothingHz"] == 7.0  # the new values are in the file


def test_an_oserror_after_the_write_says_how_to_undo(tmp_path, monkeypatch):
    import io
    import hoveraim.cli as cli
    from hoveraim import paths

    def boom(**kw):
        raise PermissionError(13, "Permission denied", "settings.json")
    monkeypatch.setattr(paths, "update_settings", boom)
    fits = tmp_path / "fits"
    _saved_fit(fits, "2026-12-26T21:05:00")
    otd = _otd_file(tmp_path)
    out = io.StringIO()
    assert cli.apply_preset("balanced", settings=otd, runner=_LiveRunner().runner, fits_dir=fits, out=out) == 1
    assert "Permission denied" in out.getvalue()
    _after_write_says_how_to_undo(out.getvalue(), otd)


@pytest.mark.parametrize("where", ["mkstemp", "write_preset"])
def test_an_oserror_while_writing_leaves_no_backup(tmp_path, monkeypatch, where):
    import io
    import hoveraim.cli as cli
    from hoveraim import otd_apply

    def boom(*a, **kw):
        raise OSError(28, "No space left on device")
    if where == "mkstemp":
        monkeypatch.setattr(otd_apply.tempfile, "mkstemp", boom)
    else:
        monkeypatch.setattr(otd_apply, "write_preset", boom)
    fits = tmp_path / "fits"
    _saved_fit(fits, "2026-12-26T21:05:00")
    otd = _otd_file(tmp_path)
    before = otd.read_text()
    out = io.StringIO()
    assert cli.apply_preset("balanced", settings=otd, runner=_LiveRunner().runner, fits_dir=fits, out=out) == 1
    assert "No space left on device" in out.getvalue()
    assert otd.read_text() == before and otd_apply.backups(otd) == []
    assert "hoveraim apply --undo" not in out.getvalue()
