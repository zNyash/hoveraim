"""Per-OS paths: Linux defaults stay exactly what they were, XDG is honoured, Windows uses %LOCALAPPDATA%."""
from pathlib import Path

import os

import pytest

from hoveraim import paths
from hoveraim.cli import main

posix_only = pytest.mark.skipif(os.name != "posix", reason="looks at real Linux folders")
LINUX = {"HOME": "/home/ann"}
WIN_LOCAL = r"C:\Users\Jöhn Doe\AppData\Local"
WIN = {"LOCALAPPDATA": WIN_LOCAL, "USERPROFILE": r"C:\Users\Jöhn Doe"}


def test_linux_without_xdg_gives_todays_paths():
    assert str(paths.data_dir(env=LINUX, platform="linux")) == "/home/ann/.local/share/hoveraim"
    assert str(paths.otd_config_dir(env=LINUX, platform="linux")) == "/home/ann/.config/OpenTabletDriver"
    assert str(paths.otd_settings(env=LINUX, platform="linux")) == "/home/ann/.config/OpenTabletDriver/settings.json"


@posix_only
def test_linux_real_home_matches_the_old_hard_coded_folder(monkeypatch):
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    assert paths.data_dir(platform="linux") == Path.home() / ".local" / "share" / "hoveraim"


def test_linux_xdg_is_honoured():
    env = dict(LINUX, XDG_DATA_HOME="/data/ann", XDG_CONFIG_HOME="/cfg/ann")
    assert str(paths.data_dir(env=env, platform="linux")) == "/data/ann/hoveraim"
    assert str(paths.otd_settings(env=env, platform="linux")) == "/cfg/ann/OpenTabletDriver/settings.json"


def test_linux_relative_or_empty_xdg_is_ignored():
    # the XDG spec says relative values are invalid and must be ignored
    env = dict(LINUX, XDG_DATA_HOME="rel/dir", XDG_CONFIG_HOME="")
    assert str(paths.data_dir(env=env, platform="linux")) == "/home/ann/.local/share/hoveraim"
    assert str(paths.otd_config_dir(env=env, platform="linux")) == "/home/ann/.config/OpenTabletDriver"


def test_windows_uses_localappdata_with_spaces_and_non_ascii():
    assert str(paths.data_dir(env=WIN, platform="win32")) == WIN_LOCAL + r"\HoverAim"
    assert str(paths.otd_config_dir(env=WIN, platform="win32")) == WIN_LOCAL + r"\OpenTabletDriver"
    assert str(paths.otd_settings(env=WIN, platform="win32")) == WIN_LOCAL + r"\OpenTabletDriver\settings.json"


def test_windows_without_localappdata_falls_back_to_the_profile():
    env = {"USERPROFILE": r"C:\Users\Jöhn Doe"}
    assert str(paths.data_dir(env=env, platform="win32")) == r"C:\Users\Jöhn Doe\AppData\Local\HoverAim"


def test_osu_candidates_windows_localappdata_then_registry():
    cands = paths.osu_candidates(env=WIN, platform="win32", registry=lambda: r"D:\Games\osu!")
    assert [str(c) for c in cands] == [WIN_LOCAL + r"\osu!", r"D:\Games\osu!"]
    assert [str(c) for c in paths.osu_candidates(env=WIN, platform="win32", registry=lambda: None)] == [
        WIN_LOCAL + r"\osu!"]


def test_registry_command_is_parsed_to_the_folder():
    assert str(paths.osu_dir_from_command(r'"D:\My Games\osu!\osu!.exe" "%1"')) == r"D:\My Games\osu!"
    assert str(paths.osu_dir_from_command(r"C:\osu!\osu!.exe %1")) == r"C:\osu!"
    assert paths.osu_dir_from_command("") is None


def test_osu_candidates_linux_order_starts_with_the_known_places():
    cands = [str(c) for c in paths.osu_candidates(env=LINUX, platform="linux")]
    assert cands[:3] == ["/home/ann/.local/share/osu-wine/osu!", "/home/ann/Games/osu!", "/home/ann/.wine/drive_c/osu!"]
    assert len(cands) == len(set(cands))


@posix_only
def test_osu_candidates_linux_finds_bottles_and_lutris_prefixes(tmp_path):
    home = tmp_path / "home"
    bottle = home / ".local/share/bottles/bottles/osu stable/drive_c/osu!"
    lutris = home / "Games/osu-lutris/drive_c/osu!"
    for d in (bottle, lutris):
        d.mkdir(parents=True)
    cands = paths.osu_candidates(env={"HOME": str(home)}, platform="linux")
    assert bottle in cands and lutris in cands


def test_find_osu_dir_picks_the_first_folder_with_osu_db(tmp_path):
    a, b, c = tmp_path / "a", tmp_path / "b", tmp_path / "c"
    for d in (a, b, c):
        d.mkdir()
    (b / "osu!.db").write_bytes(b"x")
    (c / "osu!.db").write_bytes(b"x")
    assert paths.find_osu_dir(candidates=[a, b, c]) == b
    assert paths.find_osu_dir(candidates=[a, tmp_path / "missing"]) is None


def test_tosu_candidates_order():
    which = {"tosu": "/usr/bin/tosu"}.get
    cands = paths.tosu_candidates(env={"HOVERAIM_TOSU": "/x/tosu"}, platform="linux", which=which)
    assert [str(c) for c in cands] == ["/x/tosu", "/usr/bin/tosu", "/opt/tosu/tosu"]
    wcands = paths.tosu_candidates(env=WIN, platform="win32", which=lambda n: None)
    assert [str(c) for c in wcands] == [WIN_LOCAL + r"\tosu\tosu.exe"]


@pytest.mark.parametrize("cmd", [["analyze"], ["fit"], ["progress"]])
def test_command_needing_osu_with_none_found_says_where_it_looked(cmd, monkeypatch, tmp_path, capsys):
    looked = [tmp_path / "nowhere" / "osu!", tmp_path / "elsewhere" / "osu!"]
    monkeypatch.setattr(paths, "osu_candidates", lambda **kw: looked)
    out_args = ["--out", str(tmp_path / "r.html"), "--logs", str(tmp_path / "logs")]
    if cmd == ["progress"]:
        out_args += ["--cache", str(tmp_path / "cache")]
    if cmd == ["fit"]:
        out_args += ["--params-out", str(tmp_path / "p.json"), "--fits-dir", str(tmp_path / "fits")]
    assert main(cmd + out_args) == 1
    out = capsys.readouterr().out
    for d in looked:
        assert str(d) in out
    assert "--osu" in out
    assert not (tmp_path / "r.html").exists()


def test_lower_priority_windows_without_the_windows_api_does_nothing():
    paths.lower_priority(platform="win32")  # no Windows API on this machine: must quietly do nothing


def test_subprocess_priority_kwargs():
    assert paths.below_normal_kwargs(platform="win32") == {"creationflags": 0x00004000}
    assert paths.below_normal_kwargs(platform="linux") == {}
