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
    assert 'id="pen"' in html and "How close to the tablet do you hold the pen?" in html
    assert "Your tablet does not report pen height." not in html


def _five_plays(tmp_path, monkeypatch, n=5):
    """analyze() over n copies of one play, each measured with its own made-up hover rows. Returns the result and
    the rows each play gave."""
    import copy

    import hoveraim.analyze as an
    from test_cli import _osu_dir
    osu, logs = _osu_dir(tmp_path)
    plays = an.analyze(osu, logs, tmp_path / "plays", measure=False).good_plays
    assert plays
    copies = [copy.copy(plays[0]) for _ in range(n)]
    monkeypatch.setattr(an.AnalysisResult, "good_plays", property(lambda self: copies))
    real = an._measure(plays[0])
    rng = np.random.default_rng(3)
    given = []

    def measure(p):
        prof = {"circle": rng.normal(size=(2 + len(given), 4))}
        if len(given) % 2 == 0:
            prof["stream"] = rng.normal(size=(3, 4))
        given.append(prof)
        return real[0], real[1], prof
    monkeypatch.setattr(an, "_measure", measure)
    return an.analyze(osu, logs, tmp_path / "plays"), given


def test_hover_profiles_same_as_incremental(tmp_path, monkeypatch):
    res, given = _five_plays(tmp_path, monkeypatch)
    old = {}
    for prof in given:  # the old code: stack play by play
        for k, rows in prof.items():
            prev = old.get(k)
            old[k] = rows if prev is None else np.vstack([prev, rows])
    assert len(given) == 5 and sorted(res.hover_profiles) == sorted(old)
    for k in old:
        assert np.array_equal(res.hover_profiles[k], old[k])


def test_hover_profile_collection_linear(tmp_path, monkeypatch):
    calls = []
    real = np.vstack

    def counting(tup):
        if all(getattr(a, "ndim", 0) == 2 and a.shape[1] == 4 for a in tup):  # the made-up rows only
            calls.append(len(tup))
        return real(tup)
    monkeypatch.setattr(np, "vstack", counting)
    res, given = _five_plays(tmp_path, monkeypatch, n=50)
    assert len(given) == 50 and set(res.hover_profiles) == {"circle", "stream"}
    assert len(calls) == 2  # once per key, not once per play
