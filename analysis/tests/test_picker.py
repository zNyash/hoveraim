"""Asking for the osu! folder: remembered folder, native folder picker commands, typed fallback, set-osu."""
import base64
import json
import sys
from pathlib import Path

import pytest

from hoveraim import cli, paths, picker
from hoveraim.cli import main


def _osu(base: Path) -> Path:
    base.mkdir(parents=True, exist_ok=True)
    (base / "osu!.db").write_bytes(b"x")
    return base


def _settings_file() -> Path:
    return paths.settings_path()


# ---------- remembered folder and lookup order ----------

def test_lookup_order_flag_then_remembered_then_auto(tmp_path):
    flag, remembered, auto = _osu(tmp_path / "flag"), _osu(tmp_path / "rem"), _osu(tmp_path / "auto")
    paths.save_osu_dir(remembered)
    assert paths.locate_osu(flag, candidates=[auto]) == (flag, "--osu")
    assert paths.locate_osu(None, candidates=[auto]) == (remembered, "remembered")
    _settings_file().unlink()
    assert paths.locate_osu(None, candidates=[auto]) == (auto, "auto")
    assert paths.locate_osu(None, candidates=[tmp_path / "none"]) == (None, "")


def test_stale_remembered_folder_is_ignored(tmp_path):
    auto = _osu(tmp_path / "auto")
    gone = _osu(tmp_path / "gone")
    paths.save_osu_dir(gone)
    (gone / "osu!.db").unlink()
    assert paths.locate_osu(None, candidates=[auto]) == (auto, "auto")
    assert paths.locate_osu(None, candidates=[]) == (None, "")


def test_broken_settings_file_is_treated_as_empty(tmp_path):
    f = _settings_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("{nope")
    assert paths.remembered_osu_dir() is None
    paths.save_osu_dir(_osu(tmp_path / "o"))
    assert json.loads(f.read_text())["osu_dir"] == str(tmp_path / "o")


def test_save_keeps_other_settings(tmp_path):
    f = _settings_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"other": 1}))
    paths.save_osu_dir(_osu(tmp_path / "o"))
    assert json.loads(f.read_text()) == {"other": 1, "osu_dir": str(tmp_path / "o")}


def test_settings_live_in_the_data_folder():
    assert str(paths.settings_path(env={"HOME": "/home/ann"}, platform="linux")) == \
        "/home/ann/.local/share/hoveraim/settings.json"
    assert str(paths.settings_path(env={"LOCALAPPDATA": r"C:\L"}, platform="win32")) == r"C:\L\HoverAim\settings.json"


def test_chosen_folder_accepts_the_folder_its_parent_subfolder_or_exe(tmp_path):
    osu = _osu(tmp_path / "Games" / "osu!")
    (osu / "Songs").mkdir()
    (osu / "osu!.exe").write_bytes(b"MZ")
    assert paths.osu_dir_from_choice(osu) == osu
    assert paths.osu_dir_from_choice(osu / "Songs") == osu        # picked a subfolder: its parent
    assert paths.osu_dir_from_choice(osu / "osu!.exe") == osu     # picked the exe
    assert paths.osu_dir_from_choice(tmp_path / "Games") == osu   # picked the folder above it
    assert paths.osu_dir_from_choice(tmp_path) is None
    assert paths.osu_dir_from_choice(tmp_path / "missing") is None


# ---------- picker commands per OS ----------

def _which(*present):
    return lambda name: f"/usr/bin/{name}" if name in present else None


def test_windows_command_is_powershell_folder_browser():
    cmd = picker.picker_command(platform="win32", env={"LOCALAPPDATA": r"C:\Users\Ann\AppData\Local"},
                                which=lambda n: r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe")
    assert cmd[0].lower().endswith("powershell.exe")
    assert cmd[1:7] == ["-NoProfile", "-NonInteractive", "-STA", "-ExecutionPolicy", "Bypass", "-EncodedCommand"]
    script = base64.b64decode(cmd[7]).decode("utf-16-le")
    assert "System.Windows.Forms.FolderBrowserDialog" in script
    assert "TopMost" in script
    assert r"'C:\Users\Ann\AppData\Local'" in script
    assert "Description" in script and "osu!" in script
    assert "ToBase64String" in script  # the answer comes back as ASCII, whatever the console code page


def test_windows_command_quotes_odd_folder_names():
    cmd = picker.picker_command(platform="win32", env={"LOCALAPPDATA": r"C:\Users\O'Brien Jöhn\AppData\Local"},
                                which=lambda n: None)
    assert cmd[0].lower().endswith("powershell.exe")
    script = base64.b64decode(cmd[-1]).decode("utf-16-le")
    assert r"'C:\Users\O''Brien Jöhn\AppData\Local'" in script


def test_windows_output_is_decoded():
    out = base64.b64encode("D:\\Spiele\\osu!ü".encode()).decode() + "\r\n"
    assert picker.decode_output(out, platform="win32") == "D:\\Spiele\\osu!ü"
    assert picker.decode_output("/home/ann/osu!\n", platform="linux") == "/home/ann/osu!"


@pytest.mark.parametrize("present,tool", [(("zenity", "kdialog", "yad"), "zenity"), (("kdialog", "yad"), "kdialog"),
                                          (("yad",), "yad")])
def test_linux_uses_the_first_picker_on_path(present, tool):
    cmd = picker.picker_command(platform="linux", env={"HOME": "/home/ann", "DISPLAY": ":0"}, which=_which(*present))
    assert cmd[0] == f"/usr/bin/{tool}"
    if tool == "zenity":
        assert "--file-selection" in cmd and "--directory" in cmd
    elif tool == "kdialog":
        assert cmd[1] == "--getexistingdirectory" and cmd[2] == "/home/ann"
    else:
        assert "--file" in cmd and "--directory" in cmd


def test_linux_without_a_picker_or_a_display_has_no_command():
    assert picker.picker_command(platform="linux", env={"HOME": "/h", "DISPLAY": ":0"}, which=_which()) is None
    assert picker.picker_command(platform="linux", env={"HOME": "/h"}, which=_which("zenity")) is None
    assert picker.picker_command(platform="linux", env={"HOME": "/h", "WAYLAND_DISPLAY": "wayland-0"},
                                 which=_which("zenity")) is not None


class FakeRun:
    def __init__(self, *results):
        self.results = list(results)
        self.calls = []

    def __call__(self, cmd, **kw):
        self.calls.append((cmd, kw))
        r = self.results.pop(0)
        if isinstance(r, BaseException):
            raise r
        rc, out = r

        class P:
            returncode, stdout, stderr = rc, out, ""
        return P()


def test_run_picker_results():
    assert picker.run_picker(["z"], platform="linux", run=FakeRun((0, "/a/b\n"))) == ("picked", "/a/b")
    assert picker.run_picker(["z"], platform="linux", run=FakeRun((1, ""))) == ("cancelled", None)
    assert picker.run_picker(["z"], platform="linux", run=FakeRun((0, "\n"))) == ("cancelled", None)
    assert picker.run_picker(["z"], platform="linux", run=FakeRun((5, ""))) == ("failed", None)
    assert picker.run_picker(["z"], platform="linux", run=FakeRun(OSError("nope"))) == ("failed", None)


def test_run_picker_on_windows_hides_powershell_window():
    run = FakeRun((0, base64.b64encode(b"C:\\osu!").decode()))
    assert picker.run_picker(["powershell.exe"], platform="win32", run=run) == ("picked", "C:\\osu!")
    assert run.calls[0][1]["creationflags"] == picker.CREATE_NO_WINDOW


# ---------- the asking flow ----------

def _inputs(*answers):
    it = iter(answers)

    def fake(prompt=""):
        print(prompt, end="")
        try:
            return next(it)
        except StopIteration:
            raise EOFError from None
    return fake


def _picks(*results):
    seen = []

    def run(cmd):
        seen.append(cmd)
        return results[len(seen) - 1]
    run.seen = seen
    return run


def test_picked_folder_is_saved(tmp_path, capsys):
    osu = _osu(tmp_path / "osu!")
    got = picker.ask_osu_dir(command=["zenity"], run_picker=_picks(("picked", str(osu))), input_fn=_inputs())
    assert got == osu
    assert paths.remembered_osu_dir() == osu
    out = capsys.readouterr().out
    assert "pick it in the window that opens" in out
    assert f"Saved: {osu}" in out and "hoveraim set-osu" in out


def test_picked_subfolder_saves_its_parent(tmp_path):
    osu = _osu(tmp_path / "osu!")
    (osu / "Replays").mkdir()
    assert picker.ask_osu_dir(command=["zenity"], run_picker=_picks(("picked", str(osu / "Replays"))),
                              input_fn=_inputs()) == osu
    assert paths.remembered_osu_dir() == osu


def test_wrong_folder_then_right_one(tmp_path, capsys):
    osu = _osu(tmp_path / "osu!")
    wrong = tmp_path / "Documents"
    wrong.mkdir()
    run = _picks(("picked", str(wrong)), ("picked", str(osu)))
    assert picker.ask_osu_dir(command=["zenity"], run_picker=run, input_fn=_inputs("")) == osu
    out = capsys.readouterr().out
    assert f"No osu!.db in {wrong}" in out and "Pick again" in out
    assert len(run.seen) == 2


def test_wrong_folder_and_no_to_pick_again_cancels(tmp_path):
    wrong = tmp_path / "Documents"
    wrong.mkdir()
    assert picker.ask_osu_dir(command=["zenity"], run_picker=_picks(("picked", str(wrong))),
                              input_fn=_inputs("n")) is None
    assert not _settings_file().exists()


def test_gives_up_after_a_few_wrong_picks(tmp_path, capsys):
    wrong = tmp_path / "Documents"
    wrong.mkdir()
    run = _picks(*[("picked", str(wrong))] * 3)
    assert picker.ask_osu_dir(command=["zenity"], run_picker=run, input_fn=_inputs("", "", "")) is None
    assert len(run.seen) == 3


def test_cancel_saves_nothing(tmp_path):
    assert picker.ask_osu_dir(command=["zenity"], run_picker=_picks(("cancelled", None)), input_fn=_inputs()) is None
    assert not _settings_file().exists()


def test_no_picker_asks_for_a_typed_path(tmp_path, capsys):
    osu = _osu(tmp_path / "my osu!")
    got = picker.ask_osu_dir(command=None, run_picker=_picks(), input_fn=_inputs(f'"{osu}"'))
    assert got == osu and paths.remembered_osu_dir() == osu
    out = capsys.readouterr().out
    assert "Paste the path to your osu! folder" in out and "window" not in out


def test_typed_path_wrong_then_right_then_enter_cancels(tmp_path, capsys):
    osu = _osu(tmp_path / "osu!")
    assert picker.ask_osu_dir(command=None, input_fn=_inputs(str(tmp_path / "x"), str(osu))) == osu
    assert "No osu!.db in" in capsys.readouterr().out
    assert picker.ask_osu_dir(command=None, input_fn=_inputs("")) is None
    assert picker.ask_osu_dir(command=None, input_fn=_inputs()) is None  # end of input


def test_picker_that_fails_to_start_falls_back_to_typing(tmp_path):
    osu = _osu(tmp_path / "osu!")
    assert picker.ask_osu_dir(command=["zenity"], run_picker=_picks(("failed", None)),
                              input_fn=_inputs(str(osu))) == osu


# ---------- the commands ----------

ARGS = {"analyze": [], "fit": [], "progress": []}


def _cmd_args(cmd, tmp_path):
    a = [cmd, "--out", str(tmp_path / "r.html"), "--logs", str(tmp_path / "logs")]
    if cmd == "progress":
        a += ["--cache", str(tmp_path / "cache")]
    if cmd == "fit":
        a += ["--params-out", str(tmp_path / "p.json"), "--fits-dir", str(tmp_path / "fits")]
    return a


@pytest.mark.parametrize("cmd", ["analyze", "fit", "progress"])
def test_non_tty_never_opens_a_picker(cmd, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(paths, "osu_candidates", lambda **kw: [tmp_path / "nowhere"])
    monkeypatch.setattr(picker, "ask_osu_dir", lambda **kw: pytest.fail("asked without a terminal"))
    assert main(_cmd_args(cmd, tmp_path)) == 1
    assert "--osu" in capsys.readouterr().out
    assert not _settings_file().exists()


def test_tty_asks_and_cancel_prints_the_old_message(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True, raising=False)
    monkeypatch.setattr(paths, "osu_candidates", lambda **kw: [tmp_path / "nowhere"])
    asked = []
    monkeypatch.setattr(picker, "ask_osu_dir", lambda **kw: asked.append(kw) or None)
    assert main(_cmd_args("analyze", tmp_path)) == 1
    assert len(asked) == 1
    out = capsys.readouterr().out
    assert "osu! not found" in out and str(tmp_path / "nowhere") in out and "--osu" in out


def test_tty_pick_continues_the_command(tmp_path, monkeypatch):
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True, raising=False)
    monkeypatch.setattr(paths, "osu_candidates", lambda **kw: [])
    osu = _osu(tmp_path / "osu!")
    monkeypatch.setattr(picker, "ask_osu_dir", lambda **kw: osu)
    seen = []
    monkeypatch.setattr(cli, "analyze", lambda o, *a, **k: seen.append(o) or (_ for _ in ()).throw(SystemExit(0)))
    with pytest.raises(SystemExit):
        main(_cmd_args("analyze", tmp_path))
    assert seen == [osu]


def test_menu_counts_as_interactive(tmp_path, monkeypatch):
    from hoveraim import menu
    monkeypatch.setattr(paths, "osu_candidates", lambda **kw: [])
    asked = []
    monkeypatch.setattr(picker, "ask_osu_dir", lambda **kw: asked.append(1) or None)
    menu.run_menu(input_fn=_inputs("4", "", "q"), open_report=lambda p: None,
                  dispatch=lambda argv: main(argv + _cmd_args("fit", tmp_path)[1:]))
    assert asked == [1]


def test_found_or_flag_never_writes_settings(tmp_path, monkeypatch):
    osu = _osu(tmp_path / "osu!")
    monkeypatch.setattr(paths, "osu_candidates", lambda **kw: [osu])
    monkeypatch.setattr(cli, "analyze", lambda *a, **k: (_ for _ in ()).throw(SystemExit(0)))
    for extra in ([], ["--osu", str(osu)]):
        with pytest.raises(SystemExit):
            main(_cmd_args("analyze", tmp_path) + extra)
    assert not _settings_file().exists()


def test_set_osu_with_a_path(tmp_path, capsys):
    osu = _osu(tmp_path / "osu!")
    (osu / "Songs").mkdir()
    assert main(["set-osu", str(osu / "Songs")]) == 0
    assert paths.remembered_osu_dir() == osu
    assert f"Saved: {osu}" in capsys.readouterr().out


def test_set_osu_with_a_wrong_path(tmp_path, capsys):
    assert main(["set-osu", str(tmp_path)]) == 1
    assert "No osu!.db in" in capsys.readouterr().out
    assert not _settings_file().exists()


def test_set_osu_without_a_path_opens_the_picker(tmp_path, monkeypatch):
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True, raising=False)
    osu = _osu(tmp_path / "osu!")
    asked = []
    monkeypatch.setattr(picker, "ask_osu_dir", lambda **kw: asked.append(kw) or osu)
    assert main(["set-osu"]) == 0
    assert len(asked) == 1
    monkeypatch.setattr(picker, "ask_osu_dir", lambda **kw: None)
    assert main(["set-osu"]) == 1


def test_set_osu_without_a_path_and_no_terminal(monkeypatch, capsys):
    monkeypatch.setattr(picker, "ask_osu_dir", lambda **kw: pytest.fail("asked without a terminal"))
    assert main(["set-osu"]) == 1
    assert "hoveraim set-osu" in capsys.readouterr().out


def test_powershell_error_on_windows_is_a_failure_not_a_cancel():
    # PowerShell exits 1 when the script throws; cancelling the dialog exits 0 with no output
    assert picker.run_picker(["powershell.exe"], platform="win32", run=FakeRun((1, ""))) == ("failed", None)
    assert picker.run_picker(["powershell.exe"], platform="win32", run=FakeRun((0, ""))) == ("cancelled", None)


@pytest.mark.skipif(sys.platform != "win32", reason="needs Windows PowerShell")
def test_windows_script_parses_in_powershell():
    import subprocess
    script = picker.windows_script("Choose your osu! folder (it's the one with osu!.exe)", r"C:\Users\Jöhn O'Doe\AppData\Local")
    check = ("$e = $null; [System.Management.Automation.Language.Parser]::ParseInput("
             "[Console]::In.ReadToEnd(), [ref]$null, [ref]$e) | Out-Null; if ($e) { $e | Out-String; exit 3 }")
    p = subprocess.run(["powershell", "-NoProfile", "-Command", check], input=script, capture_output=True,
                       text=True, encoding="utf-8")
    assert p.returncode == 0, p.stdout + p.stderr


# ---------- a --osu folder without osu!.db ----------

def test_bad_osu_flag_shows_the_path_as_received_and_fails_without_a_terminal(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(picker, "ask_osu_dir", lambda **kw: pytest.fail("asked without a terminal"))
    monkeypatch.setattr(cli, "analyze", lambda *a, **k: pytest.fail("ran with a folder that has no osu!.db"))
    bad = str(tmp_path / "osu\\!")  # the shell kept the backslash of ~/osu\!
    assert main(_cmd_args("fit", tmp_path) + ["--osu", bad]) == 1
    out = capsys.readouterr().out
    assert repr(bad) in out and "\\\\!" in out
    assert "No osu!.db" in out and "--osu" in out


def test_bad_osu_flag_opens_the_picker_on_a_terminal(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True, raising=False)
    osu = _osu(tmp_path / "osu!")
    monkeypatch.setattr(picker, "ask_osu_dir", lambda **kw: osu)
    seen = []
    monkeypatch.setattr(cli, "analyze", lambda o, *a, **k: seen.append(o) or (_ for _ in ()).throw(SystemExit(0)))
    with pytest.raises(SystemExit):
        main(_cmd_args("analyze", tmp_path) + ["--osu", str(tmp_path / "wrong")])
    assert seen == [osu]
    assert repr(str(tmp_path / "wrong")) in capsys.readouterr().out


def test_osu_flag_pointing_at_songs_uses_the_osu_folder(tmp_path, monkeypatch):
    osu = _osu(tmp_path / "osu!")
    (osu / "Songs").mkdir(exist_ok=True)
    seen = []
    monkeypatch.setattr(cli, "analyze", lambda o, *a, **k: seen.append(o) or (_ for _ in ()).throw(SystemExit(0)))
    with pytest.raises(SystemExit):
        main(_cmd_args("analyze", tmp_path) + ["--osu", str(osu / "Songs")])
    assert seen == [osu]
