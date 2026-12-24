import json

import numpy as np
import pytest

from hoveraim.tosu import fine_sync_objects, read_tosu_plays, tosu_sync
from hoveraim.beatmap import Beatmap, HitObject
from synth import START, make_play, osu_path

HITS = np.arange(2000, 58000, 400.0)


def _write(path, rows):
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    return path


def _row(t, live, state=2, md5="m" * 32, failed=False, paused=False, rate=1.0, mods=0, mode=0):
    return {"t": t, "state": state, "md5": md5, "live": live, "mods": mods, "rate": rate, "failed": failed,
            "paused": paused, "mode": mode, "player": "NYASH"}


def test_read_tosu_plays_splits_retries_and_fits_start(tmp_path):
    t0 = 1000.0
    rows = [_row(t0 - 1, 0, state=5)]
    rows += [_row(t0 + s / 1000 + 0.004 * np.sin(s), s) for s in range(0, 20000, 150)]       # play 1
    rows += [_row(t0 + 25 + s / 1000, s) for s in range(0, 30000, 150)]                    # retry: live jumps back
    rows += [_row(t0 + 60, 0, state=7)]                                                   # results
    plays = read_tosu_plays([_write(tmp_path / "a.jsonl", rows)])
    assert len(plays) == 2
    assert plays[0].start_wall == pytest.approx(t0, abs=0.003)
    assert plays[1].start_wall == pytest.approx(t0 + 25, abs=0.003)
    assert plays[1].song_end_ms == pytest.approx(29850)


def test_read_tosu_plays_dt_rate_and_fail_flag(tmp_path):
    rows = [_row(500 + s / 1500, s, rate=1.5, mods=64) for s in range(0, 30000, 150)]
    rows[-1]["failed"] = True
    (p,) = read_tosu_plays([_write(tmp_path / "a.jsonl", rows)])
    assert p.speed == 1.5 and p.failed
    assert p.start_wall == pytest.approx(500, abs=0.002)


def test_read_tosu_plays_ignores_paused_time(tmp_path):
    rows = [_row(100 + s / 1000, s) for s in range(0, 10000, 150)]
    rows += [_row(100 + 10 + k * 0.15, 10000, paused=True) for k in range(40)]          # 6 s paused
    rows += [_row(100 + 16 + s / 1000, 10000 + s) for s in range(0, 10000, 150)]
    (p,) = read_tosu_plays([_write(tmp_path / "a.jsonl", rows)])
    assert p.start_wall == pytest.approx(100, abs=0.003)
    assert p.paused


def test_fine_sync_objects_recovers_offset():
    log, rep = make_play(offset_s=0.137)
    pts = osu_path(HITS)
    bm = Beatmap([HitObject(t, x, y, "circle") for t, (x, y) in zip(HITS, pts)], 4.0)
    rough = tosu_sync(START.timestamp() + 0.137 - 0.080, 1.0)  # tosu anchor 80 ms early
    s = fine_sync_objects(log, bm, rough, song_range=(0, 58000))
    assert s.ok
    assert s.wall_of_song(0) == pytest.approx(START.timestamp() + 0.137, abs=0.003)


def test_tosu_play_results_from_last_row(tmp_path):
    rows = [_row(500 + s / 1000, s) for s in range(0, 20000, 150)]
    for i, r in enumerate(rows):
        r.update(hits=[i, 0, 0, 0], acc=100.0, ur=70.0, combo=i)
    rows[-1].update(hits=[120, 7, 1, 3], acc=95.5, ur=88.5, combo=140)
    (p,) = read_tosu_plays([_write(tmp_path / "a.jsonl", rows)])
    assert p.results == {"counts": [120, 7, 1, 3], "accuracy": pytest.approx(0.955), "max_combo": 140,
                         "ur": 88.5, "ur_source": "tosu"}


def test_old_tosu_recording_has_no_results(tmp_path):
    rows = [_row(500 + s / 1000, s) for s in range(0, 20000, 150)]
    (p,) = read_tosu_plays([_write(tmp_path / "a.jsonl", rows)])
    assert p.results == {}


def test_tosu_key_changes_while_the_play_is_still_going(tmp_path):
    # a play caught mid-way (recorder still appending) must not share a cache key with the finished play
    rows = [_row(500 + s / 1000, s) for s in range(0, 20000, 150)]
    (part,) = read_tosu_plays([_write(tmp_path / "a.jsonl", rows[:100])])
    (full,) = read_tosu_plays([_write(tmp_path / "a.jsonl", rows)])
    assert part.name == full.name and part.key != full.key and full.key.startswith("tosu:a.jsonl@")
