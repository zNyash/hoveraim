"""hoveraim doctor: each check passes and fails against a fake setup; with nothing installed none raises."""
import json
import stat
import sys

import pytest

from hoveraim import doctor, paths
from hoveraim.doctor import Check, run_checks

FILTER = "HoverAim.Plugin.HoverAimFilter"
LOGGER = "HoverAim.Plugin.HoverAimLogger"
NAMES = ["OTD settings", "Plugin installed", "Logger enabled", "Filter enabled", "osu! folder", "osu! resolution",
         "Simulator runs", "Logs present", "Log disk use", "tosu found", "Updates"]


def _settings(filters):
    return {"Profiles": [{"Tablet": "Pen 1", "Filters": [{"Path": p, "Enable": e, "Settings": []} for p, e in filters]}]}


def _sim(tmp_path, body=None, name="fake-sim"):
    body = body or 'echo \'{"ShakeSmoothingHz": 6}\''
    p = tmp_path / name
    p.write_text("#!/bin/sh\n" + body + "\n")
    p.chmod(p.stat().st_mode | stat.S_IEXEC)
    return p


def _setup(tmp_path, *, settings=None, dlls=True, osu=True, logs=True, tosu=True, sim_body=None, cfg=True,
           tosu_running=False):
    home = tmp_path / "home"
    env = {"HOME": str(home), "XDG_DATA_HOME": str(home / "data"), "XDG_CONFIG_HOME": str(home / "cfg"),
           "USERPROFILE": str(home), "LOCALAPPDATA": str(home / "local")}  # works on the OS running the tests
    otd = paths.otd_config_dir(env)
    data = paths.data_dir(env)
    otd.mkdir(parents=True)
    if settings is not None:
        (otd / "settings.json").write_text(settings if isinstance(settings, str) else json.dumps(settings))
    if dlls:
        plug = otd / "Plugins" / "HoverAim"
        plug.mkdir(parents=True)
        (plug / "HoverAim.dll").write_bytes(b"MZ")
    osu_dir = tmp_path / "osu!"
    osu_dir.mkdir()
    if osu:
        (osu_dir / "osu!.db").write_bytes(b"x")
        if cfg:
            (osu_dir / "osu!.ann.cfg").write_text("Fullscreen = 1\nWidth = 1280\nHeight = 720\n"
                                                  "WidthFullscreen = 1366\nHeightFullscreen = 768\n")
    if logs:
        (data / "logs").mkdir(parents=True)
        (data / "logs" / "2026-12-24_120000.haim").write_bytes(b"x")
    tosu_exe = _sim(tmp_path, "true", name="fake-tosu") if tosu else tmp_path / "no-tosu"
    kw = dict(env=env, sim=_sim(tmp_path, sim_body) if sim_body is not False else tmp_path / "nosim",
              osu_candidates=[osu_dir], tosu_candidates=[tosu_exe], tosu_running=lambda: tosu_running)
    return kw


ALL_ON = _settings([(LOGGER, True), (FILTER, True)])


def _by_name(checks):
    return {c.name: c for c in checks}


@pytest.mark.skipif(sys.platform.startswith("win"), reason="fake simulator is a shell script")
def test_everything_in_place_passes(tmp_path):
    checks = run_checks(**_setup(tmp_path, settings=ALL_ON))
    assert [c.name for c in checks] == NAMES
    assert all(c.ok is True for c in checks), [c for c in checks if c.ok is not True]


@pytest.mark.skipif(sys.platform.startswith("win"), reason="fake simulator is a shell script")
def test_each_check_fails_on_its_own(tmp_path):
    c = _by_name(run_checks(**_setup(tmp_path / "a", settings=None)))
    assert c["OTD settings"].ok is False and "settings.json" in c["OTD settings"].detail
    assert c["Logger enabled"].ok is False and c["Filter enabled"].ok is None

    c = _by_name(run_checks(**_setup(tmp_path / "b", settings=ALL_ON, dlls=False)))
    assert c["Plugin installed"].ok is False and "HoverAim.dll" in c["Plugin installed"].detail

    c = _by_name(run_checks(**_setup(tmp_path / "c", settings=_settings([(LOGGER, False), (FILTER, True)]))))
    assert c["Logger enabled"].ok is False and c["Filter enabled"].ok is True

    c = _by_name(run_checks(**_setup(tmp_path / "d", settings=_settings([(LOGGER, True)]))))
    # the Filter is optional until the first fit: a warning, not a failure
    assert c["Logger enabled"].ok is True and c["Filter enabled"].ok is None
    assert "first hoveraim tune" in c["Filter enabled"].detail

    c = _by_name(run_checks(**_setup(tmp_path / "e", settings=ALL_ON, osu=False)))
    assert c["osu! folder"].ok is False and "--osu" in c["osu! folder"].detail

    c = _by_name(run_checks(**_setup(tmp_path / "f", settings=ALL_ON, sim_body="exit 3")))
    assert c["Simulator runs"].ok is False

    c = _by_name(run_checks(**_setup(tmp_path / "g", settings=ALL_ON, sim_body=False)))
    assert c["Simulator runs"].ok is False

    c = _by_name(run_checks(**_setup(tmp_path / "h", settings=ALL_ON, logs=False)))
    assert c["Logs present"].ok is False

    c = _by_name(run_checks(**_setup(tmp_path / "i", settings=ALL_ON, tosu=False)))
    assert c["tosu found"].ok is None  # a warning, not a failure


def test_broken_settings_json_fails_without_raising(tmp_path):
    c = _by_name(run_checks(**_setup(tmp_path, settings="{not json", sim_body=False)))
    assert c["OTD settings"].ok is False and c["Logger enabled"].ok is False


def test_enabled_in_any_profile_counts(tmp_path):
    s = {"Profiles": [{"Tablet": "A", "Filters": []},
                      {"Tablet": "B", "Filters": [{"Path": LOGGER, "Enable": True}, {"Path": FILTER, "Enable": True}]}]}
    c = _by_name(run_checks(**_setup(tmp_path, settings=s, sim_body=False)))
    assert c["Logger enabled"].ok is True and "B" in c["Logger enabled"].detail


def test_nothing_installed_at_all_every_check_runs(tmp_path):
    env = {"HOME": str(tmp_path / "empty"), "LOCALAPPDATA": str(tmp_path / "empty")}
    for plat in ("linux", "win32"):
        checks = run_checks(env=env, platform=plat, sim=tmp_path / "missing-sim", osu_candidates=[],
                            tosu_candidates=[], tosu_running=lambda: False)
        assert [c.name for c in checks] == NAMES
        assert all(isinstance(c, Check) for c in checks)
        assert [c.ok for c in checks] == [False] * 3 + [None, False, None] + [False] * 2 + [True] + [None] + [True]
        assert all(c.detail for c in checks)


def test_a_check_that_raises_is_reported_not_thrown(tmp_path, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("kaput")
    monkeypatch.setattr(doctor, "_check_logs", boom)
    checks = run_checks(env={"HOME": str(tmp_path)}, platform="linux", sim=tmp_path / "x", osu_candidates=[],
                        tosu_candidates=[], tosu_running=lambda: False)
    c = _by_name(checks)["Logs present"]
    assert c.ok is False and "kaput" in c.detail


def test_cli_prints_one_line_per_check_and_exit_code(capsys, monkeypatch):
    monkeypatch.setattr(doctor, "run_checks", lambda **kw: [Check("A", True, "fine"), Check("B", None, "meh")])
    from hoveraim.cli import main
    assert main(["doctor"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "✓ A — fine" and out[1] == "! B — meh"
    monkeypatch.setattr(doctor, "run_checks", lambda **kw: [Check("A", False, "fix it")])
    assert main(["doctor"]) == 1
    assert capsys.readouterr().out.splitlines()[0] == "✗ A — fix it"


def test_cli_output_survives_a_console_that_cannot_print_ticks(monkeypatch):
    import io
    raw = io.BytesIO()
    stream = io.TextIOWrapper(raw, encoding="cp1252", errors="strict")
    monkeypatch.setattr(sys, "stdout", stream)
    monkeypatch.setattr(doctor, "run_checks", lambda **kw: [Check("A", True, "ok")])
    from hoveraim.cli import main
    assert main(["doctor"]) == 0
    stream.flush()
    assert raw.getvalue()  # printed something, no UnicodeEncodeError



def test_osu_check_says_where_it_was_found(tmp_path):
    kw = _setup(tmp_path, settings=ALL_ON, sim_body=False)
    c = _by_name(run_checks(**kw))["osu! folder"]
    assert c.ok is True and "found on its own" in c.detail
    remembered = tmp_path / "elsewhere" / "osu!"
    remembered.mkdir(parents=True)
    (remembered / "osu!.db").write_bytes(b"x")
    paths.save_osu_dir(remembered, env=kw["env"])
    c = _by_name(run_checks(**kw))["osu! folder"]
    assert c.ok is True and str(remembered) in c.detail and "remembered" in c.detail


def test_osu_check_missing_points_to_set_osu(tmp_path):
    kw = _setup(tmp_path, settings=ALL_ON, osu=False, sim_body=False)
    c = _by_name(run_checks(**kw))["osu! folder"]
    assert c.ok is False and "hoveraim set-osu" in c.detail
    gone = tmp_path / "gone"
    gone.mkdir()
    paths.save_osu_dir(gone, env=kw["env"])
    c = _by_name(run_checks(**kw))["osu! folder"]
    assert c.ok is False and f"remembered folder {gone} has no osu!.db" in c.detail


def test_resolution_line_names_the_cfg_and_the_mode(tmp_path):
    c = _by_name(run_checks(**_setup(tmp_path / "a", settings=ALL_ON, sim_body=False)))["osu! resolution"]
    assert c.ok is True and c.detail == "1366x768 fullscreen (from osu!.ann.cfg)"
    c = _by_name(run_checks(**_setup(tmp_path / "b", settings=ALL_ON, sim_body=False, cfg=False)))["osu! resolution"]
    assert c.ok is None and "1920x1080" in c.detail


def test_a_running_tosu_counts_even_without_a_binary(tmp_path):
    c = _by_name(run_checks(**_setup(tmp_path, settings=ALL_ON, sim_body=False, tosu=False, tosu_running=True)))
    assert c["tosu found"].ok is True
    assert "tosu running on 127.0.0.1:24050" in c["tosu found"].detail and "osu-winello" in c["tosu found"].detail


def test_tosu_warning_only_when_neither_running_nor_installed(tmp_path):
    c = _by_name(run_checks(**_setup(tmp_path, settings=ALL_ON, sim_body=False, tosu=False)))["tosu found"]
    assert c.ok is None and "not running" in c.detail


def test_a_running_tosu_that_is_also_installed_says_where(tmp_path):
    c = _by_name(run_checks(**_setup(tmp_path, settings=ALL_ON, sim_body=False, tosu_running=True)))["tosu found"]
    assert c.ok is True and "running on 127.0.0.1:24050 (installed at " in c.detail and "osu-winello" not in c.detail


def _plugin_dir(tmp_path, *names):
    d = tmp_path / "Plugins" / "HoverAim"
    d.mkdir(parents=True)
    for n in names:
        (d / n).write_bytes(b"MZ")
    return d


def test_doctor_finds_single_dll(tmp_path):
    c = doctor._check_plugin(_plugin_dir(tmp_path, "HoverAim.dll"))
    assert c.ok is True


def test_doctor_flags_old_two_dll_install(tmp_path):
    c = doctor._check_plugin(_plugin_dir(tmp_path, "HoverAim.Plugin.dll", "HoverAim.Core.dll"))
    assert c.ok is False
    assert "old install" in c.detail and "installer" in c.detail


def test_doctor_flags_both_layouts_at_once(tmp_path):
    # OTD would load the filter twice
    c = doctor._check_plugin(_plugin_dir(tmp_path, "HoverAim.dll", "HoverAim.Plugin.dll", "HoverAim.Core.dll"))
    assert c.ok is False and "HoverAim.Plugin.dll" in c.detail


def test_doctor_missing_plugin_names_the_dll(tmp_path):
    c = doctor._check_plugin(tmp_path / "nowhere")
    assert c.ok is False and "HoverAim.dll" in c.detail


def test_doctor_update_line(tmp_path):
    kw = _setup(tmp_path, settings=ALL_ON)
    c = _by_name(run_checks(**kw, update_fetch=lambda: "0.9.0"))["Updates"]
    assert c.ok is None and "0.9.0 is out" in c.detail
