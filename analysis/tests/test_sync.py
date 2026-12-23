from datetime import datetime, timedelta, timezone

from conftest import frames_text, to_ticks, write_haim, write_osr
from hoveraim.beatmap import MOD_DT
from hoveraim.osr import Replay
from hoveraim.sync import coarse_start, fine_sync, match_plays
from synth import START, make_play

import numpy as np


def test_coarse_sync_dt():
    end = datetime(2026, 12, 23, 12, 0, 0, tzinfo=timezone.utc)
    frames = np.array([[0, 0, 0, 0], [90_000, 0, 0, 0]], float)
    r = Replay(0, 1, "a" * 32, "p", MOD_DT, end, frames)
    assert coarse_start(r) == (end - timedelta(minutes=1)).timestamp()


def test_fine_sync_recovers_offset():
    log, rep = make_play(offset_s=0.137, y0=130.0)
    s = fine_sync(log, rep, coarse_start(rep))
    assert abs(s.offset_s - 0.137) <= 0.002
    assert abs(s.pf.y0 - 130.0) <= 1.0
    assert s.ok


def test_sync_tolerates_pen_gaps():
    log, rep = make_play(offset_s=0.137, gaps=[(10_000, 10_200), (25_000, 25_200), (40_000, 40_200)])
    s = fine_sync(log, rep, coarse_start(rep))
    assert abs(s.offset_s - 0.137) <= 0.002
    assert s.ok


def test_match_multiple_plays_in_session(tmp_path):
    t0 = to_ticks(START)
    log = write_haim(tmp_path / "s.haim", [(t0, 0, 0, 0, 1, 255), (t0 + 600 * 10_000_000, 0, 0, 0, 1, 255)])
    two_min = frames_text([(0, 1, 1, 0), (120_000, 1, 1, 0)])
    r1 = write_osr(tmp_path / "r1.osr", two_min, end_utc=START + timedelta(minutes=3))
    r2 = write_osr(tmp_path / "r2.osr", two_min, end_utc=START + timedelta(minutes=6))
    old = write_osr(tmp_path / "old.osr", two_min, end_utc=START - timedelta(days=1))
    pairs = match_plays([log], [r1, r2, old])
    assert sorted(r.name for _, r in pairs) == ["r1.osr", "r2.osr"]
    assert all(l == log for l, _ in pairs)
