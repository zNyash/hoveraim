"""Logs whose raw pen is the filter's output (OTD ran the filter before the Logger) are left out, never deleted."""
import json
import os
import time
from datetime import datetime, timezone

import numpy as np
import pytest

from conftest import to_ticks, write_haim
from hoveraim import cli
from hoveraim.analyze import analyze, explain_no_plays, untrusted_notice
from hoveraim.haimlog import FILTER_INPUT, raw_pen_is_the_tablets, read_haim
from hoveraim.playrecord import PlayCache
from hoveraim.progress import collect
from synth import SETTINGS
from test_cli import _osu_dir, _presets

FILTER = "HoverAim.Plugin.HoverAimFilter"
LOGGER = "HoverAim.Plugin.HoverAimLogger"
TABLET = "Wacom CTL-472"
OLD = time.time() - 3600
REASON = "their raw pen is the filter's output, so tuning on them would be wrong."


def _settings(*filters, tablet=TABLET, extra_profiles=()) -> str:
    """OTD settings with these (path, enabled) filters, in this order, on the tablet's profile."""
    d = json.loads(SETTINGS)
    d["Profiles"][0]["Tablet"] = tablet
    d["Profiles"][0]["Filters"] = [{"Path": p, "Enable": on, "Settings": []} for p, on in filters]
    d["Profiles"] += list(extra_profiles)
    return json.dumps(d)


FILTER_FIRST = _settings((FILTER, True), (LOGGER, True))
LOGGER_FIRST = _settings((LOGGER, True), (FILTER, True))


def _read(tmp_path, settings: str, flags: int = 1):
    t0 = to_ticks(datetime(2026, 12, 24, 10, tzinfo=timezone.utc))
    recs = [(t0 + i * 80_000, 100.0, 100.0, 0, flags, 255) for i in range(10)]
    return read_haim(write_haim(tmp_path / "l.haim", recs, header={"OtdSettingsJson": settings}))


@pytest.mark.parametrize("settings, trusted", [
    (FILTER_FIRST, False),
    (LOGGER_FIRST, True),
    (_settings((FILTER, False), (LOGGER, True)), True),
    (_settings((LOGGER, True)), True),
    (_settings((FILTER, True), (LOGGER, True), tablet="Another tablet"), True),
    (_settings((LOGGER, True), extra_profiles=[{"Tablet": "Another tablet", "Filters": [
        {"Path": FILTER, "Enable": True}, {"Path": LOGGER, "Enable": True}]}]), True),
    ("", True),
    ("not json", True),
])
def test_trust_follows_the_filter_order_of_the_tablets_profile(tmp_path, settings, trusted):
    assert raw_pen_is_the_tablets(_read(tmp_path, settings)) is trusted


def test_records_the_filter_logged_as_its_input_are_raw_and_trusted(tmp_path):
    lg = _read(tmp_path, FILTER_FIRST, flags=1 | FILTER_INPUT)
    assert FILTER_INPUT == 16
    assert len(lg.raw) == 10 and len(lg.filtered) == 0
    assert raw_pen_is_the_tablets(lg)


def _contaminated_log(logs, name="2026-12-22_100000.haim", day=22):
    t0 = to_ticks(datetime(2026, 12, day, 10, tzinfo=timezone.utc))
    recs = [(t0 + i * 10_000, 100.0, 100.0, 0, 1, 255) for i in range(3000)]
    p = write_haim(logs / name, recs, header={"OtdSettingsJson": FILTER_FIRST})
    os.utime(p, (OLD, OLD))
    return p


def _make_contaminated(path):
    """The same log, with OTD's settings saying the filter ran first."""
    lg = read_haim(path)
    data = path.read_bytes()
    n = int.from_bytes(data[6:10], "little")
    settings = json.loads(lg.header["OtdSettingsJson"])
    settings["Profiles"][0]["Filters"] = [{"Path": FILTER, "Enable": True}, {"Path": LOGGER, "Enable": True}]
    settings["Profiles"][0]["Tablet"] = lg.header["TabletName"]
    js = json.dumps({**lg.header, "OtdSettingsJson": json.dumps(settings)}).encode()
    path.write_bytes(data[:6] + len(js).to_bytes(4, "little") + js + data[10 + n:])


def test_analyze_leaves_untrusted_logs_out_of_plays_and_says_how_many(tmp_path):
    osu, logs = _osu_dir(tmp_path)
    _make_contaminated(logs / "s.haim")  # the log that holds the play
    _contaminated_log(logs)
    res = analyze(osu, logs, measure=False)
    assert res.plays == []
    assert [p.name for p in res.untrusted_logs] == ["2026-12-22_100000.haim", "s.haim"]
    assert res.hours_logged == 0.0
    assert untrusted_notice(res) == f"Skipped 2 logs recorded before the 0.2.6 plugin fix: {REASON}"


def test_one_untrusted_log_is_told_in_the_singular(tmp_path):
    osu, logs = _osu_dir(tmp_path)
    _contaminated_log(logs)
    res = analyze(osu, logs, measure=False)
    assert len(res.good_plays) == 1
    assert untrusted_notice(res) == ("Skipped 1 log recorded before the 0.2.6 plugin fix: its raw pen is the "
                                     "filter's output, so tuning on it would be wrong.")


def test_untrusted_logs_are_never_marked_unused(tmp_path):
    osu, logs = _osu_dir(tmp_path)
    _contaminated_log(logs)  # holds no play, and is not the newest log
    res = analyze(osu, logs, measure=False)
    assert res.unused_logs == []


def test_no_plays_because_every_log_is_untrusted_says_so(tmp_path):
    osu, logs = _osu_dir(tmp_path)
    _make_contaminated(logs / "s.haim")
    text = explain_no_plays(analyze(osu, logs, measure=False))
    assert f"Why: Skipped 1 log recorded before" in text
    assert text.count("Skipped") == 1


def _report(tmp_path, osu, logs, monkeypatch):
    monkeypatch.setattr("hoveraim.report.write_report", lambda res, out, *a: out)
    return cli.main(["report", "--osu", str(osu), "--logs", str(logs), "--plays", str(tmp_path / "none"),
                     "--out", str(tmp_path / "r.html"), "--threads", "1"])


def test_report_prints_the_notice_once(tmp_path, monkeypatch, capsys):
    osu, logs = _osu_dir(tmp_path)
    _contaminated_log(logs)
    assert _report(tmp_path, osu, logs, monkeypatch) == 0
    assert capsys.readouterr().out.count("recorded before the 0.2.6 plugin fix") == 1


def test_progress_prints_the_notice_once(tmp_path, capsys):
    osu, logs = _osu_dir(tmp_path)
    _contaminated_log(logs)
    assert cli.main(["progress", "--osu", str(osu), "--logs", str(logs), "--plays", str(tmp_path / "none"),
                     "--cache", str(tmp_path / "cache"), "--out", str(tmp_path / "p.html"), "--threads", "1"]) == 0
    assert capsys.readouterr().out.count("recorded before the 0.2.6 plugin fix") == 1


def test_tune_prints_the_notice_once(tmp_path, monkeypatch, capsys):
    from types import SimpleNamespace

    import hoveraim.fit as fit_mod
    osu, logs = _osu_dir(tmp_path)
    _contaminated_log(logs)
    monkeypatch.setattr(fit_mod, "fit_presets", lambda plays, base, **kw: _presets())
    monkeypatch.setattr(fit_mod, "make_evaluator",
                        lambda *a, **kw: SimpleNamespace(close=lambda: None, terminate=lambda: None))
    rc = cli.main(["tune", "--osu", str(osu), "--logs", str(logs), "--plays", str(tmp_path / "none"),
                   "--out", str(tmp_path / "r.html"), "--fits-dir", str(tmp_path / "fits"), "--threads", "1"])
    out = capsys.readouterr().out
    if rc == 1 and "not found" in out:
        pytest.skip("HoverAim.Sim not built")
    assert rc == 0
    assert out.count("recorded before the 0.2.6 plugin fix") == 1


def test_progress_drops_plays_it_had_measured_from_an_untrusted_log(tmp_path):
    osu, logs = _osu_dir(tmp_path)
    cache = PlayCache(tmp_path / "cache")
    assert len(collect(osu, logs, None, cache)) == 1  # measured while the log still looked fine
    _make_contaminated(logs / "s.haim")
    assert collect(osu, logs, None, cache) == []
