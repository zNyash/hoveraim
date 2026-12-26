"""Putting a tuned preset into OpenTabletDriver's settings file (`hoveraim apply`).

Only the four HoverAim Filter sliders change, in every profile that has the filter; prediction, Enable and every
other setting stay as they are. Each write is preceded by a backup next to settings.json
(settings.hoveraim-backup-YYYY-MM-DD_HHMMSS.json) and goes through a temporary file moved into place, so a failed
write leaves the old file intact. `undo` steps back one apply at a time: it restores the newest backup not yet
undone and renames it settings.hoveraim-undone-….json. At most 10 HoverAim backups of both kinds are kept: undone
copies are deleted first, and the oldest restorable backup (from before the first apply) last.
Pure file work: applying the file live is otd_process's job.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
from datetime import datetime
from pathlib import Path

SLIDERS = ("ShakeSmoothingHz", "SpeedRelease", "BrakingWeight", "StreamSteadiness")
FILTER_PATH = "HoverAim.Plugin.HoverAimFilter"
KEEP = 10
_NAME = re.compile(r"^settings\.hoveraim-(backup|undone)-(\d{4}-\d\d-\d\d_\d{6})(?:-(\d+))?\.json$")
ADD_FILTER = ("No tablet profile in OpenTabletDriver has the HoverAim Filter. Add it first: open OpenTabletDriver, "
              "go to the Filters tab, tick HoverAim Filter to enable it, press Save, then run this again.")


class ApplyError(Exception):
    """Something stopped the apply; the message is meant for the player."""


def _load(settings: Path) -> dict:
    try:
        text = Path(settings).read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        raise ApplyError(f"OpenTabletDriver's settings file isn't there ({settings}). Start OpenTabletDriver, "
                         "press Save once, then run this again.") from None
    except OSError as e:
        raise ApplyError(f"Can't read OpenTabletDriver's settings file {settings}: {e}") from None
    try:
        data = json.loads(text)
    except ValueError as e:
        raise ApplyError(f"OpenTabletDriver's settings file {settings} isn't valid JSON ({e}). Open "
                         "OpenTabletDriver and press Save to write it again; nothing was changed.") from None
    if not isinstance(data, dict):
        raise ApplyError(f"OpenTabletDriver's settings file {settings} doesn't look like OTD settings; "
                         "nothing was changed.")
    return data


def _entries(data: dict) -> list[tuple[str, dict]]:
    """(tablet name, filter entry) for each HoverAim Filter entry, in profile order."""
    out = []
    for prof in data.get("Profiles") or []:
        if not isinstance(prof, dict):
            continue
        for f in prof.get("Filters") or []:
            if isinstance(f, dict) and f.get("Path") == FILTER_PATH:
                out.append((str(prof.get("Tablet") or "unnamed tablet"), f))
    return out


def _set(entry: dict, prop: str, value: float) -> None:
    settings = entry.get("Settings")
    if not isinstance(settings, list):
        settings = entry["Settings"] = []
    for s in settings:
        if isinstance(s, dict) and s.get("Property") == prop:
            s["Value"] = value
            return
    settings.append({"Property": prop, "Value": value})


def _stamp(now: datetime) -> str:
    return now.strftime("%Y-%m-%d_%H%M%S")


def _free(folder: Path, kind: str, stamp: str) -> Path:
    p, n = folder / f"settings.hoveraim-{kind}-{stamp}.json", 2
    while p.exists():
        p, n = folder / f"settings.hoveraim-{kind}-{stamp}-{n}.json", n + 1
    return p


def _order(p: Path) -> tuple:
    m = _NAME.match(p.name)
    return (m.group(2), int(m.group(3) or 1)) if m else ("", 0)


def backups(settings: Path) -> list[Path]:
    """HoverAim backups next to settings.json, both kinds (backup and undone), newest first."""
    folder = Path(settings).parent
    if not folder.is_dir():
        return []
    return sorted((p for p in folder.iterdir() if _NAME.match(p.name)), key=_order, reverse=True)


def _prune(settings: Path) -> None:
    """Keeps at most KEEP HoverAim backups. Undone copies go first (oldest first), then restorable backups oldest
    first, but the oldest restorable one (the settings from before the first apply) only if nothing else can go."""
    allb = backups(settings)
    excess = len(allb) - KEEP
    if excess <= 0:
        return
    oldest_first = list(reversed(allb))
    undone = [b for b in oldest_first if _NAME.match(b.name).group(1) == "undone"]
    restorable = [b for b in oldest_first if _NAME.match(b.name).group(1) == "backup"]
    order = undone + restorable[1:] + restorable[:1]
    for old in order[:excess]:
        try:
            old.unlink()
        except OSError:
            pass


def _write_atomic(settings: Path, text: str) -> None:
    """Writes text to a temporary file in the same folder and moves it over settings (keeping its file mode)."""
    settings = Path(settings)
    fd, tmp = tempfile.mkstemp(prefix=".settings.hoveraim-", suffix=".tmp", dir=settings.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        try:
            os.chmod(tmp, settings.stat().st_mode & 0o7777)
        except OSError:
            pass
        os.replace(tmp, settings)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _dump(data: dict) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def write_preset(settings: Path, params: dict, now: datetime) -> tuple[Path, list[str]]:
    """Writes the four slider values of params into every HoverAim Filter entry of OTD's settings file, after a
    backup. Returns (backup path, tablet names that got the values). ApplyError (and nothing written) when the
    file is missing or unreadable, or no profile has the HoverAim Filter."""
    settings = Path(settings)
    missing = [k for k in SLIDERS if not isinstance(params.get(k), (int, float))]
    if missing:
        raise ApplyError(f"The preset has no value for {', '.join(missing)}; nothing was changed.")
    data = _load(settings)
    entries = _entries(data)
    if not entries:
        raise ApplyError(ADD_FILTER)
    for _, entry in entries:
        for k in SLIDERS:
            _set(entry, k, float(params[k]))
    backup = _free(settings.parent, "backup", _stamp(now))
    try:
        shutil.copy2(settings, backup)
    except OSError as e:
        raise ApplyError(f"Couldn't back up {settings} ({e}); nothing was changed.") from None
    try:
        _write_atomic(settings, _dump(data))
    except OSError as e:
        backup.unlink(missing_ok=True)
        raise ApplyError(f"Couldn't write {settings} ({e}); the old file is untouched.") from None
    try:
        _prune(settings)
    except OSError:  # the new file is in place: an old backup left over is no reason to fail
        pass
    return backup, [t for t, _ in entries]


def read_back(settings: Path) -> list[tuple[str, dict]]:
    """(tablet, {slider: value}) for each HoverAim Filter entry in OTD's settings file, as it is on disk."""
    out = []
    for tablet, entry in _entries(_load(Path(settings))):
        vals = {s.get("Property"): s.get("Value") for s in entry.get("Settings") or [] if isinstance(s, dict)}
        out.append((tablet, {k: vals.get(k) for k in SLIDERS}))
    return out


def undo(settings: Path, now: datetime) -> Path | None:
    """Steps back one apply: the newest backup not yet undone goes back into place and is renamed to the undone
    name; the file it replaces is kept as an undone copy too (so a later undo never lands on it). Returns the
    backup restored, or None when there is nothing to undo."""
    settings = Path(settings)
    restorable = [p for p in backups(settings) if _NAME.match(p.name).group(1) == "backup"]
    if not restorable:
        return None
    src = restorable[0]
    try:
        text = src.read_text(encoding="utf-8-sig")
        json.loads(text)
    except (OSError, ValueError) as e:
        raise ApplyError(f"The backup {src.name} can't be read ({e}); nothing was changed.") from None
    if settings.exists():
        try:
            shutil.copy2(settings, _free(settings.parent, "undone", _stamp(now)))
        except OSError as e:
            raise ApplyError(f"Couldn't keep a copy of {settings} ({e}); nothing was changed.") from None
    try:
        _write_atomic(settings, text)
    except OSError as e:
        raise ApplyError(f"Couldn't write {settings} ({e}); the old file is untouched.") from None
    m = _NAME.match(src.name)
    done = settings.parent / src.name.replace("hoveraim-backup-", "hoveraim-undone-", 1)
    if done.exists():
        done = _free(settings.parent, "undone", m.group(2))
    try:
        os.replace(src, done)
        _prune(settings)
    except OSError:  # the old settings are back in place: bookkeeping trouble is no reason to fail
        pass
    return done
