"""Records osu! play state from tosu's websocket, so failed/quit plays can be synced to pen logs too.

Reads only what tosu already publishes (it polls osu!'s memory itself); this adds no load to osu!.
Writes ~/.local/share/hoveraim/plays/tosu-YYYY-MM-DD.jsonl: every message while playing, plus each state change.
"""
from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime, timezone
from pathlib import Path

PLAY = 2
DEFAULT_URL = "ws://127.0.0.1:24050/websocket/v2"
DEFAULT_DIR = Path.home() / ".local" / "share" / "hoveraim" / "plays"


def _get(d, *keys, default=None):
    for k in keys:
        if not isinstance(d, dict) or k not in d:
            return default
        d = d[k]
    return d


def reduce_message(msg: dict, wall: float) -> dict:
    return {
        "t": wall,
        "state": int(_get(msg, "state", "number", default=-1)),
        "md5": _get(msg, "beatmap", "checksum", default="") or "",
        "live": float(_get(msg, "beatmap", "time", "live", default=0) or 0),
        "mods": int(_get(msg, "play", "mods", "number", default=0) or 0),
        "rate": float(_get(msg, "play", "mods", "rate", default=1.0) or 1.0),
        "failed": bool(_get(msg, "play", "failed", default=False)),
        "paused": bool(_get(msg, "game", "paused", default=False)),
        "mode": int(_get(msg, "play", "mode", "number", default=_get(msg, "beatmap", "mode", "number", default=0)) or 0),
        "player": _get(msg, "play", "playerName", default="") or "",
    }


class PlayWriter:
    def __init__(self, directory: Path):
        self.dir = Path(directory)
        self._f = None
        self._day = None
        self._last_state = None

    def write(self, rec: dict) -> None:
        changed = rec["state"] != self._last_state
        self._last_state = rec["state"]
        if rec["state"] != PLAY and not changed:
            return
        day = datetime.fromtimestamp(rec["t"], timezone.utc).strftime("%Y-%m-%d")
        if day != self._day:
            self.close()
            self.dir.mkdir(parents=True, exist_ok=True)
            self._f = open(self.dir / f"tosu-{day}.jsonl", "a", encoding="utf-8")
            self._day = day
        self._f.write(json.dumps(rec, separators=(",", ":")) + "\n")
        if changed:
            self._f.flush()

    def close(self) -> None:
        if self._f:
            self._f.close()
            self._f = None
            self._day = None


async def record(url: str = DEFAULT_URL, directory: Path = DEFAULT_DIR, retry_s: float = 5.0) -> None:
    import websockets

    writer = PlayWriter(directory)
    try:
        while True:
            try:
                async with websockets.connect(url, max_size=None, ping_interval=None) as ws:
                    print(f"connected to {url}", flush=True)
                    async for raw in ws:
                        wall = time.time()
                        try:
                            writer.write(reduce_message(json.loads(raw), wall))
                        except (ValueError, TypeError):
                            continue
            except (OSError, Exception) as e:  # noqa: BLE001  tosu not running / restarted
                writer.close()
                writer._last_state = None
                print(f"tosu not reachable ({type(e).__name__}); retrying in {retry_s:.0f} s", flush=True)
                await asyncio.sleep(retry_s)
    finally:
        writer.close()
