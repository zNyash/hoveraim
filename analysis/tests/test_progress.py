from datetime import datetime

import numpy as np

import hoveraim.cli as cli
from hoveraim.playrecord import PlayCache, PlayRecord
from hoveraim.progress import (NOT_ENOUGH, by_day, collect, headline, progress_html, same_map, setting_changes)
from test_cli import _osu_dir
from test_playrecord import _map_text

A = {"ShakeSmoothingHz": 6.0, "SpeedRelease": 0.2, "BrakingWeight": 0.0, "StreamSteadiness": 0.0}
B = dict(A, ShakeSmoothingHz=4.0)
NAN = float("nan")


def _rec(key, when, *, stream=8.0, md5="m" * 32, mods=0, setting=A, area=(85.0, 58.0), results=None, **kw):
    r = PlayRecord(key=key, start_utc=when.timestamp(), md5=md5, title="Song", version="Hard", mods=mods,
                   source="replay", failed=False, setting=setting, area_mm=list(area),
                   jump_along_mm_x=0.5, jump_along_mm_y=-0.2, jump_sd_mm_x=1.0, jump_sd_mm_y=1.2,
                   stream_across_sd_osupx=stream, shake_hold_mm=0.02, stop_error_osupx=10.0,
                   stream_gap_ms=100.0, jump_dist_osupx=200.0,
                   results=results if results is not None else
                   {"counts": [100, 2, 0, 1], "accuracy": 0.98, "max_combo": 90, "ur": 90.0,
                    "tap_mean_ms": -5.0, "taps": 100, "ur_source": "replay estimate"})
    for k, v in kw.items():
        setattr(r, k, v)
    return r


D1, D2 = datetime(2026, 12, 23, 15, 0), datetime(2026, 12, 24, 15, 0)


def test_by_day_two_dates_and_nan_left_out():
    relax = {"counts": [50, 0, 0, 0], "accuracy": 1.0, "max_combo": 50, "ur": NAN, "tap_mean_ms": NAN,
             "taps": 0, "ur_source": "replay estimate"}
    recs = [_rec("a", D1, stream=8.0), _rec("b", D1.replace(hour=16), stream=10.0, results=relax),
            _rec("c", D2, stream=NAN, results={})]
    days = by_day(recs)
    assert [d["date"] for d in days] == ["2026-12-23", "2026-12-24"]
    assert days[0]["plays"] == 2
    assert days[0]["stream_across_sd_osupx"] == 9.0
    assert days[0]["ur_replay"] == 90.0  # the relax play's NaN does not drag it to 45 or 0
    assert days[0]["misses"] == 0.5
    assert np.isnan(days[1]["stream_across_sd_osupx"]) and np.isnan(days[1]["accuracy"])
    assert days[0]["stream_gap_ms"] == 100.0 and days[0]["jump_dist_osupx"] == 200.0


def test_setting_changes_ignore_unknown():
    recs = [_rec("0", D1, setting=None), _rec("1", D1.replace(hour=16)), _rec("2", D1.replace(hour=17)),
            _rec("3", D2, setting=None), _rec("4", D2.replace(hour=16), setting=B)]
    ch = setting_changes(recs)
    assert len(ch) == 1
    assert ch[0][0] == recs[4].start_utc and "4.0" in ch[0][1]


def test_area_change_is_a_change():
    recs = [_rec("1", D1), _rec("2", D2, area=(90.0, 60.0))]
    (ch,) = setting_changes(recs)
    assert "90" in ch[1]


def test_same_map_needs_two_dates():
    recs = [_rec("1", D1, stream=9.0), _rec("2", D2, stream=7.0),
            _rec("3", D1, md5="o" * 32), _rec("4", D1.replace(hour=18), md5="o" * 32),
            _rec("5", D2, mods=64)]
    (m,) = same_map(recs)
    assert m["first"].key == "1" and m["latest"].key == "2" and m["days"] == 2


def test_headline():
    assert headline(by_day([_rec("1", D1)])) == [NOT_ENOUGH]
    assert NOT_ENOUGH == "Not enough history yet: play on at least two days."
    lines = headline(by_day([_rec("1", D1, stream=10.0), _rec("2", D2, stream=8.0)]))
    s = next(x for x in lines if x.startswith("Stream spread"))
    assert s == "Stream spread went from 10.0 to 8.0 osu!px (−20%)."


def test_headline_skips_measures_missing_on_one_side():
    lines = headline(by_day([_rec("1", D1, stream=NAN), _rec("2", D2, stream=8.0)]))
    assert not any(x.startswith("Stream spread") for x in lines)


def test_progress_html_sections():
    html = progress_html([_rec("1", D1), _rec("2", D2, setting=B), _rec("3", D2, setting=None)])
    pos = [html.index(h) for h in ("Headline", "Streams per day", "Jumps per day", "Results per day",
                                   "Same map, more than once", "Every play")]
    assert pos == sorted(pos)
    assert "replay estimate" in html and "unknown" in html
    assert '<img src="data:image/png;base64,' in html


def test_progress_html_with_one_day_still_lists_plays():
    html = progress_html([_rec("only-play", D1)])
    assert "Not enough history yet" in html
    assert html.count("Song [Hard]") >= 1 and html.index("Song [Hard]") > html.index("Every play")


def test_collect_uses_the_cache(tmp_path):
    osu, logs = _osu_dir(tmp_path, osu_text=_map_text())
    cache = PlayCache(tmp_path / "cache")
    st = {}
    recs = collect(osu, logs, None, cache, stats=st)
    assert len(recs) == 1 and st["new"] == 1 and st["cached"] == 0
    st = {}
    again = collect(osu, logs, None, cache, stats=st)
    assert st["new"] == 0 and st["cached"] == 1
    assert [r.to_json() for r in again] == [r.to_json() for r in recs]


def test_collect_reads_old_logs_and_tosu_not_double_counted(tmp_path):
    import os
    osu, logs = _osu_dir(tmp_path, osu_text=_map_text(), tosu=True, extra_replays=False)
    (logs / "old").mkdir()
    for f in logs.glob("*.haim"):
        os.rename(f, logs / "old" / f.name)
    cache = PlayCache(tmp_path / "cache")
    assert [r.source for r in collect(osu, logs, tmp_path / "plays", cache)] == ["replay"]
    st = {}
    assert [r.source for r in collect(osu, logs, tmp_path / "plays", cache, stats=st)] == ["replay"]
    assert st["new"] == 0


def test_cli_progress(tmp_path, capsys):
    osu, logs = _osu_dir(tmp_path, osu_text=_map_text())
    out = tmp_path / "p" / "progress.html"
    rc = cli.main(["progress", "--osu", str(osu), "--logs", str(logs), "--plays", str(tmp_path / "none"),
                   "--out", str(out), "--cache", str(tmp_path / "cache")])
    assert rc == 0 and out.is_file()
    printed = capsys.readouterr().out
    assert str(out) in printed and "1 new" in printed and "0 from the cache" in printed
    assert "Not enough history yet" in out.read_text()


def _res(acc, ur=90.0, misses=1):
    return {"counts": [100, 2, 0, misses], "accuracy": acc, "max_combo": 90, "ur": ur, "tap_mean_ms": -5.0,
            "taps": 100, "ur_source": "replay estimate"}


def test_relax_kept_out_of_accuracy_and_ur():
    recs = [_rec("n", D1, results=_res(0.95, 90.0, 4)), _rec("r", D1.replace(hour=16), mods=128,
                                                          results=_res(0.80, NAN, 30)),
            _rec("n2", D2, results=_res(0.97, 80.0, 2)), _rec("r2", D2.replace(hour=16), mods=128 | 8,
                                                          results=_res(0.85, NAN, 20))]
    days = by_day(recs)
    assert days[0]["accuracy"] == 0.95 and days[0]["accuracy_relax"] == 0.80
    assert days[0]["misses"] == 4 and days[0]["ur_replay"] == 90.0
    lines = headline(days)
    assert "Accuracy went from 95.00% to 97.00% (+2.00 points)." in lines
    assert "Accuracy (Relax) went from 80.00% to 85.00% (+5.00 points)." in lines
    html = progress_html(recs)
    assert "Accuracy (Relax)" in html and "Relax plays are kept apart" in html


def test_autopilot_left_out_of_hand_measures():
    recs = [_rec("n", D1, stream=8.0), _rec("ap", D1.replace(hour=16), mods=8192, stream=2.0,
                                          results=_res(0.99))]
    d = by_day(recs)[0]
    assert d["stream_across_sd_osupx"] == 8.0 and d["stream_plays"] == 1
    assert d["accuracy"] == 0.98  # autopilot accuracy is not the player's either


def test_measure_play_autopilot_has_no_hand_measures(tmp_path):
    from hoveraim.playrecord import measure_play
    from test_playrecord import _play
    p, _, _ = _play(tmp_path)
    p.replay.mods = 8192
    r = measure_play(p)
    assert np.isnan(r.stream_across_sd_osupx) and np.isnan(r.jump_sd_mm_x) and np.isnan(r.shake_hold_mm)
    assert r.results["counts"] == [100, 0, 0, 0]


def test_moving_logs_into_old_keeps_the_cache(tmp_path):
    import os
    import shutil
    osu, logs = _osu_dir(tmp_path, osu_text=_map_text(), extra_replays=False)
    cache = PlayCache(tmp_path / "cache")
    st = {}
    collect(osu, logs, None, cache, stats=st)
    assert st["new"] == 1
    (logs / "old").mkdir()
    for f in logs.glob("*.haim"):
        os.rename(f, logs / "old" / f.name)
    st = {}
    assert len(collect(osu, logs, None, cache, stats=st)) == 1
    assert (st["new"], st["cached"]) == (0, 1)
    # a copy (new mtime, same bytes) back into logs/ is still the same log
    for f in (logs / "old").glob("*.haim"):
        shutil.copyfile(f, logs / f.name)
        os.remove(f)
        os.utime(logs / f.name, ns=(1, 1))
    st = {}
    collect(osu, logs, None, cache, stats=st)
    assert (st["new"], st["cached"]) == (0, 1)


def test_collect_does_not_measure_twice(tmp_path, monkeypatch):
    import hoveraim.analyze as an

    calls = []

    def boom(*a, **k):
        calls.append(1)
        raise AssertionError("analyze measured the play too")

    for name in ("shake", "hover_profile", "movements"):
        monkeypatch.setattr(an, name, boom)
    osu, logs = _osu_dir(tmp_path, osu_text=_map_text())
    st = {}
    assert len(collect(osu, logs, None, PlayCache(tmp_path / "cache"), stats=st)) == 1 and st["new"] == 1
    assert calls == []


def _count_and_raise(calls):
    def f(*a, **k):
        calls.append(1)
        raise ValueError("nope")
    return f


def test_sync_failure_is_cached_and_not_retried(tmp_path, monkeypatch):
    import hoveraim.analyze as an
    osu, logs = _osu_dir(tmp_path, osu_text=_map_text(), extra_replays=False)
    cache = PlayCache(tmp_path / "cache")
    calls = []
    monkeypatch.setattr(an, "fine_sync", _count_and_raise(calls))
    st = {}
    assert collect(osu, logs, None, cache, stats=st) == [] and calls == [1]
    assert (st["flagged"], st["skipped"]) == (1, 0)  # counted once, as could not be synced
    st = {}
    assert collect(osu, logs, None, cache, stats=st) == [] and calls == [1]
    assert st["flagged"] == 1 and st["new"] == 0


def test_tosu_sync_failure_is_cached(tmp_path, monkeypatch):
    import hoveraim.analyze as an
    osu, logs = _osu_dir(tmp_path, osu_text=_map_text(), replay=False, tosu=True, extra_replays=False)
    cache = PlayCache(tmp_path / "cache")
    calls = []
    monkeypatch.setattr(an, "fine_sync_objects", _count_and_raise(calls))
    collect(osu, logs, tmp_path / "plays", cache)
    st = {}
    collect(osu, logs, tmp_path / "plays", cache, stats=st)
    assert calls == [1] and st["flagged"] == 1


def test_measuring_failure_is_cached(tmp_path, monkeypatch):
    import hoveraim.progress as pg
    osu, logs = _osu_dir(tmp_path, osu_text=_map_text(), extra_replays=False)
    cache = PlayCache(tmp_path / "cache")
    calls = []
    monkeypatch.setattr(pg, "measure_play", _count_and_raise(calls))
    st = {}
    assert collect(osu, logs, None, cache, stats=st) == [] and any("measuring failed" in n for n in st["notes"])
    st = {}
    collect(osu, logs, None, cache, stats=st)
    assert calls == [1] and st["flagged"] == 1


def _two_replays(tmp_path):
    from datetime import timedelta

    from conftest import filetime_name, frames_text, write_osr
    from synth import make_play
    from test_cli import MD5
    osu, logs = _osu_dir(tmp_path, osu_text=_map_text(), extra_replays=False)
    _, rep = make_play()
    end2 = rep.end_utc - timedelta(milliseconds=500)
    write_osr(osu / "Data" / "r" / filetime_name(MD5, end2), frames_text([tuple(f) for f in rep.frames]),
              end_utc=end2, md5=MD5)
    return osu, logs


def test_collect_measures_new_plays_on_workers(tmp_path, monkeypatch):
    import hoveraim.progress as pr
    osu, logs = _two_replays(tmp_path)
    one = collect(osu, logs, None, PlayCache(tmp_path / "c1"), threads=1)
    seen = []
    real = pr.pmap

    def spy(fn, items, threads):
        seen.append((fn.__name__, len(items), threads))
        return real(fn, items, threads)
    monkeypatch.setattr(pr, "pmap", spy)
    st = {}
    many = collect(osu, logs, None, PlayCache(tmp_path / "c2"), stats=st, threads=2)
    assert len(one) == 2 and st["new"] == 2
    assert [r.to_json() for r in many] == [r.to_json() for r in one]
    assert seen == [("_measure_or_error", 2, 2)]


def test_cli_progress_threads(tmp_path, monkeypatch, capsys):
    import hoveraim.progress as pr
    from hoveraim.parallel import threads_from
    seen = {}
    monkeypatch.setattr(pr, "write_progress", lambda recs, out: out)
    k = dict(new=0, cached=0, flagged=0, skipped=0)
    monkeypatch.setattr(pr, "collect", lambda *a, stats, threads, **kw: (stats.update(k), seen.setdefault("t", threads), [])[2])
    osu = tmp_path / "osu"; osu.mkdir(); (osu / "osu!.db").write_bytes(b"")
    assert cli.main(["progress", "--osu", str(osu), "--threads", "quarter", "--out", str(tmp_path / "p.html"),
                     "--cache", str(tmp_path / "c")]) == 0
    assert seen["t"] == threads_from("quarter")


# --- plays stay in progress after their logs are cleaned ------------------------------------------------------

def _measured(tmp_path, **kw):
    osu, logs = _osu_dir(tmp_path, osu_text=_map_text(), extra_replays=False, **kw)
    cache = PlayCache(tmp_path / "cache")
    first = collect(osu, logs, tmp_path / "plays", cache)
    assert len(first) == 1
    return osu, logs, cache, first


def test_deleted_log_keeps_the_play_with_the_same_numbers(tmp_path):
    osu, logs, cache, first = _measured(tmp_path)
    for f in logs.glob("*.haim"):
        f.unlink()
    st = {}
    again = collect(osu, logs, tmp_path / "plays", cache, stats=st)
    assert [r.to_json() for r in again] == [r.to_json() for r in first]
    assert st["new"] == 0 and st["cached"] == 1


def test_deleted_log_and_replay_keep_the_play(tmp_path):
    osu, logs, cache, first = _measured(tmp_path)
    for f in list(logs.glob("*.haim")) + list((osu / "Data" / "r").glob("*.osr")):
        f.unlink()
    assert [r.to_json() for r in collect(osu, logs, None, cache)] == [r.to_json() for r in first]


def test_deleted_replay_with_log_still_there_keeps_the_play(tmp_path):
    osu, logs, cache, first = _measured(tmp_path)
    for f in (osu / "Data" / "r").glob("*.osr"):
        f.unlink()
    assert [r.to_json() for r in collect(osu, logs, None, cache)] == [r.to_json() for r in first]


def test_deleted_log_of_a_tosu_play_keeps_it(tmp_path):
    osu, logs, cache, first = _measured(tmp_path, replay=False, tosu=True)
    assert first[0].source == "tosu"
    for f in logs.glob("*.haim"):
        f.unlink()
    assert [r.to_json() for r in collect(osu, logs, tmp_path / "plays", cache)] == [r.to_json() for r in first]


def test_log_moved_to_old_appears_once(tmp_path):
    import os
    osu, logs, cache, first = _measured(tmp_path)
    (logs / "old").mkdir()
    for f in logs.glob("*.haim"):
        os.rename(f, logs / "old" / f.name)
    st = {}
    again = collect(osu, logs, None, cache, stats=st)
    assert [r.to_json() for r in again] == [r.to_json() for r in first]
    assert (st["new"], st["cached"]) == (0, 1)


def test_renamed_log_appears_once(tmp_path):
    import os
    osu, logs, cache, first = _measured(tmp_path)
    for f in logs.glob("*.haim"):
        os.rename(f, logs / ("renamed-" + f.name))
    st = {}
    assert len(collect(osu, logs, None, cache, stats=st)) == 1 and st["new"] == 0


def test_flagged_play_with_deleted_log_stays_out(tmp_path, monkeypatch):
    import hoveraim.analyze as an
    osu, logs = _osu_dir(tmp_path, osu_text=_map_text(), extra_replays=False)
    cache = PlayCache(tmp_path / "cache")
    monkeypatch.setattr(an, "fine_sync", _count_and_raise([]))
    assert collect(osu, logs, None, cache) == []
    monkeypatch.undo()
    for f in logs.glob("*.haim"):
        f.unlink()
    st = {}
    assert collect(osu, logs, None, cache, stats=st) == []
    assert st["flagged"] == 1


def test_changed_log_is_measured_again(tmp_path):
    osu, logs, cache, first = _measured(tmp_path)
    for f in logs.glob("*.haim"):
        data = bytearray(f.read_bytes())
        data[-5] ^= 0x01  # a rewritten log, not one that only grew
        f.write_bytes(bytes(data))
    st = {}
    again = collect(osu, logs, None, cache, stats=st)
    assert len(again) == 1 and (st["new"], st["cached"]) == (1, 0)


def test_progress_html_says_history_is_kept():
    assert "kept after its logs are cleaned" in progress_html([_rec("1", D1), _rec("2", D2)])


def test_collect_reads_cache_once(tmp_path, monkeypatch):
    osu, logs = _osu_dir(tmp_path, osu_text=_map_text())
    cache = PlayCache(tmp_path / "cache")
    collect(osu, logs, None, cache)  # fills the cache
    reads = []
    real = PlayCache.all
    monkeypatch.setattr(PlayCache, "all", lambda self: (reads.append(1), real(self))[1])
    again = collect(osu, logs, None, cache)
    assert len(again) == 1 and len(reads) == 1
    cache2 = PlayCache(tmp_path / "cache2")  # a first run, with new plays to add: still one read
    reads.clear()
    assert len(collect(osu, logs, None, cache2)) == 1 and len(reads) == 1
