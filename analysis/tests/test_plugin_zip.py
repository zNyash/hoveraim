"""packaging/plugin_zip.py: the plugin zip holds exactly the two DLLs and INSTALL.txt."""
import importlib.util
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _module():
    spec = importlib.util.spec_from_file_location("plugin_zip", ROOT / "packaging" / "plugin_zip.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_zip_holds_exactly_the_three_files(tmp_path):
    m = _module()
    build = tmp_path / "bin"
    build.mkdir()
    for n in ("HoverAim.Plugin.dll", "HoverAim.Core.dll", "HoverAim.Plugin.pdb", "OpenTabletDriver.Plugin.dll"):
        (build / n).write_bytes(b"MZ")
    out = m.make_zip(build, tmp_path / "dist", "1.2.3")
    assert out.name == "HoverAim-OTD-plugin-1.2.3.zip"
    with zipfile.ZipFile(out) as z:
        assert sorted(z.namelist()) == ["HoverAim.Core.dll", "HoverAim.Plugin.dll", "INSTALL.txt"]
        assert b"HoverAim Logger" in z.read("INSTALL.txt")


def test_version_defaults_to_the_tool_version():
    m = _module()
    from hoveraim import __version__
    assert m.default_version() == __version__
