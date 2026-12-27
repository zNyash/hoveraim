import copy
from dataclasses import replace

import numpy as np
import pytest
from conftest import synced_master

from hoveraim.haimlog import HaimLog, join_tracks
from hoveraim.mapping import area_from_header, screen_to_osu, tablet_to_screen
from hoveraim.pen import PenTrack, pen_of
from hoveraim.sync import _sample


def _joined():
    log, _, _ = synced_master()
    later = HaimLog(None, log.header, log.raw.copy(), log.filtered.copy())
    later.raw["t"] += log.span[1] - log.span[0] + 30.0
    return join_tracks([log, later])[0]


def _logs():
    log, _, sync = synced_master()
    return [(log, sync), (_joined(), sync)]


def test_fields_equal_todays_expressions():
    for log, _ in _logs():
        pen = pen_of(log)
        am = area_from_header(log.header)
        t = log.raw["t"].astype(float)
        units = np.column_stack([log.raw["x"], log.raw["y"]])
        assert np.array_equal(pen.t, t)
        assert pen.t.dtype == np.float64 and pen.units.dtype == np.float64
        assert np.array_equal(pen.units, units.astype(float))
        assert pen.area == am
        assert np.array_equal(pen.upmm, np.array([am.units_per_mm_x, am.units_per_mm_y]))
        assert np.array_equal(pen.mm, units / np.array([am.units_per_mm_x, am.units_per_mm_y]))
        assert np.array_equal(pen.mm, np.column_stack([log.raw["x"], log.raw["y"]]) / pen.upmm)
        assert np.array_equal(pen.screen, tablet_to_screen(am, units))


def _old_mask(t, w0, w1):
    return (t >= w0) & (t <= w1)


def test_window_indexes_the_same_elements_as_the_old_mask():
    for log, _ in _logs():
        pen = pen_of(log)
        t0, t1 = log.span
        for w0, w1 in [(t0 + 5, t0 + 20), (t0 - 10, t0 + 1), (t1 - 1, t1 + 10), (t0 + 30, t0 + 29), (t0, t1)]:
            for margin in (0.0, 0.5):
                a, b = w0 - margin, w1 + margin
                w = pen.window(a, b)
                assert isinstance(w, slice)
                assert np.array_equal(log.raw[w], log.raw[_old_mask(pen.t, a, b)])
                assert np.array_equal(pen.units[w], pen.units[_old_mask(pen.t, a, b)])


def test_window_on_an_unsorted_log_is_a_mask():
    log, _, _ = synced_master()
    raw = log.raw.copy()
    raw["t"][100], raw["t"][101] = raw["t"][101], raw["t"][100] - 0.5  # out of order
    odd = HaimLog(None, log.header, raw, log.filtered)
    pen = pen_of(odd)
    t0 = float(raw["t"][0])
    for margin in (0.0, 0.3):
        w = pen.window(t0 + 2 - margin, t0 + 9 + margin)
        assert isinstance(w, np.ndarray) and w.dtype == bool
        assert np.array_equal(w, _old_mask(pen.t, t0 + 2 - margin, t0 + 9 + margin))


def test_at_and_osu_at_equal_the_old_cursor_at():
    for log, sync in _logs():
        pen = pen_of(log)
        song = np.linspace(-500.0, 70_000.0, 4000)
        am = area_from_header(log.header)
        t = log.raw["t"].astype(float)
        xy = tablet_to_screen(am, np.column_stack([log.raw["x"], log.raw["y"]]))
        p, ok = _sample(t, xy, sync.wall_of_song(song))
        want = screen_to_osu(sync.pf, p)
        want[~ok] = np.nan
        got = pen.osu_at(sync, song)
        assert np.array_equal(got, want, equal_nan=True)
        p2, ok2 = pen.at(sync.wall_of_song(song))
        assert np.array_equal(p2, p) and np.array_equal(ok2, ok)


def test_song_of_wall_is_bit_equal_to_the_old_expression():
    _, _, sync = synced_master()
    for s in (sync, replace(sync, drift=1.5e-5, speed=1.5, offset_s=-0.0123)):
        t = np.linspace(s.start_wall - 3, s.start_wall + 90, 5000)
        old = (t - s.start_wall - s.offset_s) / (1 + s.drift) * s.speed * 1000.0
        assert np.array_equal(s.song_of_wall(t), old)


def test_pen_track_is_built_once_and_kept():
    log, _, _ = synced_master()
    assert pen_of(log) is pen_of(log)


def test_pen_track_is_rebuilt_for_a_new_raw():
    log, _, _ = synced_master()
    first = pen_of(log)
    other = copy.copy(log)
    assert pen_of(other) is not None
    shifted = copy.copy(log)
    shifted.raw = log.raw.copy()
    shifted.raw["t"] += 7.0
    track = pen_of(shifted)
    assert track is not first and np.array_equal(track.t, log.raw["t"].astype(float) + 7.0)
    assert pen_of(log) is first  # the original is untouched
    swapped = HaimLog(log.path, log.header, log.raw, log.filtered)
    swapped.header = dict(log.header)  # another header object: the area is read again
    assert pen_of(swapped) is not pen_of(log)


def test_pen_arrays_are_read_only():
    log, _, _ = synced_master()
    pen = pen_of(log)
    for a in (pen.t, pen.units, pen.mm, pen.screen):
        with pytest.raises(ValueError):
            a[0] = 0.0
    assert isinstance(pen, PenTrack)


def test_a_header_without_an_area_raises_as_before():
    log, _, _ = synced_master()
    bad = HaimLog(None, {}, log.raw, log.filtered)
    pen = pen_of(bad)
    with pytest.raises((ValueError, KeyError)):
        pen.area
    with pytest.raises((ValueError, KeyError)):
        pen.screen
