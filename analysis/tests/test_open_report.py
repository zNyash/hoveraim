"""tune, report and progress open the report they wrote in the browser, when someone is there to see it."""
import pytest

import hoveraim.browser as browser
import hoveraim.cli as cli
import hoveraim.menu as menu
from test_cli import _osu_dir, _presets


@pytest.fixture
def opened(monkeypatch):
    got = []
    monkeypatch.setattr(browser, "open_in_browser", got.append)
    monkeypatch.setattr(cli, "_tty", lambda: True)
    monkeypatch.delenv("HOVERAIM_NO_OPEN", raising=False)
    return got


def _argv(tmp_path, cmd, osu, logs):
    out = tmp_path / ("p.html" if cmd == "progress" else "r.html")
    argv = [cmd, "--osu", str(osu), "--logs", str(logs), "--plays", str(tmp_path / "none"), "--out", str(out),
            "--threads", "1"]
    if cmd == "tune":
        argv += ["--fits-dir", str(tmp_path / "fits")]
    if cmd == "progress":
        argv += ["--cache", str(tmp_path / "pc")]
    return argv, out


@pytest.fixture
def fake_tune(monkeypatch):
    import hoveraim.fit as fit_mod

    class Ev:
        def close(self):
            pass

        def terminate(self):
            pass
    monkeypatch.setattr(fit_mod, "fit_presets", lambda plays, base, **kw: _presets())
    monkeypatch.setattr(fit_mod, "make_evaluator", lambda *a, **kw: Ev())


def _main(argv, capsys):
    rc = cli.main(argv)
    out = capsys.readouterr().out
    if rc == 1 and "not found" in out:
        pytest.skip("HoverAim.Sim not built")
    return rc, out


@pytest.mark.parametrize("cmd", ["tune", "report", "progress"])
def test_opens_the_report_once_when_interactive(cmd, tmp_path, opened, fake_tune, capsys):
    osu, logs = _osu_dir(tmp_path)
    argv, out = _argv(tmp_path, cmd, osu, logs)
    rc, printed = _main(argv, capsys)
    assert rc == 0 and opened == [out]
    assert str(out) in printed  # the path is still printed


def test_an_unchanged_tune_opens_its_report_too(tmp_path, opened, fake_tune, capsys):
    osu, logs = _osu_dir(tmp_path)
    argv, out = _argv(tmp_path, "tune", osu, logs)
    _main(argv, capsys)
    rc, printed = _main(argv, capsys)
    assert "Nothing changed" in printed and opened == [out, out]


@pytest.mark.parametrize("how", ["flag", "env", "script"])
def test_not_opened(how, tmp_path, opened, fake_tune, monkeypatch, capsys):
    osu, logs = _osu_dir(tmp_path)
    argv, _ = _argv(tmp_path, "report", osu, logs)
    if how == "flag":
        argv.append("--no-open")
    elif how == "env":
        monkeypatch.setenv("HOVERAIM_NO_OPEN", "1")
    else:
        monkeypatch.setattr(cli, "_tty", lambda: False)
    assert _main(argv, capsys)[0] == 0
    assert opened == []


@pytest.mark.parametrize("cmd", ["tune", "report", "progress"])
def test_no_open_is_an_option(cmd):
    assert cli.build_parser().parse_args([cmd, "--no-open"]).no_open


def test_opening_failures_are_silent(tmp_path, monkeypatch, capsys):
    import webbrowser

    def boom(*a, **k):
        raise RuntimeError("no browser")
    monkeypatch.setattr(webbrowser, "open", boom)
    browser.open_in_browser(tmp_path / "r.html")  # no error


def test_the_menu_opens_it_once(tmp_path, opened, capsys, monkeypatch):
    osu, logs = _osu_dir(tmp_path)
    monkeypatch.setattr(cli, "DEFAULT_REPORT", tmp_path / "r.html")
    argv, out = _argv(tmp_path, "report", osu, logs)
    answers = iter(["3", "", "q"])
    monkeypatch.setattr("hoveraim.update.maybe_offer_update", lambda cmd: None)
    menu.run_menu(dispatch=lambda a: cli.main(argv), input_fn=lambda prompt: next(answers),
                  apply_fn=lambda *a, **k: 0)
    assert opened == [out]
