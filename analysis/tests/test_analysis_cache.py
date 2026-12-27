"""The per-play analysis cache: plays read once, the same numbers with and without it."""
import os

import pytest

import hoveraim
import hoveraim.analyze as an
from hoveraim.analysis_cache import AnalysisCache, play_cache_key
from test_cli import _osu_dir


def _count(monkeypatch):
    seen = {"sync": 0, "measure": 0, "tosu": 0}
    real_sync, real_measure, real_tosu = an._sync_replay, an._measure, an.fine_sync_objects

    def sync(job):
        seen["sync"] += 1
        return real_sync(job)

    def measure(p):
        seen["measure"] += 1
        return real_measure(p)

    def tosu(*a, **k):
        seen["tosu"] += 1
        return real_tosu(*a, **k)
    monkeypatch.setattr(an, "_sync_replay", sync)
    monkeypatch.setattr(an, "_measure", measure)
    monkeypatch.setattr(an, "fine_sync_objects", tosu)
    return seen


def _same(a, b):
    assert [(p.name, p.sync) for p in a.plays] == [(p.name, p.sync) for p in b.plays]
    assert a.skipped == b.skipped and repr(a.shake) == repr(b.shake)
    assert repr(a.ideal_area) == repr(b.ideal_area)
    assert repr([m.__dict__ for m in a.movements]) == repr([m.__dict__ for m in b.movements])  # NaN-safe
    assert sorted(a.hover_profiles) == sorted(b.hover_profiles)
    for k in a.hover_profiles:
        assert repr(a.hover_profiles[k].tolist()) == repr(b.hover_profiles[k].tolist())


def test_second_run_reads_every_play_from_the_cache_and_gives_the_same_numbers(tmp_path, monkeypatch):
    osu, logs = _osu_dir(tmp_path, tosu=True, tosu_end_ms=25000)
    plain = an.analyze(osu, logs, tmp_path / "plays")
    seen = _count(monkeypatch)
    cache = AnalysisCache(tmp_path / "cache")
    first = an.analyze(osu, logs, tmp_path / "plays", cache=cache)
    assert seen["sync"] == 1 and seen["measure"] >= 1
    measured = seen["measure"]
    seen.update(sync=0, measure=0, tosu=0)
    second = an.analyze(osu, logs, tmp_path / "plays", cache=AnalysisCache(tmp_path / "cache"))
    assert seen == {"sync": 0, "measure": 0, "tosu": 0}
    assert measured == len(plain.good_plays)
    _same(plain, first)
    _same(plain, second)


def _second_play(osu, logs, hours=2):
    """Another play of the map, `hours` later, on its own log."""
    from datetime import timedelta

    from conftest import filetime_name, frames_text, write_haim, write_osr
    from hoveraim.haimlog import UNIX_EPOCH_TICKS
    from synth import make_play
    from test_cli import MD5
    log, rep = make_play()
    shift = hours * 3600
    recs = [(int(round((t + shift) * 1e7)) + UNIX_EPOCH_TICKS, x, y, 0, 1, 255)
            for t, x, y in zip(log.raw["t"], log.raw["x"], log.raw["y"])]
    write_haim(logs / "t.haim", recs, header=log.header)
    end = rep.end_utc + timedelta(seconds=shift)
    write_osr(osu / "Data" / "r" / filetime_name(MD5, end), frames_text([tuple(f) for f in rep.frames]),
              end_utc=end, md5=MD5)


def test_a_changed_log_reads_only_its_play_again(tmp_path, monkeypatch):
    osu, logs = _osu_dir(tmp_path)
    _second_play(osu, logs)
    cache = AnalysisCache(tmp_path / "cache")
    assert len(an.analyze(osu, logs, cache=cache).good_plays) == 2
    seen = _count(monkeypatch)
    log = logs / "t.haim"
    st = log.stat()
    os.utime(log, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))  # still being written: newer mtime
    res = an.analyze(osu, logs, cache=cache)
    assert len(res.good_plays) == 2
    assert seen["sync"] == 1 and seen["measure"] == 1  # only the play on t.haim
    seen.update(sync=0, measure=0)
    an.analyze(osu, logs, cache=cache)
    assert seen["sync"] == 0 and seen["measure"] == 0


def test_key_changes_with_any_input():
    class R:  # a stand-in tosu record
        key = "tosu:x"
    base = play_cache_key(R(), [], "m" * 32, "1.0")
    assert play_cache_key(R(), [], "m" * 32, "1.0") == base
    assert play_cache_key(R(), [], "n" * 32, "1.0") != base
    assert play_cache_key(R(), [], "m" * 32, "1.1") != base
    assert play_cache_key(R(), [], "m" * 32, "1.0", extra=(1,)) != base


def test_a_log_growing_changes_the_key(tmp_path):
    rp, lp = tmp_path / "a.osr", tmp_path / "a.haim"
    rp.write_bytes(b"r")
    lp.write_bytes(b"x")
    k1 = play_cache_key(rp, [lp], "m", "1")
    lp.write_bytes(b"xy")
    assert play_cache_key(rp, [lp], "m", "1") != k1


def test_a_new_tool_version_reads_every_play_again(tmp_path, monkeypatch):
    osu, logs = _osu_dir(tmp_path)
    cache = AnalysisCache(tmp_path / "cache")
    an.analyze(osu, logs, cache=cache)
    seen = _count(monkeypatch)
    monkeypatch.setattr(hoveraim, "__version__", "99.0.0")
    an.analyze(osu, logs, cache=cache)
    assert seen["sync"] == 1 and seen["measure"] == 1


def test_a_broken_cache_file_is_ignored_and_written_again(tmp_path, monkeypatch):
    osu, logs = _osu_dir(tmp_path)
    folder = tmp_path / "cache"
    plain = an.analyze(osu, logs)
    an.analyze(osu, logs, cache=AnalysisCache(folder))
    files = list(folder.glob("*.pkl"))
    assert files
    for f in files:
        f.write_bytes(b"not a pickle at all")
    seen = _count(monkeypatch)
    again = an.analyze(osu, logs, cache=AnalysisCache(folder))
    assert seen["sync"] == 1 and seen["measure"] == 1
    _same(plain, again)
    seen.update(sync=0, measure=0)
    an.analyze(osu, logs, cache=AnalysisCache(folder))
    assert seen["sync"] == 0 and seen["measure"] == 0


def test_a_cache_entry_for_another_key_is_not_used(tmp_path):
    c = AnalysisCache(tmp_path)
    c.put("a", {"x": 1})
    assert c.get("a") == {"x": 1} and c.get("b") is None
    p = next(tmp_path.glob("*.pkl"))
    p.rename(c._path("b"))  # a file under the wrong name: its stored key doesn't match
    assert c.get("b") is None


def test_write_only_cache_reads_nothing_but_still_saves(tmp_path, monkeypatch):
    osu, logs = _osu_dir(tmp_path)
    an.analyze(osu, logs, cache=AnalysisCache(tmp_path / "cache"))
    seen = _count(monkeypatch)
    an.analyze(osu, logs, cache=AnalysisCache(tmp_path / "cache", read=False))
    assert seen["sync"] == 1 and seen["measure"] == 1
    seen.update(sync=0, measure=0)
    an.analyze(osu, logs, cache=AnalysisCache(tmp_path / "cache"))
    assert seen["sync"] == 0 and seen["measure"] == 0


def test_sync_only_run_then_measured_run(tmp_path, monkeypatch):
    osu, logs = _osu_dir(tmp_path)
    cache = AnalysisCache(tmp_path / "cache")
    an.analyze(osu, logs, cache=cache, measure=False)
    seen = _count(monkeypatch)
    res = an.analyze(osu, logs, cache=cache)
    assert seen["sync"] == 0 and seen["measure"] == 1 and res.movements


def test_tosu_plays_come_from_the_cache_too(tmp_path, monkeypatch):
    osu, logs = _osu_dir(tmp_path, replay=False, tosu=True, extra_replays=False)
    plain = an.analyze(osu, logs, tmp_path / "plays")
    seen = _count(monkeypatch)
    an.analyze(osu, logs, tmp_path / "plays", cache=AnalysisCache(tmp_path / "cache"))
    assert seen["tosu"] == 1
    seen.update(tosu=0, measure=0)
    again = an.analyze(osu, logs, tmp_path / "plays", cache=AnalysisCache(tmp_path / "cache"))
    assert seen["tosu"] == 0 and seen["measure"] == 0
    assert [p.source for p in again.good_plays] == ["tosu"]
    _same(plain, again)


def test_report_command_uses_the_cache_folder(tmp_path, monkeypatch, capsys):
    import hoveraim.cli as cli
    osu, logs = _osu_dir(tmp_path)
    args = ["report", "--osu", str(osu), "--logs", str(logs), "--plays", str(tmp_path / "none"),
            "--out", str(tmp_path / "r.html"), "--threads", "1"]
    assert cli.main(args) == 0
    assert list((cli.DATA / "cache" / "analysis").glob("*.pkl"))
    first = (tmp_path / "r.html").read_text()
    seen = _count(monkeypatch)
    assert cli.main(args) == 0
    assert seen["sync"] == 0 and seen["measure"] == 0
    assert (tmp_path / "r.html").read_text() == first


def test_changed_code_reads_every_play_again(tmp_path, monkeypatch):
    import hoveraim.analysis_cache as ac
    osu, logs = _osu_dir(tmp_path)
    cache = AnalysisCache(tmp_path / "cache")
    an.analyze(osu, logs, cache=cache)
    seen = _count(monkeypatch)
    monkeypatch.setattr(ac, "_source_hash", lambda: "some other code")
    an.analyze(osu, logs, cache=cache)
    assert seen["sync"] == 1 and seen["measure"] == 1


def test_code_version_has_the_version_the_schema_and_the_sources(monkeypatch):
    import hoveraim.analysis_cache as ac
    v = ac.code_version()
    assert hoveraim.__version__ in v and f"schema{ac.CACHE_SCHEMA}" in v and ac._source_hash() in v
    assert len(ac._source_hash()) >= 16
    monkeypatch.setattr(ac, "CACHE_SCHEMA", ac.CACHE_SCHEMA + 1)
    assert ac.code_version() != v


def test_a_failed_write_leaves_nothing_behind(tmp_path):
    c = AnalysisCache(tmp_path)
    c.put("a", lambda: None)  # can't be pickled
    assert list(tmp_path.iterdir()) == [] and c.get("a") is None


def test_transient_sync_errors_are_not_cached(tmp_path, monkeypatch):
    osu, logs = _osu_dir(tmp_path)
    real = an.fine_sync

    def busy(*a, **k):
        raise OSError("disk busy")
    monkeypatch.setattr(an, "fine_sync", busy)
    cache = AnalysisCache(tmp_path / "cache")
    assert an.analyze(osu, logs, cache=cache).good_plays == []
    monkeypatch.setattr(an, "fine_sync", real)
    assert len(an.analyze(osu, logs, cache=cache).good_plays) == 1


def test_data_sync_failures_are_cached(tmp_path, monkeypatch):
    osu, logs = _osu_dir(tmp_path)
    calls = []

    def no_match(*a, **k):
        calls.append(1)
        raise ValueError("no match")
    monkeypatch.setattr(an, "fine_sync", no_match)
    cache = AnalysisCache(tmp_path / "cache")
    an.analyze(osu, logs, cache=cache)
    an.analyze(osu, logs, cache=cache)
    assert len(calls) == 1


def test_measuring_errors_are_never_cached(tmp_path, monkeypatch):
    osu, logs = _osu_dir(tmp_path)
    real = an.movements

    def boom(*a, **k):
        raise RuntimeError("out of memory, maybe")
    monkeypatch.setattr(an, "movements", boom)
    cache = AnalysisCache(tmp_path / "cache")
    assert len(an.analyze(osu, logs, cache=cache).movements) == 0
    monkeypatch.setattr(an, "movements", real)
    seen = _count(monkeypatch)
    assert an.analyze(osu, logs, cache=cache).movements
    assert seen["measure"] == 1 and seen["sync"] == 0


def test_old_entries_are_pruned_and_used_ones_kept(tmp_path):
    import time
    osu, logs = _osu_dir(tmp_path)
    folder = tmp_path / "cache"
    an.analyze(osu, logs, cache=AnalysisCache(folder))
    used = list(folder.glob("*.pkl"))
    old = folder / ("0" * 32 + ".pkl")
    old.write_bytes(b"x")
    long_ago = time.time() - 40 * 86400
    for f in [old, *used]:
        os.utime(f, (long_ago, long_ago))
    an.analyze(osu, logs, cache=AnalysisCache(folder))
    assert not old.exists()
    assert all(f.exists() and f.stat().st_mtime > long_ago + 86400 for f in used)  # touched on use


def test_schema_1_entries_miss(tmp_path, monkeypatch):
    from hoveraim import analysis_cache
    osu, logs = _osu_dir(tmp_path)
    cache = AnalysisCache(tmp_path / "cache")
    monkeypatch.setattr(analysis_cache, "CACHE_SCHEMA", 1)
    an.analyze(osu, logs, cache=cache)  # stored under the schema-1 keys
    monkeypatch.setattr(analysis_cache, "CACHE_SCHEMA", 2)
    seen = _count(monkeypatch)
    again = an.analyze(osu, logs, cache=AnalysisCache(tmp_path / "cache"))
    assert seen["sync"] == 1 and seen["measure"] >= 1  # not used: the play is read again
    _same(an.analyze(osu, logs), again)


def test_an_entry_holding_a_list_of_movements_is_measured_again(tmp_path, monkeypatch):
    import pickle
    osu, logs = _osu_dir(tmp_path)
    cache_dir = tmp_path / "cache"
    an.analyze(osu, logs, cache=AnalysisCache(cache_dir))
    changed = 0
    for f in cache_dir.glob("*.pkl"):
        d = pickle.loads(f.read_bytes())
        if isinstance(d["value"], dict) and "measured" in d["value"]:
            movs, sh, prof = d["value"]["measured"]
            d["value"]["measured"] = (list(movs), sh, prof)  # the old layout under a current key
            f.write_bytes(pickle.dumps(d))
            changed += 1
    assert changed
    seen = _count(monkeypatch)
    again = an.analyze(osu, logs, cache=AnalysisCache(cache_dir))
    assert seen["measure"] >= 1 and seen["sync"] == 0
    _same(an.analyze(osu, logs), again)


def test_save_closes_its_temp_file_when_opening_it_fails(tmp_path, monkeypatch):
    import tempfile
    from hoveraim import analysis_cache
    fds = []
    real = tempfile.mkstemp
    monkeypatch.setattr(analysis_cache.tempfile, "mkstemp", lambda *a, **k: (fds.append(real(*a, **k)), fds[-1])[1])
    monkeypatch.setattr(analysis_cache.os, "fdopen", lambda *a, **k: (_ for _ in ()).throw(OSError("no handles")))
    cache = AnalysisCache(tmp_path / "cache")
    cache.put("k", {"sync": "x"})  # silent, as always: a failed save only costs speed
    (fd, _), = fds
    with pytest.raises(OSError):
        os.close(fd)
    assert [f for f in (tmp_path / "cache").iterdir() if f.suffix == ".tmp"] == []
    assert cache.get("k") is None
