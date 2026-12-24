"""Where things live on each OS. The same rules as the plugin's HoverAimPaths (C#), so plugin and tool agree.

Linux: data in $XDG_DATA_HOME/hoveraim (default ~/.local/share/hoveraim), OTD in $XDG_CONFIG_HOME/OpenTabletDriver
(default ~/.config/OpenTabletDriver). Windows: %LOCALAPPDATA%\\HoverAim and %LOCALAPPDATA%\\OpenTabletDriver.

Every function takes optional `env` (a mapping like os.environ) and `platform` (like sys.platform) so tests can
ask for the other OS. On the running OS they return a Path; for the other OS a pure path of that OS's kind.
"""
from __future__ import annotations

import os
import shutil
import sys
from collections.abc import Callable, Mapping
from pathlib import Path, PurePosixPath, PureWindowsPath

BELOW_NORMAL_PRIORITY_CLASS = 0x00004000
LOW_NICE = 10  # nice value for workers and the simulator: they get the CPU only when nothing else wants it
TOSU_ENV = "HOVERAIM_TOSU"


def _plat(platform: str | None) -> str:
    return platform or sys.platform


def is_windows(platform: str | None = None) -> bool:
    return _plat(platform).startswith("win")


def _path_type(platform: str | None):
    win = is_windows(platform)
    if win == (os.name == "nt"):
        return Path
    return PureWindowsPath if win else PurePosixPath


def _env(env: Mapping[str, str] | None) -> Mapping[str, str]:
    return os.environ if env is None else env


def _home(env: Mapping[str, str], platform: str | None):
    P = _path_type(platform)
    key = "USERPROFILE" if is_windows(platform) else "HOME"
    if env.get(key):
        return P(env[key])
    return P(Path.home())


def _local_appdata(env: Mapping[str, str], platform: str | None):
    if env.get("LOCALAPPDATA"):
        return _path_type(platform)(env["LOCALAPPDATA"])
    return _home(env, platform) / "AppData" / "Local"


def _xdg(env: Mapping[str, str], name: str, platform: str | None, *default: str):
    v = env.get(name, "")
    if v.startswith("/"):  # the XDG spec: relative or empty values are ignored
        return _path_type(platform)(v)
    return _home(env, platform).joinpath(*default)


def data_dir(env: Mapping[str, str] | None = None, platform: str | None = None) -> Path:
    """HoverAim's folder: logs, plays, fits, params.json, reports."""
    env = _env(env)
    if is_windows(platform):
        return _local_appdata(env, platform) / "HoverAim"
    return _xdg(env, "XDG_DATA_HOME", platform, ".local", "share") / "hoveraim"


def otd_config_dir(env: Mapping[str, str] | None = None, platform: str | None = None) -> Path:
    """OpenTabletDriver's folder: settings.json and Plugins/."""
    env = _env(env)
    if is_windows(platform):
        return _local_appdata(env, platform) / "OpenTabletDriver"
    return _xdg(env, "XDG_CONFIG_HOME", platform, ".config") / "OpenTabletDriver"


def otd_settings(env: Mapping[str, str] | None = None, platform: str | None = None) -> Path:
    return otd_config_dir(env, platform) / "settings.json"


def otd_plugin_dir(env: Mapping[str, str] | None = None, platform: str | None = None) -> Path:
    return otd_config_dir(env, platform) / "Plugins" / "HoverAim"


# ---------- osu! ----------

def osu_dir_from_command(cmd: str | None):
    """The folder of osu!.exe from the registry's open command (`"C:\\...\\osu!.exe" "%1"`), or None."""
    if not cmd or not cmd.strip():
        return None
    cmd = cmd.strip()
    if cmd.startswith('"'):
        exe = cmd[1:].split('"', 1)[0]
    else:
        low = cmd.lower()
        i = low.find(".exe")
        exe = cmd[: i + 4] if i >= 0 else cmd.split()[0]
    return PureWindowsPath(exe).parent if exe else None


def _registry_osu() -> str | None:
    """osu!'s install folder from the registry (the osu:// handler it registers), or None."""
    try:
        import winreg  # type: ignore[import-not-found]
    except ImportError:
        return None
    for root, key in ((winreg.HKEY_CLASSES_ROOT, r"osu\shell\open\command"),
                      (winreg.HKEY_CURRENT_USER, r"Software\Classes\osu\shell\open\command")):
        try:
            with winreg.OpenKey(root, key) as k:
                d = osu_dir_from_command(winreg.QueryValue(k, None))
                if d is not None:
                    return str(d)
        except OSError:
            continue
    return None


def _glob_sorted(base, pattern: str) -> list:
    try:
        return sorted(Path(base).glob(pattern)) if Path(base).is_dir() else []
    except OSError:
        return []


def osu_candidates(env: Mapping[str, str] | None = None, platform: str | None = None,
                   registry: Callable[[], str | None] | None = None) -> list:
    """Folders where osu! stable is usually installed, most likely first."""
    env = _env(env)
    if is_windows(platform):
        out = [_local_appdata(env, platform) / "osu!"]
        found = (registry or _registry_osu)()
        if found:
            out.append(_path_type(platform)(found))
    else:
        home = _home(env, platform)
        user = env.get("USER") or home.name
        out = [home / ".local/share/osu-wine/osu!", home / "Games/osu!", home / ".wine/drive_c/osu!",
               home / f".wine/drive_c/users/{user}/AppData/Local/osu!",
               home / "Games/osu/drive_c/osu!", home / "Games/osu-stable/drive_c/osu!"]
        if _path_type(platform) is Path:  # only look inside folders on the machine that runs this
            for base in (home / "Games", home / ".local/share/lutris/prefixes",
                         home / ".local/share/bottles/bottles",
                         home / ".var/app/com.usebottles.bottles/data/bottles/bottles"):
                out += _glob_sorted(base, "*/drive_c/osu!")
                out += _glob_sorted(base, "*/drive_c/users/*/AppData/Local/osu!")
    seen, uniq = set(), []
    for p in out:
        if str(p) not in seen:
            seen.add(str(p))
            uniq.append(p)
    return uniq


def find_osu_dir(candidates: list | None = None, **kw) -> Path | None:
    """The first candidate folder that holds osu!.db, or None."""
    for d in (candidates if candidates is not None else osu_candidates(**kw)):
        try:
            if (Path(d) / "osu!.db").is_file():
                return Path(d)
        except OSError:
            continue
    return None


def osu_not_found_message(candidates: list) -> str:
    looked = "\n".join(f"  {c}" for c in candidates)
    return ("osu! not found: no osu!.db in any of these folders:\n" + looked +
            "\nPass your osu! folder (the one with osu!.db in it) with --osu, for example: --osu \"/path/to/osu!\"")


# ---------- tosu ----------

def tosu_candidates(env: Mapping[str, str] | None = None, platform: str | None = None,
                    which: Callable[[str], str | None] = shutil.which) -> list:
    """$HOVERAIM_TOSU, then tosu on PATH, then the usual install place for this OS."""
    env = _env(env)
    P = _path_type(platform)
    out = []
    if env.get(TOSU_ENV):
        out.append(P(env[TOSU_ENV]))
    on_path = which("tosu.exe" if is_windows(platform) else "tosu") or (which("tosu") if is_windows(platform) else None)
    if on_path:
        out.append(P(on_path))
    out.append(default_tosu(env, platform))
    return out


def default_tosu(env: Mapping[str, str] | None = None, platform: str | None = None):
    env = _env(env)
    if is_windows(platform):
        return _local_appdata(env, platform) / "tosu" / "tosu.exe"
    return _path_type(platform)("/opt/tosu/tosu")


# ---------- priority ----------

def lower_priority(platform: str | None = None) -> None:
    """Run this process (and what it starts) at low priority: nice 10 on Linux (never lowers it),
    below-normal priority class on Windows. Quietly does nothing where that can't be done."""
    if is_windows(platform):
        try:
            import ctypes
            k32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
            k32.SetPriorityClass(k32.GetCurrentProcess(), BELOW_NORMAL_PRIORITY_CLASS)
        except Exception:  # noqa: BLE001  not on Windows, or not allowed
            pass
        return
    try:
        if os.getpriority(os.PRIO_PROCESS, 0) < LOW_NICE:
            os.setpriority(os.PRIO_PROCESS, 0, LOW_NICE)
    except (AttributeError, OSError):  # no nice on this platform, or not allowed: run as is
        pass


def below_normal_kwargs(platform: str | None = None) -> dict:
    """Popen keyword arguments that start a child at below-normal priority on Windows (nothing elsewhere)."""
    return {"creationflags": BELOW_NORMAL_PRIORITY_CLASS} if is_windows(platform) else {}


def process_priority(pid: int = 0):
    """nice value on Linux, None where there is none (Windows)."""
    try:
        return os.getpriority(os.PRIO_PROCESS, pid)
    except (AttributeError, OSError):
        return None


__all__ = ["data_dir", "otd_config_dir", "otd_settings", "otd_plugin_dir", "osu_candidates", "find_osu_dir",
           "osu_dir_from_command", "osu_not_found_message", "tosu_candidates", "default_tosu", "lower_priority",
           "below_normal_kwargs", "process_priority", "is_windows"]
