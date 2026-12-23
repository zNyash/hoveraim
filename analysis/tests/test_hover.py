import numpy as np

from hoveraim.beatmap import Beatmap, HitObject
from hoveraim.metrics import OFFSETS_MS, hover_profile, movements
from hoveraim.sync import coarse_start, fine_sync
from synth import START, make_play, osu_path

HITS = np.arange(2000, 58000, 400.0)


def _play_with_dips():
    """Pen hovers at 31 but drops to 20 within ±40 ms of every hit."""
    log, rep = make_play()
    song = (log.raw["t"] - START.timestamp() - 0.137) * 1000.0
    near = np.min(np.abs(song[:, None] - HITS[None, :]), axis=1) <= 40
    log.raw["hover"] = np.where(near, 20, 31)
    pts = osu_path(HITS)
    bm = Beatmap([HitObject(t, x, y, "circle") for t, (x, y) in zip(HITS, pts)], 4.0)
    return log, fine_sync(log, rep, coarse_start(rep)), bm


def test_hover_profile_shows_dip_at_hits():
    log, sync, bm = _play_with_dips()
    prof = hover_profile(log, sync, bm)
    rows = np.vstack(list(prof.values()))
    med = np.nanmedian(rows, axis=0)
    i0 = list(OFFSETS_MS).index(0)
    assert med[i0] == 20
    assert med[0] == 31 and med[-1] == 31  # ±150 ms


def test_hover_profile_unknown_hover_is_empty():
    log, sync, bm = _play_with_dips()
    log.raw["hover"] = 255
    assert hover_profile(log, sync, bm) == {}


def test_movements_record_hover_at_hit():
    log, sync, bm = _play_with_dips()
    movs = movements(log, sync, bm)
    assert movs and all(m.hover == 20 for m in movs)


def test_movements_record_the_area_they_were_played_on():
    from hoveraim.mapping import area_from_header
    log, sync, bm = _play_with_dips()
    am = area_from_header(log.header)
    movs = movements(log, sync, bm)
    assert movs and all((m.area_w_mm, m.area_h_mm) == (am.tablet_w_mm, am.tablet_h_mm) for m in movs)


def test_report_has_hover_section(tmp_path):
    from hoveraim.analyze import AnalysisResult, Play
    from hoveraim.report import write_report
    log, sync, bm = _play_with_dips()
    res = AnalysisResult()
    from hoveraim.metrics import hover_profile as hp
    res.hover_profiles = hp(log, sync, bm)
    res.movements = movements(log, sync, bm)
    html = write_report(res, tmp_path / "r.html").read_text()
    assert "Hover distance around notes" in html
    i = html.index("Hover distance around notes")
    assert '<img src="data:image/png;base64,' in html[i:i + 400]
