from datetime import datetime, timezone

import numpy as np
import pytest

from conftest import write_osr
from hoveraim.osr import filetime_from_name, read_osr

END = datetime(2026, 12, 17, 13, 22, 11, 438972, tzinfo=timezone.utc)


def test_read_osr_header_and_frames(tmp_path):
    p = write_osr(tmp_path / "a.osr", "0|256|-500|0,16486|256|-500|0,-16507|100|100|0,18|110|100|1,-12345|0|0|99,",
                  end_utc=END, md5="6a4c5d545354e4c3fecabec586a18711", mods=8)
    r = read_osr(p)
    assert r.mode == 0
    assert r.beatmap_md5 == "6a4c5d545354e4c3fecabec586a18711"
    assert r.mods == 8
    assert r.end_utc == END
    assert r.frames.shape == (2, 4)
    np.testing.assert_allclose(r.frames[:, 0], [-21, -3])
    np.testing.assert_allclose(r.frames[1, 1:], [110, 100, 1])
    assert r.song_length_ms == -3


def test_filetime_matches_header_tick(osu_dir):
    rdir = osu_dir / "Data" / "r"
    if not rdir.is_dir():
        pytest.skip("no osu! Data/r on this machine")
    newest = max(rdir.glob("*.osr"), key=lambda p: p.stat().st_mtime)
    assert abs((filetime_from_name(newest) - read_osr(newest).end_utc).total_seconds()) < 1e-6


def test_read_osr_keeps_counts_combo_and_accuracy(tmp_path):
    p = write_osr(tmp_path / "c.osr", "0|256|-500|0,16486|256|-500|0,-16507|100|100|0,-12345|0|0|99,",
                  end_utc=END, counts=(100, 5, 1, 2), max_combo=77)
    r = read_osr(p)
    assert r.counts == (100, 5, 1, 2)
    assert r.max_combo == 77
    assert r.accuracy == pytest.approx((30000 + 500 + 50) / (300 * 108))


def test_accuracy_is_nan_with_no_hits(tmp_path):
    p = write_osr(tmp_path / "z.osr", "0|256|-500|0,16486|256|-500|0,-16507|100|100|0,-12345|0|0|99,",
                  end_utc=END, counts=(0, 0, 0, 0))
    assert np.isnan(read_osr(p).accuracy)
