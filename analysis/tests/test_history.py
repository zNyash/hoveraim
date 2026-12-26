import json
from datetime import datetime

import hoveraim.cli as cli
from hoveraim.history import fit_version, load_fits, save_fit
from test_cli import _presets


def _save(d, when, presets=None, report=None):
    return save_fit(d, presets or _presets(), ["a.osr", "tosu:x@1"], report, when)


def test_save_load_round_trip(tmp_path):
    pr = _presets()
    pr["responsive"] = (None, {})
    pr["stable"][1]["lag_fast_ms"] = float("nan")
    rep = tmp_path / "report.html"
    rep.write_text("<html>r</html>")
    p = _save(tmp_path / "fits", datetime(2026, 12, 24, 14, 3, 9), pr, rep)
    assert p.name == "2026-12-24_140309.json"
    assert p.with_suffix(".html").read_text() == "<html>r</html>"
    raw = json.loads(p.read_text())  # strict JSON: no NaN tokens
    assert set(raw) >= {"when", "version", "plays", "presets"}
    (f,) = load_fits(tmp_path / "fits")
    assert f["when"] == "2026-12-24T14:03:09"
    assert f["plays"] == [{"key": "a.osr", "logs": []}, {"key": "tosu:x@1", "logs": []}]
    assert f["presets"]["responsive"] is None
    assert f["presets"]["balanced"]["params"]["ShakeSmoothingHz"] == 7.0
    assert f["presets"]["stable"]["metrics"]["lag_fast_ms"] is None


def test_load_in_time_order_and_skips_junk(tmp_path):
    d = tmp_path / "fits"
    _save(d, datetime(2026, 12, 25, 9, 0, 0))
    _save(d, datetime(2026, 12, 24, 9, 0, 0))
    (d / "broken.json").write_text("{not json")
    assert [f["when"] for f in load_fits(d)] == ["2026-12-24T09:00:00", "2026-12-25T09:00:00"]
    assert load_fits(tmp_path / "missing") == []


def test_same_second_does_not_overwrite(tmp_path):
    d = tmp_path / "fits"
    a = _save(d, datetime(2026, 12, 24, 9, 0, 0))
    b = _save(d, datetime(2026, 12, 24, 9, 0, 0))
    assert a != b and len(load_fits(d)) == 2


def test_fit_version_is_a_string():
    assert isinstance(fit_version(), str) and fit_version()


def test_presets_prints_latest(tmp_path, capsys):
    d = tmp_path / "fits"
    _save(d, datetime(2026, 12, 24, 9, 0, 0))
    pr = _presets()
    pr["balanced"] = (dict(pr["balanced"][0], ShakeSmoothingHz=4.5), pr["balanced"][1])
    _save(d, datetime(2026, 12, 25, 10, 30, 0), pr)
    assert cli.main(["presets", "--fits-dir", str(d)]) == 0
    out = capsys.readouterr().out
    assert out.splitlines()[0] == "Tune from 2026-12-25 10:30 on 2 plays:"
    assert "4.5" in out and "Shake smoothing" in out


def test_presets_all_one_line_per_fit(tmp_path, capsys):
    d = tmp_path / "fits"
    _save(d, datetime(2026, 12, 24, 9, 0, 0))
    pr = _presets()
    pr["responsive"] = (None, {})
    _save(d, datetime(2026, 12, 25, 10, 30, 0), pr)
    assert cli.main(["presets", "--all", "--fits-dir", str(d)]) == 0
    lines = capsys.readouterr().out.strip().splitlines()
    assert len(lines) == 2
    assert lines[0].startswith("2026-12-24 09:00  2 plays  responsive 8.2/0.90/0.00/0.00")
    assert "stable 6.0/0.20/0.00/0.00" in lines[0]
    assert "responsive –" in lines[1]


def test_presets_without_fits(tmp_path, capsys):
    assert cli.main(["presets", "--fits-dir", str(tmp_path / "none")]) == 0
    assert capsys.readouterr().out.strip() == "No tunes yet: run hoveraim tune first."
    assert cli.main(["presets", "--all", "--fits-dir", str(tmp_path / "none")]) == 0
    assert capsys.readouterr().out.strip() == "No tunes yet: run hoveraim tune first."


def test_plays_carry_their_log_names_and_old_files_still_load(tmp_path, capsys):
    from hoveraim.history import play_entries
    d = tmp_path / "fits"
    plays = [{"key": "a.osr", "logs": ["2026-12-24_062841.haim"]}, {"key": "tosu:x@1-2", "logs": ["b.haim"]}]
    save_fit(d, _presets(), plays, None, datetime(2026, 12, 25, 9, 0, 0))
    (d / "2026-12-24_090000.json").write_text(json.dumps(
        {"when": "2026-12-24T09:00:00", "version": "x", "plays": ["old.osr"],
         "presets": {"responsive": None, "balanced": None, "stable": None}}))
    old, new = load_fits(d)
    assert play_entries(new) == plays
    assert play_entries(old) == [{"key": "old.osr", "logs": []}]
    assert cli.main(["presets", "--all", "--fits-dir", str(d)]) == 0
    lines = capsys.readouterr().out.strip().splitlines()
    assert lines[0].startswith("2026-12-24 09:00  1 plays") and lines[1].startswith("2026-12-25 09:00  2 plays")


def test_save_fit_keeps_phase_timings(tmp_path):
    t = [{"phase": "responsive", "seconds": 12.5, "sim_sets": 40, "plays": 28}]
    p = save_fit(tmp_path / "fits", _presets(), ["a.osr"], None, datetime(2026, 12, 24, 9, 0, 0), timings=t)
    assert json.loads(p.read_text())["timings"] == t


def test_new_fits_have_no_habit_curve(tmp_path):
    p = save_fit(tmp_path, _presets(), ["a.osr"], None, datetime(2026, 12, 25, 9, 0, 0))
    assert "habit_curve" not in json.loads(p.read_text())


def test_old_fit_with_habit_curve_still_loads(tmp_path):
    (tmp_path / "old.json").write_text(json.dumps({"when": "2026-12-24T09:00:00", "version": "x",
        "plays": ["old.osr"], "habit_curve": [{"TravelMm": 0, "Multiplier": 0}], "presets": {}}))
    assert len(load_fits(tmp_path)) == 1


def test_save_fit_keeps_notes(tmp_path):
    from hoveraim.history import preset_notes
    notes = {"balanced": ["Braking off: it improved landing by only 0.1% (needs 2%)."], "stable": []}
    p = save_fit(tmp_path, _presets(), ["a.osr"], None, datetime(2026, 12, 26, 9, 0, 0), notes=notes)
    raw = json.loads(p.read_text())
    assert raw["presets"]["balanced"]["notes"] == notes["balanced"]
    (f,) = load_fits(tmp_path)
    got = preset_notes(f)
    assert got["balanced"] == notes["balanced"] and got["stable"] == [] and got["responsive"] == []


def test_partial_fit_saves_only_its_presets(tmp_path):
    pr = {"balanced": _presets()["balanced"]}
    p = save_fit(tmp_path, pr, ["a.osr"], None, datetime(2026, 12, 26, 9, 0, 0))
    assert list(json.loads(p.read_text())["presets"]) == ["balanced"]


def test_latest_presets_falls_back_to_older_full_fit(tmp_path):
    from hoveraim.history import latest_presets
    old = _save(tmp_path, datetime(2026, 12, 24, 9, 0, 0))  # from before notes existed: strip them to be sure
    raw = json.loads(old.read_text())
    for e in raw["presets"].values():
        if e:
            e.pop("notes", None)
    old.write_text(json.dumps(raw))
    pr = _presets()
    new_bal = (dict(pr["balanced"][0], ShakeSmoothingHz=4.5), pr["balanced"][1])
    save_fit(tmp_path, {"balanced": new_bal}, ["b.osr"], None, datetime(2026, 12, 26, 9, 0, 0),
             notes={"balanced": ["Braking off (--no-braking)."]})
    got = latest_presets(load_fits(tmp_path))
    assert list(got) == ["responsive", "balanced", "stable"]
    params, metrics, notes, fit = got["balanced"]
    assert params["ShakeSmoothingHz"] == 4.5 and notes == ["Braking off (--no-braking)."]
    assert fit["when"] == "2026-12-26T09:00:00"
    for name in ("responsive", "stable"):
        params, metrics, notes, fit = got[name]
        assert params == pr[name][0] and notes == [] and fit["when"] == "2026-12-24T09:00:00"


def test_latest_presets_skips_a_preset_no_fit_has(tmp_path):
    from hoveraim.history import latest_presets
    pr = _presets()
    pr["stable"] = (None, {})
    _save(tmp_path, datetime(2026, 12, 24, 9, 0, 0), pr)
    assert "stable" not in latest_presets(load_fits(tmp_path))
    assert latest_presets([]) == {}
