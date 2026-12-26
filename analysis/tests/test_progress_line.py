import io

from hoveraim.progress_line import Progress, format_timings


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def test_timings_per_phase_with_sim_sets_and_plays():
    c = Clock()
    p = Progress(out=io.StringIO(), clock=c, tty=False)
    p.phase("loading plays")
    c.t = 2.0
    p.phase("responsive", plays=28)
    p.batch(5, 10)
    for _ in range(50):
        p.tick(0)
    c.t = 12.0
    p.phase("baseline", plays=100)
    p.batch(1, 40)
    c.t = 15.0
    p.phase("responsive")  # back to it: its rows add up
    p.batch(3, 10)
    c.t = 20.0
    p.finish()
    rows = {r["phase"]: r for r in p.timings()}
    assert list(rows) == ["loading plays", "responsive", "baseline"]
    assert rows["loading plays"]["seconds"] == 2.0 and rows["loading plays"]["sim_sets"] == 0
    assert rows["responsive"]["seconds"] == 15.0 and rows["responsive"]["sim_sets"] == 8
    assert rows["responsive"]["plays"] == 28 and rows["baseline"]["plays"] == 100
    assert rows["baseline"]["seconds"] == 3.0
    table = format_timings(p.timings())
    assert "responsive" in table and "15.0" in table and "total" in table.lower()


def test_tty_line_updates_in_place_and_shows_counts():
    out = io.StringIO()
    c = Clock()
    p = Progress(out=out, clock=c, tty=True)
    p.phase("balanced", plays=28)
    p.step("pass 2/3, Speed release")
    p.batch(5, 4)
    c.t = 1.0
    p.tick(0)
    c.t = 2.0
    p.tick(1)
    s = out.getvalue()
    assert "\r" in s and "balanced" in s and "pass 2/3 · Speed release" in s and " 10%" in s  # 2 of 20 jobs


def test_non_tty_output_is_throttled():
    out = io.StringIO()
    c = Clock()
    p = Progress(out=out, clock=c, tty=False, every_s=5.0)
    p.phase("stable", plays=28)
    p.batch(100, 10)
    for i in range(1000):
        c.t = i * 0.01  # 10 s of ticks
        p.tick(i // 10)
    lines = [ln for ln in out.getvalue().splitlines() if ln.strip()]
    assert "\r" not in out.getvalue()
    assert 2 <= len(lines) <= 4


def test_silent_progress_writes_nothing_but_still_times():
    c = Clock()
    p = Progress(out=None, clock=c)
    p.phase("x")
    p.batch(2, 2)
    p.tick(0)
    c.t = 1.0
    p.finish()
    assert p.timings()[0]["seconds"] == 1.0


class Rec(io.StringIO):
    """Keeps each write apart."""
    encoding = "utf-8"

    def __init__(self):
        super().__init__()
        self.writes = []

    def write(self, s):
        self.writes.append(s)
        return super().write(s)


def _bar_progress(width=lambda: 100, unicode=True):
    out, c = Rec(), Clock()
    return out, c, Progress(out=out, clock=c, tty=True, width=width, unicode=unicode)


def test_tty_redraws_in_place():
    out, c, p = _bar_progress()
    p.phase("balanced", plays=28)
    p.plan(3)
    p.step("pass 1/3, ShakeSmoothingHz")
    p.batch(5, 4)
    for i in range(10):
        c.t = i + 1.0
        p.tick(i // 4)
    assert out.writes and all(w.startswith("\r") for w in out.writes)
    assert "\n" not in out.getvalue()
    last = out.writes[-1]
    assert "balanced" in last and "█" in last and "░" in last and "%" in last and "left" in last


def test_plan_moves_the_bar_across_the_whole_phase():
    out, c, p = _bar_progress()
    p.phase("balanced")
    p.plan(4)
    p.step("pass 1/3, ShakeSmoothingHz")
    p.batch(2, 2)
    p.tick(0), p.tick(0), p.tick(1), p.tick(1)
    p.step("pass 1/3, SpeedRelease")
    p.batch(2, 2)
    for k in range(2):
        c.t = 10.0 + k
        p.tick(0)
    assert " 38%" in out.writes[-1]  # (1 step + half a step) of 4


def test_finished_phase_leaves_tick_line():
    out, c, p = _bar_progress()
    p.phase("balanced")
    c.t = 222.0
    p.phase("stable")
    assert "✓ balanced  3:42" in out.getvalue()
    c.t = 230.0
    p.finish()
    text = out.getvalue()
    assert text.endswith("\n") and "✓ stable  0:08" in text
    assert text.count("\n") == 2


def test_never_wider_than_terminal():
    out, c, p = _bar_progress(width=lambda: 40)
    p.phase("confirm on all plays", plays=100)
    p.plan(10)
    p.step("pass 2/3, StreamSteadiness")
    p.batch(7, 30)
    for i in range(50):
        c.t = i * 0.5
        p.tick(i // 30)
    c.t = 99.0
    p.finish()
    for w in out.writes:
        for seg in w.split("\r"):
            assert len(seg.rstrip("\n")) <= 39, repr(seg)


def test_width_without_columns(monkeypatch):
    monkeypatch.delenv("COLUMNS", raising=False)
    out, c = Rec(), Clock()
    p = Progress(out=out, clock=c, tty=True)
    p.phase("a very long phase name " * 3)
    p.step("pass 1/3, ShakeSmoothingHz " * 4)
    p.batch(3, 3)
    p.tick(0)
    import shutil
    cols = shutil.get_terminal_size().columns
    assert all(len(seg) <= cols - 1 for w in out.writes for seg in w.split("\r"))


def test_ascii_fallback():
    out, c, p = _bar_progress(unicode=False)
    p.phase("balanced")
    p.plan(2)
    p.step("pass 1/3, ShakeSmoothingHz")
    p.batch(1, 4)
    c.t = 5.0
    p.tick(0)
    p.finish()
    text = out.getvalue()
    assert "█" not in text and "░" not in text and "✓" not in text and "·" not in text
    assert "#" in text and "-" in text and "ok balanced" in text


def test_unicode_follows_the_output_encoding():
    class Latin(Rec):
        encoding = "cp1252"
    out = Latin()
    p = Progress(out=out, clock=Clock(), tty=True, width=lambda: 80)
    p.phase("x")
    p.finish()
    assert "ok x" in out.getvalue()


def test_an_interruption_resumes_without_a_tick_line():
    out, c, p = _bar_progress()
    p.phase("responsive")
    p.plan(5)
    p.step("pass 1/3, ShakeSmoothingHz")
    p.push("baseline", plays=100)
    c.t = 3.0
    p.pop()
    text = out.getvalue()
    assert "✓ baseline" in text and "✓ responsive" not in text
    assert p.current == "responsive"
    p.step("pass 1/3, SpeedRelease")
    p.batch(1, 1)
    assert " 20%" in out.writes[-1]  # the plan survived the interruption
    rows = {r["phase"]: r["seconds"] for r in p.timings()}
    assert rows["baseline"] == 3.0
