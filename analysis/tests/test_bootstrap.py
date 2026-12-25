"""packaging/bootstrap (the one-line installers) and packaging/bootstrap.py (the release step that builds them).

The installers run against a fake release folder reached through HOVERAIM_BASE_URL (a file:// URL), with a temp HOME
and a fake systemctl first on PATH, so nothing here touches the real home or OpenTabletDriver.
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


def _module():
    spec = importlib.util.spec_from_file_location("bootstrap", ROOT / "packaging" / "bootstrap.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _exe(p: Path, body: str) -> Path:
    p.write_text("#!/bin/sh\n" + body + "\n")
    p.chmod(p.stat().st_mode | stat.S_IEXEC)
    return p


class Release:
    def __init__(self, tmp: Path):
        self.tmp = tmp
        self.rel = tmp / "rel"
        self.home = tmp / "home dir ü"
        self.home.mkdir()
        self.fake = tmp / "fakebin"
        self.fake.mkdir()
        _exe(self.fake / "systemctl", "exit 3")  # "not active": the zip's install.sh restarts nothing
        self.plugins = self.home / ".config" / "OpenTabletDriver" / "Plugins" / "HoverAim"
        self.system_path = ["/usr/bin", "/bin"]
        boot = _module()
        for ver in ("0.1.4", "0.1.5"):
            d = self.rel / f"v{ver}"
            d.mkdir(parents=True)
            prog = tmp / f"hoveraim-{ver}"
            _exe(prog, f'[ "$1" = --version ] && echo "hoveraim {ver}"\nexit 0')
            with zipfile.ZipFile(d / f"HoverAim-{ver}-linux.zip", "w") as z:
                z.writestr("HoverAim.Plugin.dll", f"MZ plugin {ver}")
                z.writestr("HoverAim.Core.dll", f"MZ core {ver}")
                z.write(prog, "hoveraim")
                z.write(SCRIPTS / "install.sh", "install.sh")
                z.write(SCRIPTS / "uninstall.sh", "uninstall.sh")
            boot.render(ver, d)
            boot.write_sums(d)

    def env(self):
        path = [str(self.home / ".local" / "bin"), str(self.fake), *self.system_path]
        return {"HOME": str(self.home), "PATH": os.pathsep.join(path), "LANG": "C.UTF-8",
                "HOVERAIM_BASE_URL": (self.rel).as_uri()}

    def run_bootstrap(self, ver, args=(), truncate=None):
        script = (self.rel / f"v{ver}" / "install.sh").read_bytes()
        if truncate is not None:
            script = script[: int(len(script) * truncate)]
        return subprocess.run(["sh", "-s", "--", *args], input=script, capture_output=True, env=self.env(),
                              cwd=self.tmp, timeout=60)

    def zip_path(self, ver):
        return self.rel / f"v{ver}" / f"HoverAim-{ver}-linux.zip"

    def corrupt_zip(self, ver):
        with open(self.zip_path(ver), "ab") as f:
            f.write(b"tampered")

    def drop_sums_line(self, ver):
        sums = self.rel / f"v{ver}" / "SHA256SUMS.txt"
        lines = [l for l in sums.read_text().splitlines() if not l.endswith(self.zip_path(ver).name)]
        sums.write_text("".join(l + "\n" for l in lines))

    def fake_uname(self, s, m):
        _exe(self.fake / "uname", f'case "$1" in -s) echo {s};; -m) echo {m};; *) echo {s};; esac')

    def fake_old_hoveraim(self, body):
        b = self.home / ".local" / "bin"
        b.mkdir(parents=True, exist_ok=True)
        _exe(b / "hoveraim", body)

    def hide_command(self, name):
        """PATH without `name`: one folder of symlinks to everything in the system folders but it."""
        d = self.tmp / f"no-{name}"
        d.mkdir()
        for folder in self.system_path:
            for p in Path(folder).iterdir():
                if p.name != name and not (d / p.name).exists() and not (d / p.name).is_symlink():
                    (d / p.name).symlink_to(p)
        self.system_path = [str(d)]


def _out(r):
    return r.stdout.decode("utf-8", "replace")


def _err(r):
    return r.stderr.decode("utf-8", "replace")


posix_only = pytest.mark.skipif(os.name != "posix" or not shutil.which("curl"),
                                reason="the sh installer needs a POSIX shell and curl")


@pytest.fixture
def release(tmp_path):
    return Release(tmp_path)


@posix_only
def test_installs_the_built_in_version(release):
    r = release.run_bootstrap("0.1.5")
    assert r.returncode == 0, _err(r)
    assert (release.plugins / "HoverAim.Plugin.dll").read_text() == "MZ plugin 0.1.5"
    assert (release.home / ".local" / "bin" / "hoveraim").is_file()
    assert (release.home / ".local" / "share" / "hoveraim" / "uninstall.sh").is_file()
    assert "HoverAim 0.1.5 installed" in _out(r)
    assert "sh ~/.local/share/hoveraim/uninstall.sh" in _out(r)


@posix_only
def test_version_option_installs_that_version(release):
    r = release.run_bootstrap("0.1.5", args=["--version", "0.1.4"])
    assert r.returncode == 0, _err(r)
    assert "0.1.4" in _out(r)
    assert (release.plugins / "HoverAim.Plugin.dll").read_text() == "MZ plugin 0.1.4"


@posix_only
def test_upgrade_prints_old_to_new(release):
    assert release.run_bootstrap("0.1.4").returncode == 0
    r = release.run_bootstrap("0.1.5")
    assert r.returncode == 0, _err(r)
    assert "HoverAim 0.1.4 → 0.1.5" in _out(r)


@posix_only
def test_same_version_says_reinstalled(release):
    assert release.run_bootstrap("0.1.5").returncode == 0
    assert "HoverAim 0.1.5 reinstalled" in _out(release.run_bootstrap("0.1.5"))


@posix_only
def test_plugins_option_installs_there(release, tmp_path):
    r = release.run_bootstrap("0.1.5", args=["--plugins", str(tmp_path / "P")])
    assert r.returncode == 0, _err(r)
    assert (tmp_path / "P" / "HoverAim" / "HoverAim.Plugin.dll").is_file()
    assert not release.plugins.exists()


@posix_only
def test_checksum_mismatch_installs_nothing(release):
    release.corrupt_zip("0.1.5")
    r = release.run_bootstrap("0.1.5")
    assert r.returncode != 0 and not release.plugins.exists()
    assert not (release.home / ".local" / "bin" / "hoveraim").exists()


@posix_only
def test_missing_sums_line_installs_nothing(release):
    release.drop_sums_line("0.1.5")
    assert release.run_bootstrap("0.1.5").returncode != 0 and not release.plugins.exists()


@posix_only
def test_missing_release_installs_nothing(release):
    r = release.run_bootstrap("0.1.5", args=["--version", "0.0.9"])
    assert r.returncode != 0 and not release.plugins.exists()


@posix_only
@pytest.mark.parametrize("s, m", [("Darwin", "x86_64"), ("Linux", "aarch64")])
def test_unsupported_system_changes_nothing(release, s, m):
    release.fake_uname(s, m)
    r = release.run_bootstrap("0.1.5")
    assert r.returncode != 0 and not release.plugins.exists()
    assert not (release.home / ".local" / "bin" / "hoveraim").exists()
    assert not (release.home / ".local").exists()


@posix_only
def test_falls_back_to_python_without_unzip(release):
    release.hide_command("unzip")
    r = release.run_bootstrap("0.1.5")
    assert r.returncode == 0, _err(r)
    assert release.plugins.is_dir()


@posix_only
def test_broken_version_output_still_installs(release):
    release.fake_old_hoveraim("exit 1")
    r = release.run_bootstrap("0.1.5")
    assert r.returncode == 0, _err(r)
    assert "HoverAim 0.1.5 installed" in _out(r)


@posix_only
def test_old_hoveraim_does_not_eat_the_piped_script(release):
    release.fake_old_hoveraim("cat > /dev/null\necho hoveraim 0.1.3")  # an old build that reads stdin
    r = release.run_bootstrap("0.1.5")
    assert r.returncode == 0, _err(r)
    assert "HoverAim 0.1.3 → 0.1.5" in _out(r)


@posix_only
@pytest.mark.parametrize("cut", [0.3, 0.5, 0.9])
def test_truncated_download_runs_nothing(release, cut):
    release.run_bootstrap("0.1.5", truncate=cut)
    assert not release.plugins.exists() and not (release.home / ".local" / "bin" / "hoveraim").exists()


@posix_only
def test_temp_folder_is_removed(release, tmp_path):
    t = tmp_path / "tmpdir"
    t.mkdir()
    env = release.env() | {"TMPDIR": str(t)}
    script = (release.rel / "v0.1.5" / "install.sh").read_bytes()
    r = subprocess.run(["sh", "-s"], input=script, capture_output=True, env=env, cwd=tmp_path, timeout=60)
    assert r.returncode == 0, _err(r)
    assert list(t.iterdir()) == []


@pytest.mark.skipif(os.name != "posix", reason="POSIX sh check")
def test_bootstrap_sh_is_posix_sh():
    r = subprocess.run(["bash", "--posix", "-n", str(BOOT / "install.sh")], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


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
