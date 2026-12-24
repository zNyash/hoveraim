"""The numbered menu you get when hoveraim starts with no arguments (double-click on Windows)."""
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


def _run(*answers, dispatch=None, opened=None):
    d = dispatch or Dispatch()
    rc = menu.run_menu(dispatch=d, input_fn=_inputs(*answers),
                       open_report=(opened.append if opened is not None else lambda p: None))
    return rc, d


@pytest.mark.parametrize("choice,argv", [("1", ["doctor"]), ("2", ["set-osu"]), ("3", ["record"]), ("4", ["fit"]),
                                         ("5", ["presets"]), ("6", ["progress"]), ("7", ["clean"]),
                                         ("8", ["clean", "--all"]), ("9", ["--help"])])
def test_each_choice_runs_its_command(choice, argv, capsys):
    rc, d = _run(choice, "", "q")
    assert rc == 0
    assert d.calls == [argv]
    assert "Press Enter to return to the menu" in capsys.readouterr().out


def test_header_shows_version_and_all_choices(capsys):
    _run("q")
    out = capsys.readouterr().out
    assert f"HoverAim {hoveraim.__version__}" in out
    for label in ("Check setup (doctor)", "Set osu! folder (set-osu)", "Record while playing (record)", "Fit presets (fit)",
                  "Show saved presets (presets)", "Progress report (progress)", "Delete unused logs (clean)", "Delete every log (clean --all)",
                  "Help (all commands)", "Quit"):
        assert label in out


@pytest.mark.parametrize("word", ["q", "Q", "quit", "exit", " EXIT "])
def test_quit_words(word):
    rc, d = _run(word)
    assert rc == 0 and d.calls == []


def test_invalid_input_reprompts(capsys):
    rc, d = _run("10", "", "banana", "5", "", "q")
    assert d.calls == [["presets"]]
    out = capsys.readouterr().out
    assert out.count("Choose") >= 5
    assert "Type a number from 1 to 9, or q to quit." in out


def test_exception_inside_a_command_returns_to_the_menu(capsys):
    rc, d = _run("1", "", "4", "", "q", dispatch=Dispatch(RuntimeError("boom")))
    assert rc == 0 and len(d.calls) == 2
    cap = capsys.readouterr()
    out = cap.out + cap.err
    assert "boom" in out and "Press Enter to return to the menu" in out


def test_system_exit_inside_a_command_returns_to_the_menu(capsys):
    rc, d = _run("7", "", "1", "", "q", dispatch=Dispatch(SystemExit(2)))
    assert rc == 0 and len(d.calls) == 2


def test_ctrl_c_inside_a_command_returns_to_the_menu(capsys):
    rc, d = _run("3", "", "q", dispatch=Dispatch(KeyboardInterrupt()))
    assert rc == 0 and d.calls == [["record"]]
    assert "Stopped" in capsys.readouterr().out


def test_nonzero_exit_code_is_shown(capsys):
    _run("4", "", "q", dispatch=Dispatch(1))
    assert "exit code 1" in capsys.readouterr().out


@pytest.mark.parametrize("stop", [EOFError(), KeyboardInterrupt()])
def test_eof_or_ctrl_c_at_the_prompt_quits(stop):
    rc, d = _run(stop)
    assert rc == 0 and d.calls == []


def test_eof_at_press_enter_quits():
    rc, d = _run("1")  # input runs out at "Press Enter"
    assert rc == 0 and d.calls == [["doctor"]]


def test_fit_and_progress_open_the_new_report(tmp_path, monkeypatch, capsys):
    report, progress = tmp_path / "report.html", tmp_path / "progress.html"
    monkeypatch.setattr(cli, "DEFAULT_REPORT", report)
    monkeypatch.setattr(cli, "DEFAULT_PROGRESS", progress)

    def writes(argv):
        {"fit": report, "progress": progress}[argv[0]].write_text("<html>")
        return 0
    opened = []
    _run("4", "", "6", "", "q", dispatch=writes, opened=opened)
    assert opened == [report, progress]
    assert str(report) in capsys.readouterr().out


def test_report_not_opened_when_the_command_did_not_write_it(tmp_path, monkeypatch):
    report = tmp_path / "report.html"
    report.write_text("old")
    monkeypatch.setattr(cli, "DEFAULT_REPORT", report)
    opened = []
    _run("4", "", "q", dispatch=Dispatch(1), opened=opened)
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
    assert re.search(r'^version\s*=\s*"([^"]+)"', text, re.M).group(1) == hoveraim.__version__ == "0.1.3"
