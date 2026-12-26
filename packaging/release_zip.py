"""Writes dist/HoverAim-<version>-<os>.zip: the plugin (HoverAim.dll), the hoveraim program, the OS's install scripts
and INSTALL.txt, at the top of the zip.

Usage:  python packaging/release_zip.py --os linux|windows [--version X.Y.Z] [--dlls DIR] [--exe FILE] [--out DIR]
--dlls (the folder holding HoverAim.dll) defaults to the plugin's Release build, --exe to dist/hoveraim-linux-x64 or dist/hoveraim-windows-x64.exe
(packaging/build.py), --version to analysis/pyproject.toml's. Inside the zip the program is hoveraim / hoveraim.exe.
"""
from __future__ import annotations

import argparse
import re
import stat
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLUGIN_BUILD = ROOT / "src" / "HoverAim.Plugin" / "bin" / "Release" / "net8.0"
DLLS = ("HoverAim.dll",)
PLACEHOLDER = "@VERSION@"
VERSIONED = {"INSTALL.txt", "hoveraim-setup.sh", "hoveraim-setup.ps1"}  # text files that get the release version in place of @VERSION@
SETUP = ROOT / "packaging" / "setup"
OSES = {
    "linux": dict(exe="hoveraim-linux-x64", name="hoveraim",
                  scripts=(SETUP / "hoveraim-setup.sh", SETUP / "install.sh")),
    "windows": dict(exe="hoveraim-windows-x64.exe", name="hoveraim.exe",
                    scripts=(SETUP / "hoveraim-setup.ps1", SETUP / "install.bat")),
}


def default_version() -> str:
    m = re.search(r'^version\s*=\s*"([^"]+)"', (ROOT / "analysis" / "pyproject.toml").read_text(), re.M)
    if not m:
        raise SystemExit("no version in analysis/pyproject.toml")
    return m.group(1)


def _add(z: zipfile.ZipFile, src: Path, name: str, executable: bool, version: str) -> None:
    info = zipfile.ZipInfo.from_file(src, name)
    mode = 0o755 if executable else 0o644
    info.external_attr = (stat.S_IFREG | mode) << 16
    info.compress_type = zipfile.ZIP_DEFLATED
    data = Path(src).read_bytes()
    if name in VERSIONED:
        data = data.replace(PLACEHOLDER.encode(), version.encode())
    z.writestr(info, data)


def _plugin_zip():
    """packaging/plugin_zip.py, for the metadata.json it renders (one template for both zips)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("plugin_zip", Path(__file__).resolve().parent / "plugin_zip.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def make_zip(os_name: str, version: str, dlls_dir: Path, exe: Path, dist: Path) -> Path:
    spec = OSES[os_name]
    sources = [(Path(dlls_dir) / n, n, False) for n in DLLS]
    sources.append((Path(exe), spec["name"], True))
    sources += [(s, s.name, s.name.endswith(".sh")) for s in spec["scripts"]]
    sources.append((ROOT / "packaging" / "INSTALL.txt", "INSTALL.txt", False))
    missing = [str(src) for src, _, _ in sources if not src.is_file()]
    if missing:
        raise SystemExit("missing: " + ", ".join(missing) + " (build the plugin and hoveraim first)")
    dist.mkdir(parents=True, exist_ok=True)
    out = dist / f"HoverAim-{version}-{os_name}.zip"
    with zipfile.ZipFile(out, "w") as z:
        for src, name, executable in sources:
            _add(z, src, name, executable, version)
        z.writestr("metadata.json", _plugin_zip().metadata_json(version))  # next to HoverAim.dll, for OTD
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--os", required=True, choices=sorted(OSES))
    ap.add_argument("--version", default=None)
    ap.add_argument("--dlls", type=Path, default=PLUGIN_BUILD)
    ap.add_argument("--exe", type=Path, default=None)
    ap.add_argument("--out", type=Path, default=ROOT / "dist")
    args = ap.parse_args(argv)
    exe = args.exe or ROOT / "dist" / OSES[args.os]["exe"]
    out = make_zip(args.os, (args.version or default_version()).removeprefix("v"), args.dlls, exe, args.out)
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
