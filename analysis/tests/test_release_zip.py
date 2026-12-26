"""packaging/release_zip.py: one zip per OS with exactly the DLLs, the program, the OS's scripts and INSTALL.txt."""
import importlib.util
import stat
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _module():
    spec = importlib.util.spec_from_file_location("release_zip", ROOT / "packaging" / "release_zip.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.mark.parametrize("os_name,files,executable", [
    ("linux", ["HoverAim.dll", "INSTALL.txt", "hoveraim", "hoveraim-setup.sh", "install.sh", "metadata.json"],
     {"hoveraim", "hoveraim-setup.sh", "install.sh"}),
    ("windows", ["HoverAim.dll", "INSTALL.txt", "hoveraim.exe", "hoveraim-setup.ps1", "install.bat", "metadata.json"],
     {"hoveraim.exe"}),
])
def test_release_zip_has_one_plugin_dll(tmp_path, os_name, files, executable):
    m = _module()
    build = tmp_path / "bin"
    build.mkdir()
    for n in ("HoverAim.dll", "HoverAim.pdb", "HoverAim.Plugin.dll", "HoverAim.Core.dll"):
        (build / n).write_bytes(b"MZ")
    exe = tmp_path / "hoveraim-build"
    exe.write_bytes(b"program")
    out = m.make_zip(os_name, "1.2.3", build, exe, tmp_path / "dist")
    assert out.name == f"HoverAim-1.2.3-{os_name}.zip"
    with zipfile.ZipFile(out) as z:
        assert sorted(z.namelist()) == sorted(files)
        assert z.read(files[2]) == b"program"
        for info in z.infolist():
            is_x = bool((info.external_attr >> 16) & stat.S_IXUSR)
            assert is_x == (info.filename in executable), info.filename


def test_missing_program_is_reported(tmp_path):
    m = _module()
    with pytest.raises(SystemExit, match="hoveraim"):
        m.make_zip("linux", "1", tmp_path, tmp_path / "nope", tmp_path / "dist")


def test_linux_zip_carries_the_setup_script_with_its_version(tmp_path):
    m = _module()
    build = tmp_path / "bin"
    build.mkdir()
    (build / "HoverAim.dll").write_bytes(b"MZ")
    exe = tmp_path / "prog"
    exe.write_bytes(b"program")
    with zipfile.ZipFile(m.make_zip("linux", "1.2.3", build, exe, tmp_path / "dist")) as z:
        setup = z.read("hoveraim-setup.sh").decode()
        assert "version='1.2.3'" in setup and "@VERSION@" not in setup
        assert b"hoveraim-setup.sh" in z.read("install.sh")
        assert b"1.2.3" in z.read("INSTALL.txt")


def test_windows_zip_carries_the_setup_script_with_its_version(tmp_path):
    m = _module()
    build = tmp_path / "bin"
    build.mkdir()
    (build / "HoverAim.dll").write_bytes(b"MZ")
    exe = tmp_path / "prog.exe"
    exe.write_bytes(b"program")
    with zipfile.ZipFile(m.make_zip("windows", "1.2.3", build, exe, tmp_path / "dist")) as z:
        setup = z.read("hoveraim-setup.ps1").decode("ascii")
        assert "'1.2.3'" in setup and "@VERSION@" not in setup
        assert b"\r\n" in z.read("install.bat") and b"hoveraim-setup.ps1" in z.read("install.bat")
