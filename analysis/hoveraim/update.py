"""Finding out a newer HoverAim release is out, and offering to update through the installer's kept copy.

The check is one HEAD request to GitHub's releases/latest, read from its redirect (no API, no rate limit), at most
once a day. Offline, slow or odd answers are silent: nothing is asked and the command carries on.
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from collections.abc import Mapping
from pathlib import Path

from . import otd_process

REPO = "https://github.com/zNyash/hoveraim"
LATEST_URL = f"{REPO}/releases/latest"
INSTALL_URL = f"{REPO}#install"
TIMEOUT_S = 3.0
DAY_S = 24 * 60 * 60
CACHE_NAME = "update-check.json"
NEVER_FOR = {"record", "completion"}  # record: an update restarts OTD mid-play; completion: scripts
OSU_NAMES = {"osu!", "osu!.exe"}
_TAG = re.compile(r"/releases/tag/v([^/?#]+)$")


def tag_url(version: str) -> str:
    return f"{REPO}/releases/tag/v{version}"


def parse_version(s: str) -> tuple[int, ...] | None:
    """"0.2.10" -> (0, 2, 10); None for anything else (a pre-release suffix, letters, empty)."""
    parts = (s or "").strip().split(".")
    if not all(p.isdigit() for p in parts):
        return None
    return tuple(int(p) for p in parts)


def latest_from_redirect(location: str) -> str | None:
    """".../releases/tag/v0.2.3" -> "0.2.3"; None when the redirect doesn't point at a version tag."""
    m = _TAG.search((location or "").strip())
    if not m or parse_version(m.group(1)) is None:
        return None
    return m.group(1)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None  # leave the 302 alone, so its Location can be read


def _default_opener():
    return urllib.request.build_opener(_NoRedirect).open


def fetch_latest(opener=None, timeout: float = TIMEOUT_S) -> str | None:
    """The newest release's version, or None on any trouble (offline, timeout, an odd answer)."""
    try:
        opener = opener or _default_opener()
        req = urllib.request.Request(LATEST_URL, method="HEAD", headers={"User-Agent": "hoveraim"})
        try:
            resp = opener(req, timeout=timeout)
        except urllib.error.HTTPError as e:  # the 302 lands here when redirects aren't followed
            return latest_from_redirect(e.headers.get("Location", "") if e.headers else "")
        try:
            loc = resp.headers.get("Location") if getattr(resp, "headers", None) else None
            return latest_from_redirect(loc or getattr(resp, "url", "") or "")
        finally:
            close = getattr(resp, "close", None)
            if close:
                close()
    except Exception:  # noqa: BLE001  an update check never breaks a command
        return None


def _read_cache(cache: Path) -> dict:
    try:
        data = json.loads(Path(cache).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def due(cache: Path, now: float) -> bool:
    """True when the last check was a day ago or more (or never, or the file is unreadable)."""
    at = _read_cache(cache).get("checked_at")
    if not isinstance(at, (int, float)) or isinstance(at, bool):
        return True
    return now - at >= DAY_S or now < at


def remember(cache: Path, now: float, latest: str | None) -> None:
    try:
        cache = Path(cache)
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps({"checked_at": now, "latest": latest}), encoding="utf-8")
    except OSError:
        pass


def newer(latest: str | None, current: str) -> bool:
    a, b = parse_version(latest or ""), parse_version(current)
    return a is not None and b is not None and a > b


def should_check(cmd: str | None, *, settings: dict, env: Mapping, tty: bool, frozen: bool,
                 osu_running: bool) -> bool:
    if cmd in NEVER_FOR or not tty or not frozen or osu_running:
        return False
    if settings.get("auto_update") is False:
        return False
    return env.get("HOVERAIM_NO_UPDATE_CHECK", "") != "1"


def osu_running(r: otd_process.Runner | None = None) -> bool:
    """True when a process named osu! (or osu!.exe) is running; False when that can't be told."""
    r = r or otd_process.DEFAULT
    try:
        if r.platform.startswith("win"):
            out = r.run(["tasklist", "/FI", "IMAGENAME eq osu!.exe", "/FO", "CSV", "/NH"], timeout=5)
            return any(line.split(",")[0].strip('"').lower() in OSU_NAMES
                       for line in (out.stdout or "").splitlines() if line.strip())
        return any(otd_process._base(p.name) in OSU_NAMES or otd_process._base(p.exe) in OSU_NAMES
                   for p in r.processes())
    except Exception:  # noqa: BLE001
        return False
