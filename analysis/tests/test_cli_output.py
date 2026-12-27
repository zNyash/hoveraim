"""What tune, presets and apply print: a snapshot taken before they moved into their own modules. Temp paths are
<tmp>, digits #."""
import io
import json
import os
import re
from pathlib import Path

import pytest

from test_cli import _LiveRunner, _osu_dir, _otd_file, _presets, _saved_fit

FIXTURE = Path(__file__).parent / "data" / "cli_output_reference.json"


def _norm(text: str, tmp: Path) -> str:
    for root in sorted({str(tmp), str(tmp.resolve())}, key=len, reverse=True):  # Windows may name the folder in its short 8.3 form
        text = text.replace(root, "<tmp>")
    text = text.replace("\\", "/")  # Windows prints backslashes; the fixture has forward slashes
    text = re.sub(r"fits\d?[/\\]\d{4}-\d\d-\d\d_\d+(-\d+)?\.json", "fits/<tune>.json", text)  # -1: same second
    return re.sub(r"\d", "#", text)


class _WinTmp:
    def __init__(self, s):
        self.s = s

    def __str__(self):
        return self.s

    def resolve(self):
        return self


def test_norm_reads_windows_paths_like_posix_ones():
    posix = _norm("saved /tmp/pytest-1/t0/fits2/2026-01-02_030405-1.json and /tmp/pytest-1/t0/r.html", _WinTmp("/tmp/pytest-1/t0"))
    root = r"C:\Users\x\AppData\Local\Temp\pytest-1\t0"
    win = _norm(f"saved {root}\\fits2\\2026-01-02_030405-1.json and {root}\\r.html", _WinTmp(root))
    assert posix == "saved <tmp>/fits/<tune>.json and <tmp>/r.html"
    assert win == posix


def _scenarios(tmp_path, monkeypatch, capsys):
    import hoveraim.cli as cli
    import hoveraim.fit as fit_mod
    import hoveraim.otd_process as otd_process
    out = {}
    osu, logs = _osu_dir(tmp_path)

    class Ev:
        def close(self):
            pass

        def terminate(self):
            pass

    notes_for = {"balanced": ["Stream steadiness off: it lowered stream wobble by only 0.8% (needs 2%)."]}

    def fake_presets(plays, base, **kw):
        kw["notes"].update(notes_for)
        return _presets()
    monkeypatch.setattr(fit_mod, "fit_presets", fake_presets)
    monkeypatch.setattr(fit_mod, "make_evaluator", lambda *a, **kw: Ev())
    monkeypatch.setattr(otd_process, "DEFAULT", _LiveRunner().runner)

    def tune(*extra):
        rc = cli.main(["tune", "--osu", str(osu), "--logs", str(logs), "--plays", str(tmp_path / "none"),
                       "--out", str(tmp_path / "r.html"), "--fits-dir", str(tmp_path / "fits"), "--threads", "1",
                       *extra])
        text = capsys.readouterr().out
        if rc == 1 and "not found" in text:
            pytest.skip("HoverAim.Sim not built")
        return rc, _norm(text, tmp_path)
    out["tune_fresh"] = tune()
    out["tune_again"] = tune()
    out["tune_fresh_only_balanced"] = tune("--fresh", "--preset", "balanced")

    fits = tmp_path / "fits2"
    assert cli.main(["presets", "--fits-dir", str(fits)]) == 0
    out["presets_none"] = (0, _norm(capsys.readouterr().out, tmp_path))
    _saved_fit(fits, "2026-12-24T09:00:00")
    _saved_fit(fits, "2026-12-26T09:00:00", {"balanced": _presets()["balanced"]}, notes=notes_for)
    for name, extra in (("presets", []), ("presets_all", ["--all"])):
        rc = cli.main(["presets", "--fits-dir", str(fits), *extra])
        out[name] = (rc, _norm(capsys.readouterr().out, tmp_path))
    only = tmp_path / "fits3"
    _saved_fit(only, "2026-12-26T09:00:00")
    cli.main(["presets", "--fits-dir", str(only)])
    out["presets_one_tune"] = (0, _norm(capsys.readouterr().out, tmp_path))

    otd = _otd_file(tmp_path)
    live = _LiveRunner(ux=True)
    for name, args, kw in (("apply", ("balanced",), {}), ("apply_undo", (None,), {"undo": True}),
                           ("apply_missing", ("responsive",), {"fits_dir": tmp_path / "nowhere"})):
        buf = io.StringIO()
        rc = cli.apply_preset(*args, settings=otd, runner=live.runner, out=buf, **{"fits_dir": fits, **kw})
        out[name] = (rc, _norm(buf.getvalue(), tmp_path))
    return out


def test_tune_presets_and_apply_print_what_they_printed(tmp_path, monkeypatch, capsys):
    got = _scenarios(tmp_path, monkeypatch, capsys)
    if os.environ.get("HOVERAIM_REGEN") == "1":
        FIXTURE.write_text(json.dumps(got, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    want = json.loads(FIXTURE.read_text(encoding="utf-8"))
    got = json.loads(json.dumps(got, sort_keys=True))
    assert sorted(got) == sorted(want)
    import difflib
    for name in want:
        diff = "\n".join(difflib.unified_diff(str(want[name]).splitlines(), str(got[name]).splitlines(), lineterm=""))
        assert got[name] == want[name], f"{name}\n{diff}"


def test_the_scenarios_print_what_they_claim(tmp_path, monkeypatch, capsys):
    got = _scenarios(tmp_path, monkeypatch, capsys)
    assert "Time per phase" in got["tune_fresh"][1] and "Tune saved to" in got["tune_fresh"][1]
    assert "Nothing changed since your tune" in got["tune_again"][1] and "Time per phase" not in got["tune_again"][1]
    assert "Notes:" in got["tune_fresh"][1] and "hoveraim apply" in got["tune_fresh"][1]
    assert "Each preset comes from the newest tune" in got["presets"][1]
    assert "applied live" in got["apply"][1] and "Put back" in got["apply_undo"][1]


def test_cli_names_tests_patch_still_work(tmp_path, monkeypatch, capsys):
    import hoveraim.cli as cli
    import hoveraim.fit as fit_mod
    import hoveraim.report as report_mod
    osu, logs = _osu_dir(tmp_path)
    seen = {k: 0 for k in ("analyze", "open_report", "play_entries", "fit_presets", "make_evaluator", "sim_defaults",
                           "write_report")}
    real_analyze, real_write, real_defaults = cli.analyze, report_mod.write_report, fit_mod.sim_defaults

    def spy(name, fn):
        def wrapped(*a, **k):
            seen[name] += 1
            return fn(*a, **k)
        return wrapped

    class Ev:
        def close(self):
            pass

        def terminate(self):
            pass
    monkeypatch.setattr(cli, "analyze", spy("analyze", real_analyze))
    monkeypatch.setattr(cli, "_open_report", spy("open_report", lambda args, out: None))
    monkeypatch.setattr(cli, "_play_entries", spy("play_entries", lambda plays: [{"key": "a.osr", "logs": ["s.haim"]}]))
    monkeypatch.setattr(fit_mod, "fit_presets", spy("fit_presets", lambda plays, base, **kw: _presets()))
    monkeypatch.setattr(fit_mod, "make_evaluator", spy("make_evaluator", lambda *a, **kw: Ev()))
    monkeypatch.setattr(fit_mod, "sim_defaults", spy("sim_defaults", real_defaults))
    monkeypatch.setattr(report_mod, "write_report", spy("write_report", real_write))
    monkeypatch.setattr(cli, "DATA", tmp_path / "data")
    rc = cli.main(["tune", "--osu", str(osu), "--logs", str(logs), "--plays", str(tmp_path / "none"),
                   "--out", str(tmp_path / "r.html"), "--fits-dir", str(tmp_path / "fits"), "--threads", "1"])
    text = capsys.readouterr().out
    if rc == 1 and "not found" in text:
        pytest.skip("HoverAim.Sim not built")
    assert rc == 0 and all(v >= 1 for v in seen.values()), seen
    assert (tmp_path / "data" / "cache" / "analysis").is_dir()  # cli.DATA decides where the cache goes
    (saved,) = (tmp_path / "fits").glob("*.json")
    assert json.loads(saved.read_text())["plays"] == [{"key": "a.osr", "logs": ["s.haim"]}]
    # the dispatch calls cli._presets, apply_preset and _tune by name
    monkeypatch.setattr(cli, "_presets", lambda args: 41)
    monkeypatch.setattr(cli, "_tune", lambda args: 42)
    assert cli.main(["presets"]) == 41
    assert cli.main(["tune", "--osu", str(osu)]) == 42
    monkeypatch.setattr(cli, "apply_preset", lambda *a, **k: 43)
    assert cli.main(["apply", "balanced"]) == 43
    monkeypatch.setattr(cli, "_tty", lambda: False)
    assert cli._tty() is False


def test_cli_keeps_the_names_it_always_had():
    import hoveraim.cli as cli
    from hoveraim.commands import apply, presets, tune
    assert cli.format_presets(_presets()) == presets.format_presets(_presets())
    for name in ("_tune", "_presets", "apply_preset", "format_presets", "PRESET_ROWS", "METRIC_ROWS", "APPLY_ROWS",
                 "analyze", "_tty", "_open_report", "_play_entries", "DATA", "DEFAULT_REPORT", "DEFAULT_PLAYS"):
        assert hasattr(cli, name), name
    assert callable(tune.print_tune) and callable(apply.apply_preset) and callable(presets.presets)


def test_the_installer_spec_bundles_every_module():
    spec = (Path(__file__).resolve().parents[2] / "packaging" / "hoveraim.spec").read_text(encoding="utf-8")
    assert 'hiddenimports=collect_submodules("hoveraim")' in spec


def test_help_does_not_load_the_command_modules():
    import subprocess
    import sys
    code = ("import sys, hoveraim.cli as c\ntry: c.main(['-h'])\nexcept SystemExit: pass\n"
            "print('LOADED:' + ','.join(m for m in sys.modules if m.startswith('hoveraim.commands')))\n")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout
    assert out.strip().splitlines()[-1] == "LOADED:"


def test_the_table_prints_before_the_tune_is_saved(tmp_path, monkeypatch, capsys):
    import hoveraim.cli as cli
    import hoveraim.fit as fit_mod
    import hoveraim.history as history
    osu, logs = _osu_dir(tmp_path)

    class Ev:
        def close(self):
            pass

        def terminate(self):
            pass
    monkeypatch.setattr(fit_mod, "fit_presets", lambda plays, base, **kw: _presets())
    monkeypatch.setattr(fit_mod, "make_evaluator", lambda *a, **kw: Ev())
    monkeypatch.setattr(history, "save_fit", lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(OSError):
        cli.main(["tune", "--osu", str(osu), "--logs", str(logs), "--plays", str(tmp_path / "none"),
                  "--out", str(tmp_path / "r.html"), "--fits-dir", str(tmp_path / "fits"), "--threads", "1"])
    text = capsys.readouterr().out
    if "not found" in text and "Tuned on" not in text:
        pytest.skip("HoverAim.Sim not built")
    assert "Tuned on" in text and "Time per phase" in text and "Tune saved" not in text


def test_movement_tables_compare_by_identity():
    from hoveraim.metrics import MovementTable
    a, b = MovementTable.empty(), MovementTable.empty()
    assert (a == a) is True and (a == b) is False
