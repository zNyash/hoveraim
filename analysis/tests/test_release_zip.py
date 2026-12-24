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
    ("linux", ["HoverAim.Core.dll", "HoverAim.Plugin.dll", "INSTALL.txt", "hoveraim", "install.sh", "uninstall.sh"],
     {"hoveraim", "install.sh", "uninstall.sh"}),
    ("windows", ["HoverAim.Core.dll", "HoverAim.Plugin.dll", "INSTALL.txt", "hoveraim.exe", "install.bat",
                 "uninstall.bat"], {"hoveraim.exe"}),
])
def test_zip_per_os(tmp_path, os_name, files, executable):
    m = _module()
    build = tmp_path / "bin"
    build.mkdir()
    for n in ("HoverAim.Plugin.dll", "HoverAim.Core.dll", "HoverAim.Plugin.pdb"):
        (build / n).write_bytes(b"MZ")
    exe = tmp_path / "hoveraim-build"
    exe.write_bytes(b"program")
    out = m.make_zip(os_name, "1.2.3", build, exe, tmp_path / "dist")
    assert out.name == f"HoverAim-1.2.3-{os_name}.zip"
    with zipfile.ZipFile(out) as z:
        assert sorted(z.namelist()) == sorted(files)
        assert z.read(files[3]) == b"program"
        for info in z.infolist():
            is_x = bool((info.external_attr >> 16) & stat.S_IXUSR)
            assert is_x == (info.filename in executable), info.filename


def test_missing_program_is_reported(tmp_path):
    m = _module()
    with pytest.raises(SystemExit, match="hoveraim"):
        m.make_zip("linux", "1", tmp_path, tmp_path / "nope", tmp_path / "dist")
