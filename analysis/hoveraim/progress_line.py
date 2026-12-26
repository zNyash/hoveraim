"""A status line for long runs (the tune) and a wall-clock time per phase, so slow phases can be found.

On a terminal: one line redrawn in place, `balanced  ████████░░░░  62%  pass 2/3 · Shake smoothing  ~4:10 left`,
never wider than the terminal, and a `✓ balanced  3:42` line as each phase ends. Otherwise: a plain line at most
every few seconds.
"""
from __future__ import annotations

import re
import shutil
import sys
import time
from collections.abc import Callable

BAR_MAX, BAR_MIN = 24, 6
SLIDER_LABELS = {"ShakeSmoothingHz": "Shake smoothing", "SpeedRelease": "Speed release",
                 "BrakingWeight": "Braking weight", "StreamSteadiness": "Stream steadiness"}
_PASS = re.compile(r"^pass (\d+/\d+), (.+)$")


def _can_encode(out, text: str) -> bool:
    enc = getattr(out, "encoding", None) or "utf-8"
    try:
        text.encode(enc)
        return True
    except (UnicodeEncodeError, LookupError):
        return False


def _terminal_width() -> int:
    return shutil.get_terminal_size().columns


def _clock_text(s: float) -> str:
    s = max(0, int(round(s)))
    return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


class Progress:
    """phase(name) starts a timed phase (a phase entered again adds to its row); push(name)/pop() run a phase
    inside the current one and resume it; plan(n) says the current phase has n search steps, so its bar runs
    across the whole phase; step(text) starts one (and is detail for the status line); batch(sets, groups) starts
    a batch of simulator jobs (sets x play groups) and tick(set) counts one finished job. out=None: silent, but
    still timed. tty: redraw one line in place (default: whether out is a terminal); otherwise a plain line at
    most every `every_s` seconds. width: the terminal's width (default: asked each time); unicode: draw █ ░ ✓ ·
    (default: when out's encoding can)."""

    def __init__(self, out=..., clock: Callable[[], float] = time.monotonic, tty: bool | None = None,
                 every_s: float = 5.0, width: Callable[[], int] | None = None, unicode: bool | None = None):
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
        self.width = width or _terminal_width
        self.unicode = _can_encode(out, "█░✓·") if unicode is None else unicode
        self._plans: dict[str, list[int]] = {}  # phase: [steps planned, steps started]
        self._stack: list[str] = []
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
        self._enter(name, plays, tick=True)

    def _enter(self, name: str, plays: int | None, tick: bool, step: str = "") -> None:
        now = self.clock()
        self._close(now)
        if tick:
            self._tick_line()
        self._cur, self._since, self._step = name, now, step
        row = self._rows.setdefault(name, {"phase": name, "seconds": 0.0, "sim_sets": 0, "plays": 0})
        if plays is not None:
            row["plays"] = max(row["plays"], int(plays))
        self._batch_reset()
        self._show(force=True)

    def push(self, name: str, plays: int | None = None) -> None:
        """Runs phase `name` inside the current one; pop() ends it and resumes the current one as it was."""
        self._stack.append((self._cur, self._step))
        self._enter(name, plays, tick=False)

    def pop(self) -> None:
        prev, step = self._stack.pop() if self._stack else (None, "")
        if prev is None:
            self.finish()
            return
        self._enter(prev, None, tick=True, step=step)

    @property
    def current(self) -> str | None:
        return self._cur

    def plan(self, steps: int) -> None:
        """The current phase has `steps` search steps: each step() starts one, and the bar spans them all."""
        if self._cur is not None:
            self._plans[self._cur] = [max(1, int(steps)), 0]
            self._show(force=True)

    def step(self, text: str) -> None:
        self._step = text
        plan = self._plans.get(self._cur)
        if plan is not None:
            plan[1] += 1
        self._batch_reset()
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

    # ---------- the terminal bar ----------

    def _limit(self) -> int:
        try:
            w = int(self.width())
        except Exception:  # noqa: BLE001
            w = 80
        return max(10, w) - 1

    def _batch_share(self) -> float | None:
        total = self._sets * self._groups
        return min(1.0, self._jobs_done / total) if total else None

    def share(self) -> float | None:
        """How much of the current phase is done (0..1), or None when it can't be told."""
        b = self._batch_share()
        plan = self._plans.get(self._cur)
        if plan is not None:
            total, started = plan
            return min(1.0, (max(started - 1, 0) + (b or 0.0)) / total)
        return b

    def _left(self, share: float | None, now: float) -> str:
        if share is None or share <= 0.0:
            return ""
        if self._cur in self._plans:
            spent = now - self._since + self._rows[self._cur]["seconds"]
            return _clock_text(spent / share * (1.0 - share)) if share >= 0.02 else ""
        if self._jobs_done:
            total = self._sets * self._groups
            return _clock_text((now - self._batch_t) / self._jobs_done * (total - self._jobs_done))
        return ""

    def _step_text(self) -> str:
        m = _PASS.match(self._step)
        if m:
            dot = "·" if self.unicode else "-"
            return f"pass {m.group(1)} {dot} {SLIDER_LABELS.get(m.group(2), m.group(2))}"
        return self._step

    def bar_line(self, limit: int | None = None) -> str:
        """The terminal status line, at most `limit` characters: parts are dropped from the right (time left,
        then the step, then the bar) until it fits."""
        limit = self._limit() if limit is None else limit
        now = self.clock()
        name = self._cur or ""
        share = self.share()
        step = self._step_text()
        if share is None:  # no simulator jobs to count (yet): the phase and its step
            text = "  ".join(p for p in (name, step) if p)
            return text if len(text) <= limit else name[:limit]
        pct = f"{int(round(share * 100)):>3}%"
        left = self._left(share, now)
        tails = ([pct, step, f"~{left} left" if left else ""], [pct, step], [pct])
        full, empty = ("█", "░") if self.unicode else ("#", "-")
        for tail in tails:
            rest = "  ".join(p for p in [name] + tail if p)
            room = limit - len(rest) - 2
            if room >= BAR_MIN:
                n = min(BAR_MAX, room)
                k = int(round(share * n))
                bar = full * k + empty * (n - k)
                return "  ".join(p for p in [name, bar] + tail if p)
        text = f"{name}  {pct}"
        return text if len(text) <= limit else text[:limit]

    def _draw(self, text: str, end: str = "") -> None:
        pad = max(0, min(self._width, self._limit()) - len(text))
        self.out.write("\r" + text + " " * pad + end)
        self._width = 0 if end else len(text)

    def _tick_line(self) -> None:
        """On a terminal, the phase that just ended leaves one line: ✓ name  time."""
        if self.out is None or not self.tty or self._cur is None:
            return
        mark = "✓" if self.unicode else "ok"
        text = f"{mark} {self._cur}  {_clock_text(self._rows[self._cur]['seconds'])}"
        self._draw(text[:self._limit()], "\n")
        self.out.flush()

    def _show(self, force: bool = False) -> None:
        if self.out is None:
            return
        now = self.clock()
        if self.tty:
            if not force and now - self._last_print < 0.1:
                return
            if self._cur is None:
                return
            self._draw(self.bar_line())
        else:
            if now - self._last_print < self.every_s:
                return
            self.out.write(self.line() + "\n")
        self._last_print = now
        self.out.flush()

    def finish(self) -> None:
        """Ends the current phase; on a terminal it leaves its ✓ line in place of the status line."""
        now = self.clock()
        self._close(now)
        self._since = now
        self._tick_line()
        self._cur = None
        self._stack.clear()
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
