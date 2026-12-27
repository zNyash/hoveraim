from datetime import datetime, timedelta, timezone

from _test_only import match_plays
from conftest import frames_text, to_ticks, write_haim, write_osr
from hoveraim.beatmap import MOD_DT
from hoveraim.osr import Replay
from hoveraim.sync import coarse_start, fine_sync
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


def _with_filtered(log, screen_px: bool):
    """The filter's output logged alongside the raw pen: in tablet units, or (the pre-fix bug) already in screen px."""
    from hoveraim.haimlog import OUT_DTYPE
    from hoveraim.mapping import area_from_header, tablet_to_screen
    f = np.zeros(len(log.raw), OUT_DTYPE)
    f["t"] = log.raw["t"] + 0.0005
    xy = np.column_stack([log.raw["x"], log.raw["y"]])
    if screen_px:
        xy = tablet_to_screen(area_from_header(log.header), xy)
    f["x"], f["y"], f["flags"] = xy[:, 0], xy[:, 1], 128
    log.filtered = f
    return log


def test_pen_track_reads_filtered_output_logged_in_screen_pixels():
    from hoveraim.sync import pen_track
    log, _ = make_play()
    _, want = pen_track(log)
    _, got = pen_track(_with_filtered(log, screen_px=True))
    assert np.allclose(got, want, atol=0.01)


def test_pen_track_reads_filtered_output_logged_in_tablet_units():
    from hoveraim.sync import pen_track
    log, _ = make_play()
    _, want = pen_track(log)
    _, got = pen_track(_with_filtered(log, screen_px=False))
    assert np.allclose(got, want, atol=0.01)


def test_pen_track_reads_a_track_that_mixes_both_logging_styles():
    # Logs joined across the plugin fix: first half logged in screen px, second half in tablet units.
    from hoveraim.sync import pen_track
    from hoveraim.mapping import area_from_header, tablet_to_screen
    log, _ = make_play()
    _, want = pen_track(log)
    log = _with_filtered(log, screen_px=False)
    half = len(log.filtered) // 2
    am = area_from_header(log.header)
    px = tablet_to_screen(am, np.column_stack([log.filtered["x"][:half], log.filtered["y"][:half]]))
    log.filtered["x"][:half], log.filtered["y"][:half] = px[:, 0], px[:, 1]
    _, got = pen_track(log)
    assert np.allclose(got, want, atol=0.01)


# --- other resolutions: the playfield is fitted, starting from osu!'s config ----------------------------------

import pytest  # noqa: E402

from hoveraim.mapping import Playfield, area_from_header, playfield_for, playfield_guess, OsuResolution  # noqa: E402
from hoveraim.sync import scale_range  # noqa: E402

CASES = {
    # name: (true playfield, OTD display area (w, h, cx, cy), resolution in osu!'s cfg)
    "1366x768": (playfield_for(1366, 768), (1366, 768, 683, 384), (1366, 768, True)),
    "2560x1440": (playfield_for(2560, 1440), (2560, 1440, 1280, 720), (2560, 1440, True)),
    # windowed 1280x720 at (100, 50) on a second monitor that starts at x=1920; the area covers that monitor
    "windowed 1280x720 on monitor 2": (playfield_for(1280, 720, (2020, 50)), (1920, 1080, 2880, 540),
                                       (1280, 720, False)),
    "fullscreen 1920x1080 on monitor 2": (playfield_for(1920, 1080, (1920, 0)), (1920, 1080, 2880, 540),
                                          (1920, 1080, True)),
}


@pytest.mark.parametrize("name", list(CASES))
def test_sync_fits_playfield_at_other_resolutions(name):
    true, display, (w, h, full) = CASES[name]
    log, rep = make_play(offset_s=0.137, pf=true, display=display)
    guess = playfield_guess(OsuResolution(w, h, full, None), area_from_header(log.header))
    s = fine_sync(log, rep, coarse_start(rep), guess, scale_range(guess, True))
    assert s.ok, s.reason
    assert abs(s.offset_s - 0.137) <= 0.002
    assert s.pf.scale == pytest.approx(true.scale, rel=0.005)
    assert s.pf.x0 == pytest.approx(true.x0, abs=1.5) and s.pf.y0 == pytest.approx(true.y0, abs=1.5)


def test_sync_without_config_fits_from_the_1080p_default():
    true = playfield_for(1366, 768)
    log, rep = make_play(offset_s=0.137, pf=true, display=(1366, 768, 683, 384))
    s = fine_sync(log, rep, coarse_start(rep), Playfield(), scale_range(Playfield(), False))
    assert s.ok and abs(s.offset_s - 0.137) <= 0.002
    assert s.pf.scale == pytest.approx(1.6, rel=0.005)


def test_old_behaviour_failed_at_1366x768():
    # Root cause of "No synced plays yet": a fixed 1920x1080 playfield cannot line up a 1366x768 player's pen.
    true = playfield_for(1366, 768)
    log, rep = make_play(offset_s=0.137, pf=true, display=(1366, 768, 683, 384))
    s = fine_sync(log, rep, coarse_start(rep), Playfield(), (2.25, 2.25))
    assert not s.ok and "line up" in s.reason


def test_fit_scale_is_bounded_so_a_bad_match_cannot_fake_a_good_residual():
    # The config says 1920x1080 but the pen moved on a 1280x720 playfield: outside +-30%, so it is refused.
    true = playfield_for(1280, 720)
    log, rep = make_play(offset_s=0.137, pf=true, display=(1280, 720, 640, 360))
    guess = Playfield()
    s = fine_sync(log, rep, coarse_start(rep), guess, scale_range(guess, True))
    assert s.pf.scale == pytest.approx(2.25 * 0.7)
    assert not s.ok


def test_1080p_playfield_matches_the_old_constant():
    assert playfield_for(1920, 1080) == Playfield()


# ---- the coarse-to-fine offset scan gives the offset the full 801-step scan gave ----------------------------------

import _reference as ref  # noqa: E402
import hoveraim.sync as sync_mod  # noqa: E402


def _both(monkeypatch, log, rep, *args):
    """(new scan, the old full scan) for the same play."""
    new = fine_sync(log, rep, coarse_start(rep), *args)
    with monkeypatch.context() as m:  # undoes only this patch, not the conftest safety patches
        m.setattr(sync_mod, "find_playfield", ref.find_playfield)
        old = fine_sync(log, rep, coarse_start(rep), *args)
    return new, old


def _same_sync(new, old):
    assert new.ok == old.ok
    assert new.offset_s == pytest.approx(old.offset_s, rel=0, abs=1e-9)
    assert new.drift == pytest.approx(old.drift, rel=0, abs=1e-9)
    assert new.residual_osupx == pytest.approx(old.residual_osupx, rel=0, abs=1e-9)
    assert (new.pf.scale, new.pf.x0, new.pf.y0) == pytest.approx((old.pf.scale, old.pf.x0, old.pf.y0), rel=0, abs=1e-9)


@pytest.mark.parametrize("offset", [0.137, -1.2, 1.7])
def test_coarse_to_fine_gives_the_same_offset(monkeypatch, offset):
    log, rep = make_play(offset_s=offset)
    new, old = _both(monkeypatch, log, rep)
    assert abs(new.offset_s - offset) <= 0.002
    _same_sync(new, old)


def test_coarse_to_fine_same_offset_with_gaps(monkeypatch):
    log, rep = make_play(offset_s=0.137, gaps=[(10_000, 10_200), (25_000, 25_200), (40_000, 40_200)])
    new, old = _both(monkeypatch, log, rep)
    _same_sync(new, old)


def test_coarse_to_fine_same_offset_on_another_playfield(monkeypatch):
    true = playfield_for(1366, 768)
    log, rep = make_play(offset_s=-0.4, pf=true, display=(1366, 768, 683, 384))
    guess = playfield_guess(OsuResolution(1366, 768, True, None), area_from_header(log.header))
    new, old = _both(monkeypatch, log, rep, guess, scale_range(guess, True))
    assert new.ok
    _same_sync(new, old)


def test_coarse_to_fine_same_offset_on_a_short_play(monkeypatch):
    log, rep = make_play(offset_s=0.3, length_ms=9_000)  # few frames: no thinning of them
    new, old = _both(monkeypatch, log, rep)
    _same_sync(new, old)


@pytest.mark.parametrize("period, wobble", [(0.6, 0.02), (0.6, 0.1), (0.9, 0.02), (1.2, 0.1), (1.5, 0.02)])
def test_coarse_to_fine_on_a_looping_stream_map(monkeypatch, period, wobble):
    """The same loop all the way through: the offsets a loop apart fit almost as well as the right one, so the
    coarse scan has near-tied peaks and has to keep several. A loop every 0.6 s with a 2% wobble makes seven
    peaks within +-2 s, more than three kept candidates sort out."""
    import synth

    def loop(song_ms):
        s = np.asarray(song_ms) / 1000.0
        a = 2 * np.pi * s / period
        k = 1.0 + wobble * np.sin(0.7 * s)  # the loops differ a little, so one offset is the best
        return np.stack([256 + 180 * k * np.sin(a), 192 + 140 * np.sin(2 * a + 0.3)], axis=-1)
    monkeypatch.setattr(synth, "osu_path", loop)
    log, rep = make_play(offset_s=0.137)
    new, old = _both(monkeypatch, log, rep)
    _same_sync(new, old)


def test_coarse_to_fine_does_a_fraction_of_the_work(monkeypatch):
    log, rep = make_play(offset_s=0.137)
    calls = []
    real = sync_mod._free_residual
    monkeypatch.setattr(sync_mod, "_free_residual", lambda *a, **k: (calls.append(len(a[2])), real(*a, **k))[1])
    fine_sync(log, rep, coarse_start(rep))
    # 25 ms steps over +-2 s, then 13 steps around each kept candidate
    assert len(calls) <= 161 + sync_mod.COARSE_KEEP * 13
    assert sum(calls) < 0.25 * 801 * len(rep.frames)
