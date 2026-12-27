"""hoveraim apply: put a tuned preset into OpenTabletDriver's settings, or step back."""
from __future__ import annotations

import sys
from pathlib import Path

from .. import paths
from ..settings import APPLY_ROWS


APPLIED = {
    "applied live": "OpenTabletDriver is using them now (applied live).",
    "restarted the OTD service": "OpenTabletDriver is using them now (restarted the OTD service).",
    "restarted the OTD daemon": "OpenTabletDriver is using them now (restarted the OTD daemon).",
    "not running": "OpenTabletDriver isn't running; it will use these when it starts.",
}
UX_STALE = "OpenTabletDriver's window still shows the old values: reopen it before pressing Save there."


def _pick_preset(name: str, fit_file: Path | None, fits_dir: Path | None, say) -> tuple[dict, dict] | None:
    """(params, the saved tune it comes from) for `name`, or None after saying why."""
    import json

    from .. import history
    if fit_file is not None:
        try:
            fit = json.loads(Path(fit_file).read_text(encoding="utf-8"))
            params = history.as_presets(fit).get(name, (None, {}))[0]
            history.when_label(fit)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            say(f"Can't read the saved tune {fit_file}.")
            return None
        if params is None:
            say(f"The tune {fit_file} has no {name} preset.")
            return None
        fit["path"] = str(fit_file)
        return params, fit
    latest = history.latest_presets(history.load_fits(fits_dir or history.DEFAULT_FITS))
    if name not in latest:
        say(f"No saved tune has the {name} preset. Run: hoveraim tune")
        return None
    params, _, _, fit = latest[name]
    return params, fit


def apply_preset(name: str | None, *, undo: bool = False, fit_file: Path | None = None,
                 settings: Path | None = None, runner=None, out=None, fits_dir: Path | None = None) -> int:
    """Puts a tuned preset into OpenTabletDriver's settings (after a backup) and makes OTD use it; undo=True steps
    back one apply instead. Prints what it did to `out`. Returns the exit code."""
    from datetime import datetime

    from .. import history, otd_apply, otd_process
    out = out if out is not None else sys.stdout

    def say(*a):
        print(*a, file=out)
    settings = Path(settings) if settings is not None else paths.otd_settings()
    now = datetime.now()

    def failed(e: BaseException) -> str:
        return str(e) if isinstance(e, otd_apply.ApplyError) else f"Something went wrong: {e}"
    # 1. change the file; a failure here leaves the old file (and no backup) behind
    try:
        if undo:
            restored = otd_apply.undo(settings, now)
            if restored is None:
                say("Nothing to undo: hoveraim hasn't changed OpenTabletDriver's settings since the last undo.")
                return 0
            backup = None
        else:
            picked = _pick_preset(name, fit_file, fits_dir, say)
            if picked is None:
                return 1
            params, fit = picked
            say(f"{name.capitalize()} preset from the tune of {history.when_label(fit)}.")
            entry = (fit.get("presets") or {}).get(name)
            if isinstance(entry, dict) and "notes" not in entry and params.get("BrakingWeight", 0) > 0:
                # a tune from before tunes tested braking never decided it earns its place
                params = dict(params, BrakingWeight=0.0)
                say("That tune was made before tunes tested braking, so Braking weight is set to 0. "
                    "Run hoveraim tune to find out whether braking helps you.")
            backup, _ = otd_apply.write_preset(settings, params, now)
    except (otd_apply.ApplyError, OSError) as e:
        say(failed(e))
        return 1
    # 2. the file is changed: say what is in it, then make OTD use it
    try:
        if undo:
            say("Put back OpenTabletDriver's settings from before the last apply.")
            paths.update_settings(last_apply=None)
        else:
            paths.update_settings(last_apply={"preset": name, "when": now.isoformat(timespec="seconds"),
                                              "fit": str(fit.get("path", ""))})
        say(f"Written to {settings}:")
        for tablet, vals in otd_apply.read_back(settings):
            cells = ", ".join(f"{label} {fmt.format(vals[k]) if isinstance(vals.get(k), (int, float)) else '–'}"
                              for k, label, fmt in APPLY_ROWS)
            say(f"  {tablet}: {cells}")
        how = otd_process.apply_live(settings, runner)
    except (otd_apply.ApplyError, OSError) as e:
        say(failed(e))
        if backup is not None:
            say(f"The new values are in {settings}. Your old settings are in {backup}.\n"
                "To put them back: hoveraim apply --undo")
        else:
            say(f"Your settings from before the last apply are back in {settings}; restart OpenTabletDriver to "
                "use them.")
        return 1
    say(APPLIED[how])
    if how != "not running" and otd_process.ux_running(runner):
        say(UX_STALE)
    if backup is not None:
        say(f"Your old settings are kept in {backup.name}. To step back: hoveraim apply --undo")
    return 0
