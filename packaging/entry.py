"""Entry point of the ready-to-run hoveraim file (PyInstaller)."""
import multiprocessing
import sys

from hoveraim.cli import main

if __name__ == "__main__":
    multiprocessing.freeze_support()  # Windows starts fit workers by re-running this file
    sys.exit(main())
