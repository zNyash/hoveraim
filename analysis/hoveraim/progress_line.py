"""A status line for long runs (the fit) and a wall-clock time per phase, so slow phases can be found."""
from __future__ import annotations

import sys
import time
from collections.abc import Callable


def _clock_text(s: float) -> str:
    s = max(0, int(round(s)))
    return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


class Progress:
    """phase(name) starts a timed phase (a phase entered again adds to its row); step(text) is detail for the
    status line only; batch(sets, groups) starts a batch of simulator jobs (sets x play groups) and tick(set)
    counts one finished job. out=None: silent, but still timed. tty: rewrite one line in place (default: whether
    out is a terminal); otherwise a plain line at most every `every_s` seconds."""

    def __init__(self, out=..., clock: Callable[[], float] = time.monotonic, tty: bool | None = None,
                 every_s: float = 5.0):
        if out is ...:
            out = sys.stdout  # looked up now, not when this module was imported
        self.out = out
        self.clock = clock
        if tty is None:
            try:
                tty = bool(out is not None and out.isatty())
            except (AttributeError, ValueError, OSError):
                tty = False
        self.tty = tty
        self.every_s = every_s
        self.t0 = clock()
        self._rows: dict[str, dict] = {}
        self._cur: str | None = None
        self._since = self.t0
        self._step = ""
        self._last_print = -1e18
        self._width = 0
        self._batch_reset()

    def _batch_reset(self) -> None:
        self._sets = self._groups = self._jobs_done = 0
        self._per_set: dict[int, int] = {}
        self._sets_done = 0
        self._batch_t = self.clock()

    def _close(self, now: float) -> None:
        if self._cur is not None:
            self._rows[self._cur]["seconds"] += now - self._since

    def phase(self, name: str, plays: int | None = None) -> None:
        now = self.clock()
        self._close(now)
        self._cur, self._since, self._step = name, now, ""
        row = self._rows.setdefault(name, {"phase": name, "seconds": 0.0, "sim_sets": 0, "plays": 0})
        if plays is not None:
            row["plays"] = max(row["plays"], int(plays))
        self._batch_reset()
        self._show(force=True)

    @property
    def current(self) -> str | None:
        return self._cur

    def step(self, text: str) -> None:
        self._step = text
        self._show(force=True)

    def batch(self, total_sets: int, total_groups: int, plays: int | None = None) -> None:
        self._batch_reset()
        self._sets, self._groups = int(total_sets), int(total_groups)
        if self._cur is not None:
            row = self._rows[self._cur]
            row["sim_sets"] += int(total_sets)
            if plays is not None:
                row["plays"] = max(row["plays"], int(plays))
        self._show(force=True)

    def tick(self, set_index: int | None = None) -> None:
        self._jobs_done += 1
        if set_index is not None and self._groups:
            n = self._per_set.get(set_index, 0) + 1
            self._per_set[set_index] = n
            if n == self._groups:
                self._sets_done += 1
        self._show()

    def line(self) -> str:
        now = self.clock()
        parts = [f"[{_clock_text(now - self.t0)}] {self._cur or ''}"]
        if self._step:
            parts[0] += f" ({self._step})"
        total = self._sets * self._groups
        if total:
            # jobs run longest first across all settings, so whole settings finish late: show the share done
            parts.append(f"settings {self._jobs_done / self._groups:.1f}/{self._sets}")
            parts.append(f"play groups {self._jobs_done}/{total}")
            if self._jobs_done:
                left = (now - self._batch_t) / self._jobs_done * (total - self._jobs_done)
                parts.append(f"~{_clock_text(left)} left")
        return ", ".join(parts)

    def _show(self, force: bool = False) -> None:
        if self.out is None:
            return
        now = self.clock()
        if self.tty:
            if not force and now - self._last_print < 0.1:
                return
            text = self.line()
            pad = max(0, self._width - len(text))
            self.out.write("\r" + text + " " * pad)
            self._width = len(text)
        else:
            if now - self._last_print < self.every_s:
                return
            self.out.write(self.line() + "\n")
        self._last_print = now
        self.out.flush()

    def finish(self) -> None:
        """Ends the current phase; on a terminal, moves past the status line."""
        self._close(self.clock())
        self._cur = None
        if self.out is not None and self.tty and self._width:
            self.out.write("\r" + " " * self._width + "\r")
            self.out.flush()
            self._width = 0

    def timings(self) -> list[dict]:
        rows = [dict(r) for r in self._rows.values()]
        if self._cur is not None:
            for r in rows:
                if r["phase"] == self._cur:
                    r["seconds"] += self.clock() - self._since
        for r in rows:
            r["seconds"] = round(r["seconds"], 3)
        return rows


def format_timings(rows: list[dict]) -> str:
    """Plain-text table: phase, time, simulator passes (parameter sets), plays."""
    w = max([len("phase"), len("total")] + [len(r["phase"]) for r in rows]) + 2
    lines = ["phase".ljust(w) + "time (s)".rjust(10) + "sim sets".rjust(10) + "plays".rjust(8)]
    for r in rows:
        lines.append(r["phase"].ljust(w) + f"{r['seconds']:10.1f}" + f"{r['sim_sets']:10d}" + f"{r['plays']:8d}")
    lines.append("total".ljust(w) + f"{sum(r['seconds'] for r in rows):10.1f}"
                 + f"{sum(r['sim_sets'] for r in rows):10d}")
    return "\n".join(lines)
