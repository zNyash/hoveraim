from datetime import datetime, timezone

import numpy as np

from conftest import to_ticks, write_haim
from hoveraim.haimlog import read_haim

T0 = datetime(2026, 12, 23, 12, 0, 0, tzinfo=timezone.utc)


def _recs():
    t = to_ticks(T0)
    return [
        (t, 100.0, 200.0, 0, 1, 255),
        (t + 75_000, 101.0, 201.0, 0, 1, 255),
        (t + 80_000, 50.0, 60.0, 0, 128, 255),
    ]


def test_read_haim_splits_filtered(tmp_path):
    log = read_haim(write_haim(tmp_path / "a.haim", _recs()))
    assert len(log.raw) == 2
    assert len(log.filtered) == 1
    assert log.header["TabletName"] == "Wacom CTL-472"
    np.testing.assert_allclose(log.raw["t"][0], T0.timestamp())
    np.testing.assert_allclose(log.raw["t"][1] - log.raw["t"][0], 0.0075, atol=1e-6)
    assert log.filtered["x"][0] == 50.0


def test_read_haim_ignores_truncated_tail(tmp_path):
    log = read_haim(write_haim(tmp_path / "a.haim", _recs(), tail=b"\x01" * 7))
    assert len(log.raw) + len(log.filtered) == 3
