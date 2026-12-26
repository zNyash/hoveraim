"""Writes dist/HoverAim.zip: HoverAim.dll (the filter and the Logger) and INSTALL.txt with the version filled in.

The zip's name has no version, so OTD's Plugin Manager reuses the same plugin folder on every update.

Usage:  python packaging/plugin_zip.py [--version X.Y.Z] [--no-build]
Builds the plugin (dotnet build -c Release) unless --no-build. The version defaults to analysis/pyproject.toml's.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLUGIN_BUILD = ROOT / "src" / "HoverAim.Plugin" / "bin" / "Release" / "net8.0"
DLL = "HoverAim.dll"
PLACEHOLDER = "@VERSION@"


def default_version() -> str:
    m = re.search(r'^version\s*=\s*"([^"]+)"', (ROOT / "analysis" / "pyproject.toml").read_text(), re.M)
    if not m:
        raise SystemExit("no version in analysis/pyproject.toml")
    return m.group(1)


def install_txt(version: str) -> bytes:
    """packaging/INSTALL.txt with the release version in place of @VERSION@."""
    return (ROOT / "packaging" / "INSTALL.txt").read_text(encoding="utf-8").replace(PLACEHOLDER, version).encode()


def plugin_version(version: str) -> str:
    """OTD wants four numbers: 0.2.0 -> 0.2.0.0 (anything after a dash, like -rc1, is dropped)."""
    parts = (version.split("-")[0].split(".") + ["0"] * 4)[:4]
    return ".".join(p if p.isdigit() else "0" for p in parts)


def metadata_json(version: str) -> bytes:
    """packaging/metadata.json (what OTD's Plugin Manager shows) with the release version filled in. SHA256 stays
    null: the file sits inside the zip it would describe."""
    t = (ROOT / "packaging" / "metadata.json").read_text(encoding="utf-8")
    return t.replace("@PLUGIN_VERSION@", plugin_version(version)).replace(PLACEHOLDER, version).encode()


def make_zip(build_dir: Path, dist: Path, version: str) -> Path:
    dll = Path(build_dir) / DLL
    if not dll.is_file():
        raise SystemExit(f"missing in {build_dir}: {DLL} (build the plugin first)")
    dist.mkdir(parents=True, exist_ok=True)
    out = dist / "HoverAim.zip"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(dll, DLL)
        z.writestr("INSTALL.txt", install_txt(version))
        # OTD's Plugin Manager empties the folder when it installs a zip: the version file has to come with it.
        z.writestr("hoveraim-version.txt", version + "\n")
        z.writestr("metadata.json", metadata_json(version))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--version", default=None)
    ap.add_argument("--no-build", action="store_true")
    args = ap.parse_args()
    if not args.no_build:
        subprocess.run(["dotnet", "build", str(ROOT / "src" / "HoverAim.Plugin"), "-c", "Release", "--nologo"],
                       check=True)
    out = make_zip(PLUGIN_BUILD, ROOT / "dist", (args.version or default_version()).removeprefix("v"))
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
