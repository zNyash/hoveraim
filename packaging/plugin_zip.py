"""Writes dist/HoverAim-OTD-plugin-<version>.zip: HoverAim.Plugin.dll, HoverAim.Core.dll and INSTALL.txt.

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
DLLS = ("HoverAim.Plugin.dll", "HoverAim.Core.dll")


def default_version() -> str:
    m = re.search(r'^version\s*=\s*"([^"]+)"', (ROOT / "analysis" / "pyproject.toml").read_text(), re.M)
    if not m:
        raise SystemExit("no version in analysis/pyproject.toml")
    return m.group(1)


def make_zip(build_dir: Path, dist: Path, version: str) -> Path:
    missing = [n for n in DLLS if not (Path(build_dir) / n).is_file()]
    if missing:
        raise SystemExit(f"missing in {build_dir}: {', '.join(missing)} (build the plugin first)")
    dist.mkdir(parents=True, exist_ok=True)
    out = dist / f"HoverAim-OTD-plugin-{version}.zip"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for n in DLLS:
            z.write(Path(build_dir) / n, n)
        z.write(ROOT / "packaging" / "INSTALL.txt", "INSTALL.txt")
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
