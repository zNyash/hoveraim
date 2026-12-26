"""packaging/bootstrap.py (the release step that renders the one-line installers) and the installers' download path.

The installer flows themselves are in test_install_sh.py. These run against a fake release on 127.0.0.1 with a temp
HOME and a fake systemctl first on PATH, so nothing here touches the real home or OpenTabletDriver.
"""
import functools
import hashlib
import http.server
import importlib.util
import os
import re
import shutil
import stat
import subprocess
import sys
import threading
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "packaging" / "scripts"
BOOT = ROOT / "packaging" / "bootstrap"

from _setup_harness import Box  # noqa: E402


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


def test_install_ps1_is_ascii_wrapped_and_never_exits():
    t = (BOOT / "install.ps1").read_bytes().decode("ascii")  # 5.1 may decode the download as Latin-1
    code = [l.split("#", 1)[0] for l in t.splitlines()]
    body = [l for l in code if l.strip()]
    assert body[0].strip() == "& {" and body[-1].strip() == "}"  # one block: a cut-off download fails to parse
    assert not any(re.search(r"(^|[;{}(]|\|)\s*exit\b", l, re.I) for l in code)  # exit under iex closes the window
    assert "Tls12" in t and "@VERSION@" in t and "-UseBasicParsing" in t


@pytest.fixture
def served(release):
    """The fake release with a Windows zip as well, served over HTTP on 127.0.0.1."""
    boot = _module()
    d = release.rel / "v0.1.5"
    with zipfile.ZipFile(d / "HoverAim-0.1.5-windows.zip", "w") as z:
        z.writestr("HoverAim.Plugin.dll", "MZ plugin")
        z.writestr("HoverAim.Core.dll", "MZ core")
        z.writestr("hoveraim.exe", "MZ exe")
        z.write(SCRIPTS / "install.bat", "install.bat")
        z.write(SCRIPTS / "uninstall.bat", "uninstall.bat")
    boot.write_sums(d)
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(release.rel))
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield release, f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()
    srv.server_close()


def _pwsh(release, url, tmp):
    env = {"HOME": str(release.home), "PATH": os.environ.get("PATH", ""), "HOVERAIM_BASE_URL": url,
           "TMPDIR": str(tmp), "LANG": "C.UTF-8"}
    script = release.rel / "v0.1.5" / "install.ps1"
    cmd = f"Get-Content -Raw -LiteralPath '{script}' | Invoke-Expression"
    return subprocess.run([shutil.which("pwsh"), "-NoProfile", "-NonInteractive", "-Command", cmd],
                          capture_output=True, env=env, timeout=120)


pwsh_only = pytest.mark.skipif(not shutil.which("pwsh") or os.name == "nt",
                               reason="needs pwsh; on Windows the CI install job runs install.ps1 for real")


@pwsh_only
def test_pwsh_downloads_checks_and_unpacks(served, tmp_path):
    release, url = served
    t = tmp_path / "pstmp"
    t.mkdir()
    r = _pwsh(release, url, t)
    assert r.returncode == 0, _out(r) + _err(r)
    assert "Would run:" in _out(r) and "install.bat" in _out(r)
    assert list(t.iterdir()) == []  # temp folder removed


@pwsh_only
def test_pwsh_checksum_mismatch_throws(served, tmp_path):
    release, url = served
    with open(release.rel / "v0.1.5" / "HoverAim-0.1.5-windows.zip", "ab") as f:
        f.write(b"tampered")
    t = tmp_path / "pstmp"
    t.mkdir()
    r = _pwsh(release, url, t)
    assert r.returncode != 0
    assert "checksum" in _out(r) + _err(r)
    assert "Would run:" not in _out(r)
