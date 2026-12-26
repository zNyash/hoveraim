"""packaging/plugin_zip.py: the plugin zip, HoverAim.zip, holds exactly HoverAim.dll, INSTALL.txt and hoveraim-version.txt
(OTD's Plugin Manager empties the folder when it installs a zip, so the version file must come inside it)."""
import importlib.util
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _module():
    spec = importlib.util.spec_from_file_location("plugin_zip", ROOT / "packaging" / "plugin_zip.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_plugin_zip_is_one_dll(tmp_path):
    m = _module()
    build = tmp_path / "bin"
    build.mkdir()
    for n in ("HoverAim.dll", "HoverAim.pdb", "OpenTabletDriver.Plugin.dll"):
        (build / n).write_bytes(b"MZ")
    out = m.make_zip(build, tmp_path / "dist", "1.2.3")
    assert out.name == "HoverAim.zip"  # no version: OTD's Plugin Manager reuses the same folder on every update
    with zipfile.ZipFile(out) as z:
        assert sorted(z.namelist()) == ["HoverAim.dll", "INSTALL.txt", "hoveraim-version.txt"]
        assert b"HoverAim Logger" in z.read("INSTALL.txt")


def test_plugin_zip_names_its_version_in_install_txt(tmp_path):
    m = _module()
    build = tmp_path / "bin"
    build.mkdir()
    (build / "HoverAim.dll").write_bytes(b"MZ")
    with zipfile.ZipFile(m.make_zip(build, tmp_path / "dist", "1.2.3")) as z:
        assert b"1.2.3" in z.read("INSTALL.txt")
        assert z.read("hoveraim-version.txt").decode().strip() == "1.2.3"


def test_plugin_zip_without_the_dll_is_reported(tmp_path):
    m = _module()
    with pytest.raises(SystemExit, match="HoverAim.dll"):
        m.make_zip(tmp_path, tmp_path / "dist", "1.2.3")


def test_version_defaults_to_the_tool_version():
    m = _module()
    from hoveraim import __version__
    assert m.default_version() == __version__
