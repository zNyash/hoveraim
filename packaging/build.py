"""Builds the ready-to-run hoveraim file for this OS: dist/hoveraim-linux-x64 or dist/hoveraim-windows-x64.exe.

Run from analysis/:  uv run python ../packaging/build.py
1. dotnet publish HoverAim.Sim, framework-dependent (OpenTabletDriver already needs the .NET 8 runtime);
2. PyInstaller one-file with the simulator inside (packaging/hoveraim.spec).
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
BUILD = ROOT / "build" / "pyinstaller"


def os_tag() -> tuple[str, str, str]:
    """(file name, dotnet runtime id, executable suffix) for this OS."""
    if sys.platform.startswith("win"):
        return "hoveraim-windows-x64.exe", "win-x64", ".exe"
    if sys.platform.startswith("linux"):
        return "hoveraim-linux-x64", "linux-x64", ""
    raise SystemExit(f"unsupported OS for the release build: {sys.platform}")


def publish_sim(rid: str) -> Path:
    out = ROOT / "build" / "sim" / rid
    shutil.rmtree(out, ignore_errors=True)
    subprocess.run(["dotnet", "publish", str(ROOT / "src" / "HoverAim.Sim"), "-c", "Release", "-r", rid,
                    "--self-contained", "false", "-p:DebugType=none", "-o", str(out), "--nologo"], check=True)
    return out


def main() -> int:
    name, rid, _ = os_tag()
    sim_dir = publish_sim(rid)
    env = dict(os.environ, HOVERAIM_SIM_DIR=str(sim_dir), HOVERAIM_EXE_NAME=Path(name).stem if name.endswith(".exe") else name)
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--distpath", str(DIST),
                    "--workpath", str(BUILD), str(ROOT / "packaging" / "hoveraim.spec")], check=True, env=env)
    exe = DIST / name
    if not exe.is_file():
        raise SystemExit(f"build finished but {exe} is missing")
    print(f"{exe}  {exe.stat().st_size / 1e6:.1f} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
