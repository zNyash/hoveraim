# PyInstaller spec for the one-file hoveraim. Built by packaging/build.py, which sets HOVERAIM_SIM_DIR
# (the framework-dependent `dotnet publish` output of HoverAim.Sim) and HOVERAIM_EXE_NAME.
import os
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules, copy_metadata

ROOT = Path(SPECPATH).parent
SIM_DIR = Path(os.environ["HOVERAIM_SIM_DIR"])
NAME = os.environ.get("HOVERAIM_EXE_NAME", "hoveraim")

# Everything the tool imports is still bundled; these are parts it never uses.
EXCLUDES = [
    "tkinter", "_tkinter", "PyQt5", "PyQt6", "PySide2", "PySide6", "wx", "gi", "IPython", "pytest",
    "matplotlib.backends.backend_qt", "matplotlib.backends.backend_qt5", "matplotlib.backends.backend_qtagg",
    "matplotlib.backends.backend_qt5agg", "matplotlib.backends.backend_qtcairo", "matplotlib.backends.backend_tkagg",
    "matplotlib.backends.backend_tkcairo", "matplotlib.backends._backend_tk", "matplotlib.backends.backend_gtk3",
    "matplotlib.backends.backend_gtk3agg", "matplotlib.backends.backend_gtk3cairo", "matplotlib.backends.backend_gtk4",
    "matplotlib.backends.backend_gtk4agg", "matplotlib.backends.backend_gtk4cairo", "matplotlib.backends.backend_wx",
    "matplotlib.backends.backend_wxagg", "matplotlib.backends.backend_wxcairo", "matplotlib.backends.backend_macosx",
    "matplotlib.backends.backend_webagg", "matplotlib.backends.backend_webagg_core", "matplotlib.backends.backend_nbagg",
    "matplotlib.tests", "numpy.tests", "scipy.cluster", "scipy.datasets", "scipy.io", "scipy.odr",
    "scipy.misc", "scipy.fftpack",
]
EXCLUDES += [m for m in collect_submodules("scipy", filter=lambda n: ".tests" in n)]

sim_files = [(str(p), "sim") for p in SIM_DIR.iterdir() if p.is_file() and p.suffix != ".pdb"]

a = Analysis(
    [str(ROOT / "packaging" / "entry.py")],
    pathex=[str(ROOT / "analysis")],
    binaries=sim_files,
    # the report's style, script and font, read with importlib.resources
    datas=copy_metadata("hoveraim") + [(str(ROOT / "analysis" / "hoveraim" / "report_assets"), "hoveraim/report_assets")],
    # commands and the split fit modules are imported when a command runs, so the bundler is told about all of them
    hiddenimports=collect_submodules("hoveraim"),
    excludes=EXCLUDES,
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], name=NAME, console=True, upx=False, strip=False,
          debug=False, runtime_tmpdir=None)
