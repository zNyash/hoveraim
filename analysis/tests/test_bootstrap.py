"""packaging/bootstrap.py (the release step that renders the one-line installers) and the installers' download path.

The installer flows themselves are in test_install_sh.py. These run against a fake release on 127.0.0.1 with a temp
HOME and a fake systemctl first on PATH, so nothing here touches the real home or OpenTabletDriver.
"""
import hashlib
import importlib.util
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from _setup_harness import Box

ROOT = Path(__file__).resolve().parents[2]


def _module():
    spec = importlib.util.spec_from_file_location("bootstrap", ROOT / "packaging" / "bootstrap.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _exe(p: Path, body: str) -> Path:
    p.write_text("#!/bin/sh\n" + body + "\n")
    p.chmod(p.stat().st_mode | stat.S_IEXEC)
    return p


posix_only = pytest.mark.skipif(os.name != "posix" or not shutil.which("curl"),
                                reason="the sh installer needs a POSIX shell and curl")


@pytest.fixture
def box(tmp_path):
    b = Box(tmp_path)
    yield b
    b.close()


def _fake_uname(box, s, m):
    _exe(box.fake / "uname", f'case "$1" in -s) echo {s};; -m) echo {m};; *) echo {s};; esac')


def _hide_command(box, name):
    """PATH without `name`: one folder of symlinks to everything in the system folders but it."""
    d = box.tmp / f"no-{name}"
    d.mkdir()
    for folder in box.system_path:
        for p in Path(folder).iterdir():
            if p.name != name and not (d / p.name).exists() and not (d / p.name).is_symlink():
                (d / p.name).symlink_to(p)
    box.system_path = [str(d)]


@posix_only
@pytest.mark.parametrize("s, m", [("Darwin", "x86_64"), ("Linux", "aarch64")])
def test_unsupported_system_changes_nothing(box, s, m):
    _fake_uname(box, s, m)
    r = box.run("0.2.0", "--tool")
    assert r.returncode != 0 and not box.plugins.exists()
    assert not (box.home / ".local").exists()


@posix_only
def test_falls_back_to_python_without_unzip(box):
    _hide_command(box, "unzip")
    r = box.run("0.2.0")
    assert r.returncode == 0, r.err
    assert (box.plugin_dir / "HoverAim.dll").is_file()


@posix_only
def test_missing_sums_line_installs_nothing(box):
    sums = box.rel / "v0.2.0" / "SHA256SUMS.txt"
    sums.write_text("".join(l + "\n" for l in sums.read_text().splitlines() if not l.endswith("HoverAim.zip")))
    r = box.run("0.2.0")
    assert r.returncode != 0 and not box.plugins.exists()


@posix_only
@pytest.mark.parametrize("cut", [0.3, 0.5, 0.9, 0.99])
def test_truncated_download_runs_nothing(box, cut):
    script = (box.rel / "v0.2.0" / "install.sh").read_bytes()
    box.run(script=script[: int(len(script) * cut)])
    assert not box.plugins.exists() and not box.tool.exists() and not box.data.exists()


@pytest.mark.skipif(os.name != "posix", reason="POSIX sh check")
def test_rendered_install_sh_is_posix_sh(tmp_path):
    _module().render("1.2.3", tmp_path)
    r = subprocess.run(["bash", "--posix", "-n", str(tmp_path / "install.sh")], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_release_assets_named(tmp_path):
    """install.sh is packaging/setup/hoveraim-setup.sh with the version filled in."""
    files = _module().render("1.2.3", tmp_path)
    assert sorted(f.name for f in files) == ["install.ps1", "install.sh"]
    src = (ROOT / "packaging" / "setup" / "hoveraim-setup.sh").read_text()
    assert (tmp_path / "install.sh").read_text() == src.replace("@VERSION@", "1.2.3")


def test_render_leaves_no_placeholder_and_sums_list_every_file(tmp_path):
    boot = _module()
    files = boot.render("9.9.9", tmp_path)
    (tmp_path / "HoverAim-9.9.9-linux.zip").write_bytes(b"z")
    sums = boot.write_sums(tmp_path).read_text().splitlines()
    assert sorted(f.name for f in files) == ["install.ps1", "install.sh"]
    assert all("@VERSION@" not in f.read_text() and "9.9.9" in f.read_text() for f in files)
    assert sorted(l.split("  ", 1)[1] for l in sums) == ["HoverAim-9.9.9-linux.zip", "install.ps1", "install.sh"]
    for l in sums:
        h, name = l.split("  ", 1)
        assert h == hashlib.sha256((tmp_path / name).read_bytes()).hexdigest()


def test_render_rejects_a_bad_version(tmp_path):
    boot = _module()
    with pytest.raises((ValueError, SystemExit)):
        boot.render("1.2; rm -rf /", tmp_path)


def test_cli_writes_scripts_and_sums(tmp_path):
    r = subprocess.run([sys.executable, str(ROOT / "packaging" / "bootstrap.py"), "--version", "v1.2.3", "--out",
                        str(tmp_path)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert sorted(p.name for p in tmp_path.iterdir()) == ["SHA256SUMS.txt", "install.ps1", "install.sh"]
    assert "'1.2.3'" in (tmp_path / "install.sh").read_text()


WORKFLOWS = ROOT / ".github" / "workflows"


def test_release_workflow_publishes_the_split_assets():
    t = (WORKFLOWS / "release.yml").read_text()
    for s in ("HoverAim.zip", "hoveraim-linux-x64", "hoveraim-windows-x64.exe", "release_zip.py --os linux",
              "release_zip.py --os windows", "bootstrap.py", "HoverAim.dll"):
        assert s in t, s
    for s in ("HoverAim-OTD-plugin", "HoverAim.Plugin.dll", "HoverAim.Core.dll", "uninstall.sh", "uninstall.bat"):
        assert s not in t, s
    assert "hoveraim tool" in t  # the notes say the installer asks about the tool


def test_ci_drives_the_new_installers():
    t = (WORKFLOWS / "ci.yml").read_text()
    for s in ("hoveraim-setup.sh", "install.bat", "hoveraim-setup.bat", "HOVERAIM_TTY", "--uninstall",
              "HOVERAIM_UNINSTALL", "shell: powershell", "HoverAim.dll"):
        assert s in t, s
    for s in ("uninstall.sh", "uninstall.bat", "HoverAim.Plugin.dll", "HoverAim.Core.dll"):
        assert s not in t, s
    assert "name: Install" in t or "  install:" in t  # the job keeps its name


def test_install_txt_describes_the_installer():
    t = (ROOT / "packaging" / "INSTALL.txt").read_text()
    for s in ("@VERSION@", "HoverAim.dll", "install.bat", "sh install.sh", "hoveraim-setup", "Uninstall"):
        assert s in t, s
    for s in ("uninstall.bat", "uninstall.sh"):
        assert s not in t, s
    # the old DLLs are named only to say they must go
    assert "HoverAim.Core.dll" not in t.replace("HoverAim.Plugin.dll or HoverAim.Core.dll from an older version", "")
