"""Tune history: every `hoveraim tune` is saved to fits/<YYYY-MM-DD_HHMMSS>.json, with a copy of its report."""
from __future__ import annotations

import json
import math
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

from . import paths
from .settings import PRESETS

DATA = paths.data_dir()
DEFAULT_FITS = DATA / "fits"
REPO = Path(__file__).resolve().parents[2]


def _clean(v):
    if isinstance(v, float) and not math.isfinite(v):
        return None
    if isinstance(v, dict):
        return {str(k): _clean(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_clean(x) for x in v]
    if hasattr(v, "item") and not isinstance(v, (str, bytes)):  # numpy scalars
        return _clean(v.item())
    return v


def fit_version() -> str:
    """git short hash of the HoverAim checkout, else the package version, else "unknown"."""
    try:
        out = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=REPO, capture_output=True, text=True,
                             timeout=5)
        if out.returncode == 0 and out.stdout.strip():
            return out.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        from importlib.metadata import version
        return version("hoveraim")
    except Exception:  # noqa: BLE001
        return "unknown"


def play_entries(fit: dict) -> list[dict]:
    """A fit's plays as {"key", "logs"}; fits saved before log names were kept give logs = []."""
    out = []
    for p in fit.get("plays") or []:
        if isinstance(p, str):
            out.append({"key": p, "logs": []})
        elif isinstance(p, dict) and "key" in p:
            out.append({"key": p["key"], "logs": list(p.get("logs") or [])})
    return out


def save_fit(fits_dir: Path, presets: dict, play_keys: list, report_html: Path | None,
             when: datetime, timings: list[dict] | None = None, notes: dict[str, list[str]] | None = None,
             input_key: str | None = None) -> Path:
    """Writes the fit's JSON and a copy of its report (report_html: the written report file). Returns the JSON path.
    play_keys: {"key", "logs"} per play (plain keys are accepted too). Only the presets given are saved (a tune of
    some presets saves only those); notes: each preset's note lines (why braking or stream steadiness is off).
    input_key: fit.tune_input_key of this tune, so an unchanged tune can be shown again without running it."""
    notes = notes or {}
    fits_dir = Path(fits_dir)
    fits_dir.mkdir(parents=True, exist_ok=True)
    stem = when.strftime("%Y-%m-%d_%H%M%S")
    path, n = fits_dir / f"{stem}.json", 2
    while path.exists():
        path, n = fits_dir / f"{stem}-{n}.json", n + 1
    doc = {
        "when": when.isoformat(timespec="seconds"),
        "version": fit_version(),
        "plays": play_entries({"plays": list(play_keys)}),
        "presets": {name: (None if params is None else
                           {"params": params, "metrics": metrics, "notes": list(notes.get(name) or [])})
                    for name, (params, metrics) in presets.items()},
    }
    if input_key is not None:
        doc["input_key"] = input_key
    if timings is not None:
        doc["timings"] = timings  # wall-clock seconds, simulator passes and plays per fit phase
    path.write_text(json.dumps(_clean(doc), indent=2, allow_nan=False), encoding="utf-8")
    if report_html is not None and Path(report_html).is_file():
        shutil.copyfile(report_html, path.with_suffix(".html"))
    return path


def load_fits(fits_dir: Path) -> list[dict]:
    """Every readable fit, oldest first. Each dict also gets "path"."""
    out = []
    for p in sorted(Path(fits_dir).glob("*.json")) if Path(fits_dir).is_dir() else []:
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            datetime.fromisoformat(d["when"])
            if not isinstance(d.get("presets"), dict):
                continue
        except (OSError, ValueError, KeyError, TypeError):
            continue
        d["path"] = str(p)
        out.append(d)
    out.sort(key=lambda d: datetime.fromisoformat(d["when"]))
    return out


def as_presets(fit: dict) -> dict:
    """A saved fit's presets in fit_presets' shape: name -> (params | None, metrics)."""
    out = {}
    for name, p in fit["presets"].items():
        if p is None or p.get("params") is None:
            out[name] = (None, {})
        else:
            m = {k: (float("nan") if v is None else v) for k, v in (p.get("metrics") or {}).items()}
            out[name] = (p["params"], m)
    return out


def preset_notes(fit: dict) -> dict[str, list[str]]:
    """Each preset's note lines; [] for presets (and fits from before notes) without any."""
    out = {}
    for name, p in fit["presets"].items():
        n = p.get("notes") if isinstance(p, dict) else None
        out[name] = [str(x) for x in n] if isinstance(n, list) else []
    return out


def latest_presets(fits: list[dict]) -> dict[str, tuple[dict | None, dict, list[str], dict]]:
    """For each preset (in PRESETS order), from the newest fit that has it: (params, metrics, notes, fit).
    fits: load_fits' list (oldest first). A preset no fit has is absent. A tune of some presets saves only those,
    so the others come from older tunes."""
    out = {}
    for name in PRESETS:
        for f in reversed(fits):
            params, metrics = as_presets(f).get(name, (None, {}))
            if params is not None:
                out[name] = (params, metrics, preset_notes(f).get(name, []), f)
                break
    return out


def when_label(fit: dict) -> str:
    return datetime.fromisoformat(fit["when"]).strftime("%Y-%m-%d %H:%M")
