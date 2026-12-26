"""packaging/scripts/install.sh and uninstall.sh against a temp HOME, with a fake systemctl on PATH."""
import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "packaging" / "scripts"
pytestmark = pytest.mark.skipif(os.name != "posix", reason="the .sh scripts are for Linux")


def _exe(p: Path, body: str) -> Path:
    p.write_text("#!/bin/sh\n" + body + "\n")
    p.chmod(p.stat().st_mode | stat.S_IEXEC)
    return p


@pytest.fixture
def box(tmp_path):
    """An unzipped release folder (with a space and non-ASCII in its path), a temp HOME and a fake systemctl."""
    unz = tmp_path / "Downloads" / "HoverAim 0.1.4 ç"
    unz.mkdir(parents=True)
    for n in ("install.sh", "uninstall.sh"):
        shutil.copy(SCRIPTS / n, unz / n)
    (unz / "HoverAim.Plugin.dll").write_bytes(b"MZ plugin")
    (unz / "HoverAim.Core.dll").write_bytes(b"MZ core")
    (unz / "hoveraim").write_bytes(b"\x7fELF fake")  # not executable in the zip: install must chmod it
    home = tmp_path / "home dir ü"
    home.mkdir()
    fake = tmp_path / "fakebin"
    fake.mkdir()
    calls = tmp_path / "systemctl.calls"
    _exe(fake / "systemctl", f'echo "$*" >> "{calls}"\n'
                             'case "$*" in *is-active*) [ -n "$OTD_ACTIVE" ] && exit 0 || exit 3;; esac\nexit 0')
    return dict(unz=unz, home=home, fake=fake, calls=calls, tmp=tmp_path)


def _run(box, script, *args, stdin="", path_has_bin=True, active=True, env_extra=None):
    home = box["home"]
    path = [str(box["fake"]), "/usr/bin", "/bin"]
    if path_has_bin:
        path.insert(0, str(home / ".local" / "bin"))
    env = {"HOME": str(home), "PATH": os.pathsep.join(path), "LANG": "C.UTF-8"}
    if active:
        env["OTD_ACTIVE"] = "1"
    env.update(env_extra or {})
    return subprocess.run(["sh", str(box["unz"] / script), *args], input=stdin, capture_output=True, text=True,
                          env=env, cwd=box["tmp"], timeout=30)


def _plugin_dir(box):
    return box["home"] / ".config" / "OpenTabletDriver" / "Plugins" / "HoverAim"


def test_install_puts_files_in_place(box):
    r = _run(box, "install.sh")
    assert r.returncode == 0, r.stderr
    plug = _plugin_dir(box)
    assert (plug / "HoverAim.Plugin.dll").read_bytes() == b"MZ plugin"
    assert (plug / "HoverAim.Core.dll").read_bytes() == b"MZ core"
    exe = box["home"] / ".local" / "bin" / "hoveraim"
    assert exe.read_bytes() == b"\x7fELF fake" and os.access(exe, os.X_OK)
    assert "restart opentabletdriver" in box["calls"].read_text()
    assert "HoverAim Logger" in r.stdout and "hoveraim doctor" in r.stdout
    assert "not on your PATH" not in r.stdout


def test_install_honours_xdg_config_home(box):
    cfg = box["tmp"] / "cfg"
    r = _run(box, "install.sh", env_extra={"XDG_CONFIG_HOME": str(cfg)})
    assert r.returncode == 0, r.stderr
    assert (cfg / "OpenTabletDriver" / "Plugins" / "HoverAim" / "HoverAim.Core.dll").is_file()


def test_install_again_is_idempotent(box):
    assert _run(box, "install.sh").returncode == 0
    (box["unz"] / "HoverAim.Core.dll").write_bytes(b"MZ core v2")
    r = _run(box, "install.sh")
    assert r.returncode == 0, r.stderr
    plug = _plugin_dir(box)
    assert sorted(p.name for p in plug.iterdir()) == ["HoverAim.Core.dll", "HoverAim.Plugin.dll"]
    assert (plug / "HoverAim.Core.dll").read_bytes() == b"MZ core v2"
    assert sorted(p.name for p in (box["home"] / ".local" / "bin").iterdir()) == ["hoveraim"]


def test_install_path_argument_for_portable_otd(box):
    portable = box["tmp"] / "OTD portable" / "userdata" / "Plugins"
    r = _run(box, "install.sh", str(portable))
    assert r.returncode == 0, r.stderr
    assert (portable / "HoverAim" / "HoverAim.Plugin.dll").is_file()
    assert not _plugin_dir(box).exists()


def test_install_warns_when_local_bin_is_not_on_path(box):
    r = _run(box, "install.sh", path_has_bin=False)
    assert r.returncode == 0, r.stderr
    assert "not on your PATH" in r.stdout


def test_install_without_systemd_service_says_restart(box):
    r = _run(box, "install.sh", active=False)
    assert r.returncode == 0
    assert "restart opentabletdriver" not in box["calls"].read_text()
    assert "Restart OpenTabletDriver" in r.stdout


def test_install_with_files_missing_fails_clearly(box):
    (box["unz"] / "HoverAim.Core.dll").unlink()
    r = _run(box, "install.sh")
    assert r.returncode != 0
    assert "HoverAim.Core.dll" in r.stdout + r.stderr
    assert not (box["home"] / ".local" / "bin" / "hoveraim").exists()


def _data(box):
    d = box["home"] / ".local" / "share" / "hoveraim"
    (d / "logs").mkdir(parents=True)
    (d / "logs" / "2026-12-24_120000.haim").write_bytes(b"x")
    return d


def test_uninstall_removes_files_and_n_keeps_data(box):
    assert _run(box, "install.sh").returncode == 0
    data = _data(box)
    r = _run(box, "uninstall.sh", stdin="n\n")
    assert r.returncode == 0, r.stderr
    assert not _plugin_dir(box).exists()
    assert not (box["home"] / ".local" / "bin" / "hoveraim").exists()
    assert (data / "logs" / "2026-12-24_120000.haim").is_file()
    assert "Delete your HoverAim logs and data too? [y/N]" in r.stdout


def test_uninstall_no_answer_keeps_data(box):
    assert _run(box, "install.sh").returncode == 0
    data = _data(box)
    assert _run(box, "uninstall.sh", stdin="").returncode == 0
    assert data.is_dir()


def test_uninstall_y_deletes_data(box):
    assert _run(box, "install.sh").returncode == 0
    data = _data(box)
    r = _run(box, "uninstall.sh", stdin="y\n")
    assert r.returncode == 0, r.stderr
    assert not data.exists()
    assert (box["home"] / ".local" / "share").is_dir()  # only HoverAim's folder goes


def test_uninstall_path_argument_and_nothing_installed(box):
    portable = box["tmp"] / "OTD portable" / "Plugins"
    assert _run(box, "install.sh", str(portable)).returncode == 0
    (portable / "Other").mkdir()
    r = _run(box, "uninstall.sh", str(portable), stdin="n\n")
    assert r.returncode == 0, r.stderr
    assert not (portable / "HoverAim").exists() and (portable / "Other").is_dir()
    assert _run(box, "uninstall.sh", stdin="n\n").returncode == 0  # again, with nothing left: still fine


def test_scripts_are_posix_sh():
    for n in ("install.sh", "uninstall.sh"):
        r = subprocess.run(["bash", "--posix", "-n", str(SCRIPTS / n)], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr


def test_bat_files_exist_and_use_powershell_without_profile():
    for n in ("install.bat", "uninstall.bat"):
        t = (SCRIPTS / n).read_text(encoding="ascii")  # ASCII only: cmd reads .bat files in the OEM code page
        assert "powershell -NoProfile -ExecutionPolicy Bypass" in t
        assert "\r\n" in (SCRIPTS / n).read_bytes().decode("ascii")  # CRLF, or cmd mis-parses labels


def test_install_leaves_the_uninstall_script_in_the_data_folder(box):
    assert _run(box, "install.sh").returncode == 0
    u = box["home"] / ".local" / "share" / "hoveraim" / "uninstall.sh"
    assert u.is_file()
    assert u.read_bytes() == (SCRIPTS / "uninstall.sh").read_bytes()


def test_install_puts_the_uninstall_script_under_xdg_data_home(box):
    data = box["tmp"] / "xdg data"
    assert _run(box, "install.sh", env_extra={"XDG_DATA_HOME": str(data)}).returncode == 0
    assert (data / "hoveraim" / "uninstall.sh").is_file()


def test_uninstall_from_the_data_folder_removes_everything_on_yes(box):
    assert _run(box, "install.sh").returncode == 0
    data = box["home"] / ".local" / "share" / "hoveraim"
    (data / "logs").mkdir(parents=True, exist_ok=True)
    (data / "logs" / "a.haim").write_text("x")
    r = _run(box, str(data / "uninstall.sh"), stdin="y\n")
    assert r.returncode == 0, r.stderr
    assert not data.exists() and not (box["home"] / ".local" / "bin" / "hoveraim").exists()
    assert not _plugin_dir(box).exists()


def _fake_hoveraim(box):
    """A hoveraim that answers `completion SHELL` the way the real one does."""
    _exe(box["unz"] / "hoveraim", 'if [ "$1" = completion ]; then echo "# completion for $2"; exit 0; fi\nexit 1')


def test_install_writes_completions(box):
    _fake_hoveraim(box)
    r = _run(box, "install.sh")
    assert r.returncode == 0, r.stderr
    fish = box["home"] / ".config" / "fish" / "completions" / "hoveraim.fish"
    bash = box["home"] / ".local" / "share" / "bash-completion" / "completions" / "hoveraim"
    assert fish.read_text() == "# completion for fish\n"
    assert bash.read_text() == "# completion for bash\n"
    assert 'eval "$(hoveraim completion zsh)"' in r.stdout
    assert "hoveraim tune" in r.stdout


def test_install_completion_honours_xdg_folders(box):
    _fake_hoveraim(box)
    cfg, data = box["tmp"] / "xdg cfg", box["tmp"] / "xdg data"
    assert _run(box, "install.sh", env_extra={"XDG_CONFIG_HOME": str(cfg), "XDG_DATA_HOME": str(data)}).returncode == 0
    assert (cfg / "fish" / "completions" / "hoveraim.fish").is_file()
    assert (data / "bash-completion" / "completions" / "hoveraim").is_file()


def test_install_survives_a_completion_that_fails(box):
    r = _run(box, "install.sh")  # the fake program in the box can't run: completion only warns
    assert r.returncode == 0, r.stderr
    assert not (box["home"] / ".config" / "fish" / "completions" / "hoveraim.fish").exists()
    assert not list((box["home"] / ".local" / "share").rglob("bash-completion/completions/hoveraim*"))


def test_uninstall_removes_completions(box):
    _fake_hoveraim(box)
    assert _run(box, "install.sh").returncode == 0
    r = _run(box, "uninstall.sh", stdin="n\n")
    assert r.returncode == 0, r.stderr
    assert not (box["home"] / ".config" / "fish" / "completions" / "hoveraim.fish").exists()
    assert not (box["home"] / ".local" / "share" / "bash-completion" / "completions" / "hoveraim").exists()
