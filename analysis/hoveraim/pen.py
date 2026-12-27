"""One pen track per log: the raw pen converted to mm and screen px once, and the lookups every measure needs."""
from __future__ import annotations

import numpy as np

from .haimlog import HaimLog
from .mapping import AreaMap, area_from_header, screen_to_osu, tablet_to_screen


def _frozen(a: np.ndarray) -> np.ndarray:
    a.flags.writeable = False
    return a


class PenTrack:
    """A log's raw pen samples: `t` (UTC s), `units` (tablet units, n x 2), `mm`, `screen`. The arrays are read-only:
    many measures share them. Built by `pen_of`, which keeps it on the log."""

    def __init__(self, log: HaimLog):
        raw = log.raw
        self._header = log.header
        self.t = _frozen(raw["t"].astype(float))
        self.units = _frozen(np.column_stack([raw["x"], raw["y"]]).astype(float))
        self._area: AreaMap | None = None
        self._mm: np.ndarray | None = None
        self._screen: np.ndarray | None = None
        self._sorted: bool | None = None

    @property
    def area(self) -> AreaMap:
        """The play area from the log header; raises as `area_from_header` does when the header has none."""
        if self._area is None:
            self._area = area_from_header(self._header)
        return self._area

    @property
    def upmm(self) -> np.ndarray:
        """Tablet units per mm, (x, y)."""
        am = self.area
        return np.array([am.units_per_mm_x, am.units_per_mm_y])

    @property
    def mm(self) -> np.ndarray:
        if self._mm is None:
            self._mm = _frozen(self.units / self.upmm)
        return self._mm

    @property
    def screen(self) -> np.ndarray:
        if self._screen is None:
            self._screen = _frozen(tablet_to_screen(self.area, self.units))
        return self._screen

    def window(self, w0: float, w1: float) -> slice | np.ndarray:
        """The samples with w0 <= t <= w1: a slice when the log is in time order (two searches find it), else a
        boolean mask. Either indexes the log's `raw` and this track's arrays."""
        t = self.t
        if self._sorted is None:
            self._sorted = len(t) < 2 or bool(np.all(t[1:] >= t[:-1]))
        if self._sorted:
            a, b = int(np.searchsorted(t, w0, side="left")), int(np.searchsorted(t, w1, side="right"))
            return slice(a, max(a, b))
        return (t >= w0) & (t <= w1)

    def at(self, wall_t) -> tuple[np.ndarray, np.ndarray]:
        """Screen position of the pen at wall times (linear between reports) and where there is a report near."""
        from . import sync  # looked up when called: sync imports this module
        return sync._sample(self.t, self.screen, wall_t)

    def osu_at(self, sync, song_ms) -> np.ndarray:
        """The pen in osu!px at song times; NaN inside gaps."""
        p, ok = self.at(sync.wall_of_song(song_ms))
        out = screen_to_osu(sync.pf, p)
        out[~ok] = np.nan
        return out


def pen_of(log: HaimLog) -> PenTrack:
    """The log's pen track, built on first use and kept on the log. Rebuilt when the log's `raw` or `header` is
    another object (a copy with new samples, a time-shifted log). Editing `log.raw` in place is not noticed:
    replace `raw` instead."""
    kept = log.__dict__.get("_pen")
    if kept is not None and kept[0] is log.raw and kept[1] is log.header:
        return kept[2]
    track = PenTrack(log)
    log.__dict__["_pen"] = (log.raw, log.header, track)
    return track


def forget_pen(logs) -> None:
    """Drop the pen tracks `pen_of` kept on these logs, when a phase is done with them (the next `pen_of` rebuilds).
    A track holds several arrays per sample, so keeping every one until exit would multiply the memory a long
    history takes."""
    for log in logs:
        log.__dict__.pop("_pen", None)
