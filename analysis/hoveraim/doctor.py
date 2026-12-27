"""hoveraim doctor: checks a new player's setup, one line per check with what to do when it fails.

Every check runs even when an earlier one failed, and none raises: a check that crashes is reported as failed.
"""
from __future__ import annotations

import json
import subprocess
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from . import paths
from .settings import DOTNET_HINT

FILTER_PATH = "HoverAim.Plugin.HoverAimFilter"
LOGGER_PATH = "HoverAim.Plugin.HoverAimLogger"
DLL = "HoverAim.dll"
OLD_DLLS = ("HoverAim.Plugin.dll", "HoverAim.Core.dll")  # 0.1.9 and older: two files
SIM_TIMEOUT_S = 10.0



@dataclass(frozen=True)
class Check:
    name: str
    ok: bool | None  # None: a warning, not a failure
    detail: str


def _load_settings(settings: Path):
    """(parsed settings or None, why not)."""
    if not settings.is_file():
        return None, f"no settings at {settings}: install OpenTabletDriver 0.6.x and start it once"
    try:
        return json.loads(settings.read_text(encoding="utf-8-sig")), ""
    except (OSError, ValueError) as e:
        return None, f"{settings} could not be read ({e})"


def _check_settings(settings: Path, data, why: str) -> Check:
    if data is None:
        return Check("OTD settings", False, why)
    n = len(data.get("Profiles") or []) if isinstance(data, dict) else 0
    return Check("OTD settings", True, f"{settings} ({n} tablet profile{'s' if n != 1 else ''})")


def _check_plugin(plugin_dir: Path) -> Check:
    old = [n for n in OLD_DLLS if (plugin_dir / n).is_file()]
    if old:
        return Check("Plugin installed", False,
                     f"old install ({', '.join(old)} in {plugin_dir}): run the installer to update, then restart OTD")
    if (plugin_dir / DLL).is_file():
        return Check("Plugin installed", True, str(plugin_dir))
    return Check("Plugin installed", False,
                 f"{DLL} missing in {plugin_dir}: run the installer (or unzip HoverAim.zip there), then restart OTD")


def _enabled_in(data, path: str) -> tuple[list[str], bool]:
    """(profiles where it is enabled, whether it is present anywhere)."""
    on, present = [], False
    for prof in (data.get("Profiles") or []) if isinstance(data, dict) else []:
        for f in prof.get("Filters") or []:
            if isinstance(f, dict) and f.get("Path") == path:
                present = True
                if f.get("Enable") is True:
                    on.append(str(prof.get("Tablet") or "unnamed tablet"))
    return on, present


def _check_filter(data) -> Check:
    """HoverAim Filter is optional until the first tune: off is a warning, not a failure."""
    c = _check_enabled(data, FILTER_PATH, "Filter enabled", "HoverAim Filter", "")
    if c.ok:
        return c
    on, present = _enabled_in(data, FILTER_PATH) if data is not None else ([], False)
    what = "is off" if present else "is not added"
    return Check("Filter enabled", None, f"HoverAim Filter {what}: fine until your first hoveraim tune, then enable it "
                                         "in OTD (Filters), Save, and run hoveraim apply")


def _check_enabled(data, path: str, label: str, plugin_name: str, extra: str) -> Check:
    if data is None:
        return Check(label, False, f"can't tell without OTD settings: in OTD, Filters, enable {plugin_name}{extra}")
    on, present = _enabled_in(data, path)
    if on:
        return Check(label, True, f"on for {', '.join(on)}")
    what = "is off" if present else "is not added"
    return Check(label, False, f"{plugin_name} {what}: in OTD, Filters, enable {plugin_name}, then Save and Apply{extra}")


OSU_SOURCES = {"remembered": "remembered; change it with hoveraim set-osu", "auto": "found on its own",
               "--osu": "from --osu"}


def _check_osu(candidates: list, env=None, platform=None) -> Check:
    found, source = paths.locate_osu(None, candidates=candidates, env=env, platform=platform)
    if found is not None:
        return Check("osu! folder", True, f"{found} ({OSU_SOURCES.get(source, source)})")
    looked = ", ".join(str(c) for c in candidates) or "nowhere to look"
    stale = paths.remembered_osu_value(env, platform)
    gone = f"the remembered folder {stale} has no osu!.db any more; " if stale else ""
    return Check("osu! folder", False, f"{gone}no osu!.db found (looked in: {looked}); run hoveraim set-osu to pick "
                                       "your osu! folder (or pass it with --osu)")


def _check_resolution(candidates: list, env=None, platform=None) -> Check:
    from .mapping import osu_resolution
    found, _ = paths.locate_osu(None, candidates=candidates, env=env, platform=platform)
    if found is None:
        return Check("osu! resolution", None, "can't tell without the osu! folder")
    r = osu_resolution(found)
    if r is None:
        return Check("osu! resolution", None, f"no osu!.<your name>.cfg with a resolution in {found}: syncing "
                                              "fits the playfield on its own, starting from 1920x1080")
    mode = "fullscreen" if r.fullscreen else "windowed"
    return Check("osu! resolution", True, f"{r.width}x{r.height} {mode} (from {r.cfg.name})")


def _check_sim(sim: Path | None) -> Check:
    if sim is None or not Path(sim).is_file():
        return Check("Simulator runs", False, f"HoverAim.Sim not found{f' at {sim}' if sim else ''}: "
                                              "build it (dotnet build src/HoverAim.Sim -c Release) or set HOVERAIM_SIM")
    try:
        out = subprocess.run([str(sim), "--defaults"], capture_output=True, text=True, timeout=SIM_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        return Check("Simulator runs", False, f"{sim} gave no answer in {SIM_TIMEOUT_S:g} s")
    except OSError as e:
        return Check("Simulator runs", False, f"{sim} could not start ({e}). {DOTNET_HINT}")
    if out.returncode != 0:
        err = (out.stderr or out.stdout).strip().splitlines()
        hint = DOTNET_HINT if _looks_like_missing_runtime(out.stderr or "") else (err[-1] if err else "no message")
        return Check("Simulator runs", False, f"{sim} exited with code {out.returncode}: {hint}")
    try:
        json.loads(out.stdout)
    except ValueError:
        return Check("Simulator runs", False, f"{sim} answered something that is not its defaults")
    return Check("Simulator runs", True, str(sim))


def _looks_like_missing_runtime(text: str) -> bool:
    from .fit import sim_start_error
    return sim_start_error(text) is not None


def _check_logs(logs_dir: Path) -> Check:
    n = len(list(logs_dir.glob("*.haim"))) if logs_dir.is_dir() else 0
    if n:
        return Check("Logs present", True, f"{n} pen log{'s' if n != 1 else ''} in {logs_dir}")
    return Check("Logs present", False, f"no pen logs in {logs_dir} yet: enable HoverAim Logger in OTD and play a few maps")


def _check_disk(logs_dir: Path, settings: dict) -> Check:
    from .logclean import disk_use, max_logs, mb
    n, size = disk_use(logs_dir)
    return Check("Log disk use", True, f"{n} log{'s' if n != 1 else ''}, {mb(size)} (limit {max_logs(settings)}; "
                                       "hoveraim clean frees unused ones)")


def _tosu_answers() -> bool:
    from .recorder import DEFAULT_URL, host_port, port_open
    return port_open(*host_port(DEFAULT_URL))


def _check_tosu(candidates: list, running=None) -> Check:
    from .recorder import DEFAULT_URL, _runnable, host_port
    installed = next((Path(c) for c in candidates if _runnable(Path(c))), None)
    if (running or _tosu_answers)():
        host, port = host_port(DEFAULT_URL)
        how = f"installed at {installed}" if installed else "started by something else, e.g. osu-winello"
        return Check("tosu found", True, f"tosu running on {host}:{port} ({how}; hoveraim record uses it)")
    for c in candidates:
        if _runnable(Path(c)):
            return Check("tosu found", True, str(c))
    looked = ", ".join(str(c) for c in candidates) or "nowhere"
    return Check("tosu found", None, f"not running, and not found (looked in: {looked}). Optional: only needed "
                                     "for hoveraim record (failed plays); start osu! with tosu (osu-winello can), "
                                     "pass --tosu or set HOVERAIM_TOSU")


def _safe(name: str, fn, *args) -> Check:
    try:
        return fn(*args)
    except Exception as e:  # noqa: BLE001  doctor never throws: a crashed check is a failed check
        return Check(name, False, f"check crashed: {e}")


def _default_sim() -> Path | None:
    from . import sim
    return sim.find_sim()


def run_checks(env: Mapping[str, str] | None = None, *, platform: str | None = None, sim: Path | None = None,
               osu_candidates: list | None = None, tosu_candidates: list | None = None,
               tosu_running=None, update_fetch=None) -> list[Check]:
    """All checks, in order. The keyword arguments are for tests; left out, the real machine is looked at."""
    settings = paths.otd_settings(env, platform)
    plugin_dir = paths.otd_plugin_dir(env, platform)
    logs_dir = paths.data_dir(env, platform) / "logs"
    data, why = None, ""
    try:
        data, why = _load_settings(Path(settings))
    except Exception as e:  # noqa: BLE001
        why = f"could not be read ({e})"
    if osu_candidates is None:
        osu_candidates = _safe_list(lambda: paths.osu_candidates(env=env, platform=platform))
    if tosu_candidates is None:
        tosu_candidates = _safe_list(lambda: paths.tosu_candidates(env=env, platform=platform))
    if sim is None:
        try:
            sim = _default_sim()
        except Exception:  # noqa: BLE001
            sim = None
    return [
        _safe("OTD settings", _check_settings, settings, data, why),
        _safe("Plugin installed", _check_plugin, Path(plugin_dir)),
        _safe("Logger enabled", _check_enabled, data, LOGGER_PATH, "Logger enabled", "HoverAim Logger",
              " (it must be on: tuning reads its logs)"),
        _safe("Filter enabled", _check_filter, data),
        _safe("osu! folder", _check_osu, osu_candidates, env, platform),
        _safe("osu! resolution", _check_resolution, osu_candidates, env, platform),
        _safe("Simulator runs", _check_sim, sim),
        _safe("Logs present", _check_logs, Path(logs_dir)),
        _safe("Log disk use", _check_disk, Path(logs_dir), paths.load_settings(env, platform)),
        _safe("tosu found", _check_tosu, tosu_candidates, tosu_running),
        _safe("Updates", _check_updates, update_fetch),
    ]


def _check_updates(fetch) -> Check:
    from . import update
    return update.doctor_check(fetch)


def _safe_list(fn) -> list:
    try:
        return list(fn())
    except Exception:  # noqa: BLE001
        return []


MARKS = {True: "✓", False: "✗", None: "!"}
ASCII_MARKS = {True: "OK", False: "X", None: "!"}


def format_check(c: Check, ascii_only: bool = False) -> str:
    if ascii_only:
        return f"{ASCII_MARKS[c.ok]} {c.name} - {c.detail}"
    return f"{MARKS[c.ok]} {c.name} — {c.detail}"


def print_checks(checks: list[Check], out=None) -> int:
    """Prints one line per check; 0 when nothing failed (warnings are fine), else 1."""
    out = out or sys.stdout
    for c in checks:
        line = format_check(c)
        try:
            out.write(line + "\n")
        except UnicodeEncodeError:  # a console that can't show ✓/✗ (an old Windows code page)
            out.write(format_check(c, ascii_only=True).encode("ascii", "replace").decode("ascii") + "\n")
    out.flush()
    return 1 if any(c.ok is False for c in checks) else 0
