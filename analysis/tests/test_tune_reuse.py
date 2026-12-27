"""A tune with nothing new to work on is shown again at once; --fresh forces a new run."""
import json
import os

import pytest

from test_cli import _osu_dir, _presets


@pytest.fixture
def tune(tmp_path, monkeypatch, capsys):
    import hoveraim.cli as cli
    import hoveraim.fit as fit_mod
    osu, logs = _osu_dir(tmp_path)
    calls = {"fit": 0, "evaluator": 0}

    def fake_presets(plays, base, **kw):
        calls["fit"] += 1
        return _presets()

    class Ev:
        def close(self):
            pass

        def terminate(self):
            pass

    def make(*a, **kw):
        calls["evaluator"] += 1
        return Ev()
    monkeypatch.setattr(fit_mod, "fit_presets", fake_presets)
    monkeypatch.setattr(fit_mod, "make_evaluator", make)

    def run(*extra):
        rc = cli.main(["tune", "--osu", str(osu), "--logs", str(logs), "--plays", str(tmp_path / "none"),
                       "--out", str(tmp_path / "r.html"), "--fits-dir", str(tmp_path / "fits"), "--threads", "1",
                       *extra])
        out = capsys.readouterr().out
        if rc == 1 and "not found" in out:
            pytest.skip("HoverAim.Sim not built")
        return rc, out
    run.calls, run.osu, run.logs, run.fits = calls, osu, logs, tmp_path / "fits"
    run.report = tmp_path / "r.html"
    return run


def _table(out: str) -> str:
    return out[out.index("Tuned on"):out.index("Report:")]


def test_unchanged_tune_is_shown_again_without_simulating(tune):
    rc, first = tune()
    assert rc == 0 and tune.calls == {"fit": 1, "evaluator": 1}
    (saved,) = tune.fits.glob("*.json")
    assert json.loads(saved.read_text())["input_key"]
    report = tune.report.read_text()
    tune.report.unlink()
    from hoveraim.history import load_fits, when_label
    when = when_label(load_fits(tune.fits)[-1])
    rc, again = tune()
    assert rc == 0 and tune.calls == {"fit": 1, "evaluator": 1}
    assert (f"Nothing changed since your tune of {when}: showing it again (use --fresh for a new run)."
            in again)
    assert _table(again) == _table(first)
    assert "hoveraim apply balanced" in again
    assert tune.report.read_text() == report  # the report is written again, the same
    assert len(list(tune.fits.glob("*.json"))) == 1  # nothing new saved


def test_fresh_tunes_again(tune):
    tune()
    rc, out = tune("--fresh")
    assert rc == 0 and tune.calls["fit"] == 2 and "Nothing changed" not in out


@pytest.mark.parametrize("extra", [("--preset", "balanced"), ("--no-braking",), ("--no-stream-steadiness",)])
def test_other_options_tune_again(tune, extra):
    tune()
    rc, out = tune(*extra)
    assert tune.calls["fit"] == 2 and "Nothing changed" not in out


def test_a_changed_play_tunes_again(tune):
    tune()
    log = next(tune.logs.glob("*.haim"))
    st = log.stat()
    os.utime(log, ns=(st.st_atime_ns, st.st_mtime_ns + 3_000_000_000))
    rc, out = tune()
    assert tune.calls["fit"] == 2 and "Nothing changed" not in out


def test_a_tune_saved_before_input_keys_is_never_reused(tune):
    tune()
    (saved,) = tune.fits.glob("*.json")
    d = json.loads(saved.read_text())
    del d["input_key"]
    saved.write_text(json.dumps(d))
    rc, out = tune()
    assert tune.calls["fit"] == 2 and "Nothing changed" not in out


def test_tune_input_key():
    from hoveraim.fit import tune_input_key
    a = tune_input_key([], {"only": ["balanced"], "no_braking": False}, "1.0")
    assert a == tune_input_key([], {"no_braking": False, "only": ["balanced"]}, "1.0")
    assert a != tune_input_key([], {"only": ["balanced"], "no_braking": True}, "1.0")
    assert a != tune_input_key([], {"only": ["balanced"], "no_braking": False}, "1.1")


def test_report_has_fresh_too():
    from hoveraim.cli import build_parser
    assert build_parser().parse_args(["report", "--fresh"]).fresh
    assert build_parser().parse_args(["tune", "--fresh"]).fresh


def test_changed_code_tunes_again(tune, monkeypatch):
    import hoveraim.analysis_cache as ac
    tune()
    monkeypatch.setattr(ac, "_source_hash", lambda: "some other code")
    rc, out = tune()
    assert tune.calls["fit"] == 2 and "Nothing changed" not in out


def test_tune_input_key_sees_the_sync():
    from types import SimpleNamespace

    from hoveraim.fit import tune_input_key
    from hoveraim.mapping import Playfield

    def play(pf):
        sync = SimpleNamespace(pf=pf, offset_s=0.1, speed=1.0, drift=0.0)
        return SimpleNamespace(tosu=None, replay=None, replay_path="a.osr", log=SimpleNamespace(paths=[]), sync=sync)
    a = tune_input_key([play(Playfield())], {}, "1")
    assert a == tune_input_key([play(Playfield())], {}, "1")
    assert a != tune_input_key([play(Playfield(2.0, 384.0, 126.0))], {}, "1")  # another osu! resolution


def test_sim_stamp_covers_every_dll_and_json_next_to_it(tmp_path):
    import os

    from hoveraim.fit import sim_stamp
    sim = tmp_path / "HoverAim.Sim"
    sim.write_bytes(b"apphost")
    (tmp_path / "HoverAim.Core.dll").write_bytes(b"core")
    (tmp_path / "HoverAim.Sim.runtimeconfig.json").write_text("{}")
    a = sim_stamp(sim)
    assert a == sim_stamp(sim)
    (tmp_path / "HoverAim.Core.dll").write_bytes(b"core, rebuilt")
    b = sim_stamp(sim)
    assert b != a
    (tmp_path / "HoverAim.Sim.runtimeconfig.json").write_text('{"x": 1}')
    assert sim_stamp(sim) != b


def test_other_simulator_defaults_tune_again(tune, monkeypatch):
    import hoveraim.fit as fit_mod
    tune()
    real = fit_mod.sim_defaults
    monkeypatch.setattr(fit_mod, "sim_defaults", lambda sim: dict(real(sim), GapResetMs=99.0))
    rc, out = tune()
    assert tune.calls["fit"] == 2 and "Nothing changed" not in out
