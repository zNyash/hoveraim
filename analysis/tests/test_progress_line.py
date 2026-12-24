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
    assert "\r" in s and "balanced" in s and "pass 2/3" in s and "2/20" in s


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
