"""The fast implementations give the same numbers as the slow ones they replaced (copies in _reference.py)."""
import numpy as np
import pytest

import _reference as ref
from hoveraim import metrics, sync as sync_mod, tosu
from hoveraim.beatmap import Beatmap, HitObject
from hoveraim.sync import coarse_start, fine_sync
from synth import START, make_play, osu_path


def _times():
    """Streams (100 ms apart, close together), isolated circles (400 ms) and a few sliders."""
    out, t = [], 2000.0
    while t < 56000:
        out += [t + 100 * k for k in range(6)]
        t += 600 + 400
        out.append(t)
        t += 450
    return np.array(out)


def _noisy_play(seed=1):
    rng = np.random.default_rng(seed)
    log, rep = make_play(gaps=[(20000, 20400), (41000, 41100)])
    log.raw["x"] += rng.normal(0, 3, len(log.raw)).astype(np.float32)
    log.raw["y"] += rng.normal(0, 3, len(log.raw)).astype(np.float32)
    log.raw["hover"] = rng.integers(10, 40, len(log.raw))
    log.raw["hover"][::17] = 255
    times = _times()
    pts = osu_path(times)
    kinds = ["slider" if i % 11 == 5 else "circle" for i in range(len(times))]
    bm = Beatmap([HitObject(float(t), float(x), float(y), k) for t, (x, y), k in zip(times, pts, kinds)], 4.0)
    return log, rep, bm, fine_sync(log, rep, coarse_start(rep))


def _same(a, b):
    np.testing.assert_array_equal(np.asarray(a), np.asarray(b))


def test_sample_matches_reference():
    log, rep, bm, s = _noisy_play()
    t, xy = sync_mod.pen_track(log)
    for q in (s.wall_of_song(rep.frames[:, 0]), s.wall_of_song(rep.frames[:200, 0]) + 0.31,
              np.array([t[0] - 5, t[0], t[-1], t[-1] + 3]), np.array([t[0] - 5, t[0] - 1]), np.array([t[-1] + 1.0]),
              s.wall_of_song(rep.frames[::-1, 0])):
        p1, ok1 = sync_mod._sample(t, xy, q)
        p0, ok0 = ref._sample(t, xy, q)
        _same(p1, p0)
        _same(ok1, ok0)


def test_hover_matches_reference():
    log, rep, bm, s = _noisy_play()
    q = s.wall_of_song(np.arange(-3000, 70000, 7.3))
    _same(metrics.hover_at(log, q), ref.hover_at(log, q))
    fast, slow = metrics.hover_profile(log, s, bm), ref.hover_profile(log, s, bm)
    assert fast.keys() == slow.keys() and fast
    for k in fast:
        _same(fast[k], slow[k])


def test_hold_stream_masks_match_reference():
    log, rep, bm, s = _noisy_play()
    t = log.raw["t"].astype(float)
    for tt in (t, t[::3], np.arange(t[0], t[-1], 0.001)):
        h1, s1 = metrics.hold_stream_masks(tt, s, bm)
        h0, s0 = ref.hold_stream_masks(tt, s, bm)
        assert h0.any() and s0.any()
        _same(h1, h0)
        _same(s1, s0)
    shuffled = np.random.default_rng(0).permutation(t)  # unsorted times still work
    _same(metrics.hold_stream_masks(shuffled, s, bm)[0], ref.hold_stream_masks(shuffled, s, bm)[0])


def test_shake_matches_reference():
    log, rep, bm, s = _noisy_play()
    fast, slow = metrics.shake(log, s, bm), ref.shake(log, s, bm)
    assert fast["by_hover"] and fast.keys() == slow.keys()
    assert fast["hold"] == slow["hold"] and fast["stream"] == slow["stream"]
    assert fast["by_hover"] == slow["by_hover"]


def test_fine_sync_objects_matches_reference():
    log, rep, bm, _ = _noisy_play()
    rough = tosu.tosu_sync(START.timestamp() + 0.137 - 0.080, 1.0)
    fast = tosu.fine_sync_objects(log, bm, rough, (0, 58000))
    slow = ref.fine_sync_objects(log, bm, rough, (0, 58000))
    assert fast == slow
    assert fast.ok


def test_fine_sync_matches_reference(monkeypatch):
    log, rep, bm, fast = _noisy_play()
    monkeypatch.setattr(sync_mod, "_sample", ref._sample)
    slow = fine_sync(log, rep, coarse_start(rep))
    assert fast == slow
    assert fast.ok
