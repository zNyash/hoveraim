"""The numbered menu you get when hoveraim starts with no arguments (double-click on Windows)."""
import os
import re
import sys
from pathlib import Path

import pytest

import hoveraim
from hoveraim import cli, menu


def _inputs(*answers):
    """An input() that returns the answers in order, then raises EOFError like a closed stdin."""
    it = iter(answers)

    def fake(prompt=""):
        print(prompt, end="")  # the real input() writes its prompt to stdout
        try:
            a = next(it)
        except StopIteration:
            raise EOFError from None
        if isinstance(a, BaseException):
            raise a
        return a
    return fake


class Dispatch:
    def __init__(self, result=0):
        self.calls = []
        self.result = result

    def __call__(self, argv):
        self.calls.append(argv)
        r = self.result
        if isinstance(r, BaseException):
            raise r
        return r


class Apply:
    def __init__(self):
        self.calls = []

    def __call__(self, name, **kw):
        self.calls.append(name)
        return 0


def _run(*answers, dispatch=None, opened=None, apply=None):
    d = dispatch or Dispatch()
    rc = menu.run_menu(dispatch=d, input_fn=_inputs(*answers),
                       open_report=(opened.append if opened is not None else lambda p: None),
                       apply_fn=apply or Apply())
    return rc, d


@pytest.mark.parametrize("choice,argv", [("1", ["tune"]), ("3", ["report"]), ("4", ["presets"]),
                                         ("5", ["progress"]), ("6", ["record"]), ("7", ["doctor"]),
                                         ("8", ["set-osu"]), ("9", ["clean"]), ("0", ["--help"])])
def test_each_choice_runs_its_command(choice, argv, capsys):
    rc, d = _run(choice, "", "q")
    assert rc == 0
    assert d.calls == [argv]
    assert "Press Enter to return to the menu" in capsys.readouterr().out


def test_header_shows_version_and_all_choices(capsys):
    _run("q")
    out = capsys.readouterr().out
    assert f"HoverAim {hoveraim.__version__}" in out
    for label in ("Tune the filter to your plays (tune)", "Put a preset into OpenTabletDriver (apply)",
                  "Write and open the report (report)", "Show saved presets (presets)",
                  "Progress over time (progress)", "Record while playing (record)", "Check setup (doctor)",
                  "Set osu! folder (set-osu)", "Delete unused logs (clean)", "Help (all commands)", "Quit"):
        assert label in out
    assert "clean --all" not in out


@pytest.mark.parametrize("word", ["q", "Q", "quit", "exit", " EXIT "])
def test_quit_words(word):
    rc, d = _run(word)
    assert rc == 0 and d.calls == []


def test_invalid_input_reprompts(capsys):
    rc, d = _run("10", "", "banana", "4", "", "q")
    assert d.calls == [["presets"]]
    out = capsys.readouterr().out
    assert out.count("Choose") >= 5
    assert "Type a number from 0 to 9, or q to quit." in out


def test_exception_inside_a_command_returns_to_the_menu(capsys):
    rc, d = _run("7", "", "4", "", "q", dispatch=Dispatch(RuntimeError("boom")))
    assert rc == 0 and len(d.calls) == 2
    cap = capsys.readouterr()
    out = cap.out + cap.err
    assert "boom" in out and "Press Enter to return to the menu" in out


def test_system_exit_inside_a_command_returns_to_the_menu(capsys):
    rc, d = _run("9", "", "7", "", "q", dispatch=Dispatch(SystemExit(2)))
    assert rc == 0 and len(d.calls) == 2


def test_ctrl_c_inside_a_command_returns_to_the_menu(capsys):
    rc, d = _run("6", "", "q", dispatch=Dispatch(KeyboardInterrupt()))
    assert rc == 0 and d.calls == [["record"]]
    assert "Stopped" in capsys.readouterr().out


def test_nonzero_exit_code_is_shown(capsys):
    _run("1", "", "q", dispatch=Dispatch(1))
    assert "exit code 1" in capsys.readouterr().out


@pytest.mark.parametrize("stop", [EOFError(), KeyboardInterrupt()])
def test_eof_or_ctrl_c_at_the_prompt_quits(stop):
    rc, d = _run(stop)
    assert rc == 0 and d.calls == []


def test_eof_at_press_enter_quits():
    rc, d = _run("7")  # input runs out at "Press Enter"
    assert rc == 0 and d.calls == [["doctor"]]


def test_tune_report_and_progress_open_the_new_report(tmp_path, monkeypatch, capsys):
    report, progress = tmp_path / "report.html", tmp_path / "progress.html"
    monkeypatch.setattr(cli, "DEFAULT_REPORT", report)
    monkeypatch.setattr(cli, "DEFAULT_PROGRESS", progress)
    n = []

    def writes(argv):
        n.append(1)
        out = {"tune": report, "report": report, "progress": progress}[argv[0]]
        out.write_text(f"<html>{len(n)}")
        # Windows can stamp two quick writes with the same time: move each one a second on, as real runs are
        t = 1_000_000_000 * (1_700_000_000 + len(n))
        os.utime(out, ns=(t, t))
        return 0
    opened = []
    _run("1", "", "3", "", "5", "", "q", dispatch=writes, opened=opened)  # no tune saved: no apply prompt
    assert opened == [report, report, progress]
    assert str(report) in capsys.readouterr().out


def test_report_not_opened_when_the_command_did_not_write_it(tmp_path, monkeypatch):
    report = tmp_path / "report.html"
    report.write_text("old")
    monkeypatch.setattr(cli, "DEFAULT_REPORT", report)
    opened = []
    _run("1", "", "q", dispatch=Dispatch(1), opened=opened)
    assert opened == []


def test_no_args_on_a_terminal_opens_the_menu(monkeypatch):
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True, raising=False)
    seen = []
    monkeypatch.setattr(menu, "run_menu", lambda **kw: seen.append(kw) or 0)
    monkeypatch.setattr(sys, "argv", ["hoveraim"])
    assert cli.main() == 0
    assert cli.main([]) == 0
    assert len(seen) == 2


def test_no_args_without_a_terminal_is_unchanged(monkeypatch, capsys):
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False, raising=False)
    monkeypatch.setattr(menu, "run_menu", lambda **kw: pytest.fail("menu opened without a terminal"))
    monkeypatch.setattr(sys, "argv", ["hoveraim"])
    with pytest.raises(SystemExit) as e:
        cli.main()
    assert e.value.code == 2
    assert "usage: hoveraim" in capsys.readouterr().err


def test_menu_subcommand_opens_it(monkeypatch):
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False, raising=False)
    seen = []
    monkeypatch.setattr(menu, "run_menu", lambda **kw: seen.append(kw) or 0)
    assert cli.main(["menu"]) == 0
    assert len(seen) == 1


def test_arguments_bypass_the_menu(monkeypatch, capsys):
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True, raising=False)
    monkeypatch.setattr(menu, "run_menu", lambda **kw: pytest.fail("menu opened with arguments"))
    with pytest.raises(SystemExit) as e:
        cli.main(["--help"])
    assert e.value.code == 0
    assert "usage: hoveraim" in capsys.readouterr().out


def test_version_flag(capsys):
    with pytest.raises(SystemExit) as e:
        cli.main(["--version"])
    assert e.value.code == 0
    assert capsys.readouterr().out.strip() == f"hoveraim {hoveraim.__version__}"


def test_version_matches_pyproject():
    text = (Path(__file__).resolve().parents[1] / "pyproject.toml").read_text()
    assert re.search(r'^version\s*=\s*"([^"]+)"', text, re.M).group(1) == hoveraim.__version__


def test_menu_numbers_match_spec():
    keys = [(k, argv) for _, k, _, argv in menu.CHOICES]
    assert keys == [("1", ["tune"]), ("2", ["apply"]), ("3", ["report"]), ("4", ["presets"]), ("5", ["progress"]),
                    ("6", ["record"]), ("7", ["doctor"]), ("8", ["set-osu"]), ("9", ["clean"]), ("0", ["--help"])]
    assert [g for g, *_ in menu.CHOICES] == ["Tune and see"] * 5 + ["Record"] + ["Setup"] * 4


def _tune_saved(fits, when="2026-12-26T21:05:00", presets=None):
    from datetime import datetime
    from hoveraim.history import save_fit
    from test_cli import _presets
    return save_fit(fits, presets or _presets(), ["a.osr"], None, datetime.fromisoformat(when))


def test_status_without_tune(tmp_path):
    logs = tmp_path / "logs"
    logs.mkdir()
    lines = menu.status_lines(tmp_path / "fits", logs, {}, otd_running=False)
    assert lines[0].strip() == "No tune yet"
    assert "Logs: 0" in lines[1] and "waiting" not in lines[1]
    assert "OpenTabletDriver: not running" in lines[1]


def test_status_with_tune_and_apply(tmp_path):
    fits, logs = tmp_path / "fits", tmp_path / "logs"
    logs.mkdir()
    saved = _tune_saved(fits)
    (logs / "a.haim").write_bytes(b"x" * 3_000_000)
    (logs / "b.haim").write_bytes(b"x" * 2_000_000)
    (logs / "old.haim").write_bytes(b"x" * 1_000_000)
    (logs / "unused.txt").write_text("old.haim\n")
    settings = {"last_apply": {"preset": "balanced", "when": "2026-12-26T21:10:00", "fit": str(saved)}}
    lines = menu.status_lines(fits, logs, settings, otd_running=True)
    assert lines[0].strip() == "Last tune: 26 Dec 2026, 21:05 (balanced applied)"
    assert "Logs: 3 (5 MB waiting to be checked)" in lines[1]
    assert "OpenTabletDriver: running" in lines[1]
    newer = _tune_saved(fits, "2026-12-27T08:00:00")
    lines = menu.status_lines(fits, logs, settings, otd_running=True)
    assert lines[0].strip() == "Last tune: 27 Dec 2026, 08:00"  # the apply was from an older tune
    assert newer.exists()


def test_status_leaves_out_logs_a_tune_used(tmp_path):
    from datetime import datetime
    from hoveraim.history import save_fit
    from test_cli import _presets
    fits, logs = tmp_path / "fits", tmp_path / "logs"
    logs.mkdir()
    save_fit(fits, _presets(), [{"key": "a.osr", "logs": ["a.haim"]}], None, datetime(2026, 12, 26, 9))
    (logs / "a.haim").write_bytes(b"x" * 3_000_000)
    lines = menu.status_lines(fits, logs, {}, otd_running=False)
    assert "Logs: 1" in lines[1] and "waiting" not in lines[1]


def test_header_shows_the_status_block(monkeypatch, capsys):
    import hoveraim.otd_process as otd_process
    monkeypatch.setattr(otd_process, "daemon_running", lambda r=None: True)
    _run("q")
    out = capsys.readouterr().out
    assert "No tune yet" in out and "OpenTabletDriver: running" in out


def test_apply_prompt_after_tune(capsys):
    import hoveraim.history as history

    def tune(argv):
        _tune_saved(history.DEFAULT_FITS)
        return 0
    ap = Apply()
    _run("1", "b", "", "q", dispatch=tune, apply=ap)
    assert ap.calls == ["balanced"]
    assert "Apply a preset now? [b]alanced / [r]esponsive / [s]table / [n]o" in capsys.readouterr().out


def test_apply_prompt_offers_only_fitted_presets(capsys):
    import hoveraim.history as history
    from test_cli import _presets

    def tune(argv):
        _tune_saved(history.DEFAULT_FITS, presets={"stable": _presets()["stable"]})
        return 0
    ap = Apply()
    _run("1", "b", "s", "", "q", dispatch=tune, apply=ap)
    assert ap.calls == ["stable"]
    assert "Apply a preset now? [s]table / [n]o" in capsys.readouterr().out


def test_no_apply_prompt_after_a_failed_tune(capsys):
    ap = Apply()
    _run("1", "", "q", dispatch=Dispatch(1), apply=ap)
    assert ap.calls == [] and "Apply a preset now" not in capsys.readouterr().out


def test_no_to_the_apply_prompt(capsys):
    import hoveraim.history as history

    def tune(argv):
        _tune_saved(history.DEFAULT_FITS)
        return 0
    ap = Apply()
    _run("1", "n", "", "q", dispatch=tune, apply=ap)
    assert ap.calls == []


def test_choice_2_asks_which_preset(capsys):
    import hoveraim.history as history
    _tune_saved(history.DEFAULT_FITS)
    ap = Apply()
    rc, d = _run("2", "r", "", "q", apply=ap)
    assert ap.calls == ["responsive"] and d.calls == []
    assert "Which preset? [b]alanced / [r]esponsive / [s]table / [n]o" in capsys.readouterr().out


def test_choice_2_without_a_tune_says_so(capsys):
    ap = Apply()
    _run("2", "", "q", apply=ap)
    assert ap.calls == [] and "hoveraim tune" in capsys.readouterr().out


def test_apply_failing_inside_the_menu_returns_to_it(capsys):
    import hoveraim.history as history
    _tune_saved(history.DEFAULT_FITS)

    def boom(name, **kw):
        raise RuntimeError("kaput")
    rc, _ = _run("2", "b", "", "q", apply=boom)
    assert rc == 0 and "kaput" in capsys.readouterr().out
