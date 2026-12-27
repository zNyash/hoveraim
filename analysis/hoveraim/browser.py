"""Opening a written report in the default browser (the menu and tune, report and progress use it)."""
from __future__ import annotations

from pathlib import Path


def open_in_browser(path: Path) -> None:
    import webbrowser
    try:
        webbrowser.open(Path(path).resolve().as_uri())
    except Exception:  # noqa: BLE001  no browser here: the path was printed already
        pass
