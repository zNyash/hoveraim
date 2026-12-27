import os

import numpy as np
import pytest

import hoveraim.analyze as analyze_mod
import hoveraim.playrecord as pr
from hoveraim.analyze import analyze
from hoveraim.playrecord import PlayCache, PlayRecord, measure_play, play_key, play_sources
from synth import osu_path
from test_cli import _osu_dir

SETTING = {"ShakeSmoothingHz": 6.0, "SpeedRelease": 0.2, "BrakingWeight": 0.0, "StreamSteadiness": 0.0}


def _map_text():
    times = np.r_[np.arange(2000, 30000, 400.0), np.arange(30000, 40000, 100.0), np.arange(40000, 58000, 400.0)]
    pts = osu_path(times)
    lines = [f"{x:.1f},{y:.1f},{t:.0f},1,0,0:0:0:0:" for (x, y), t in zip(pts, times)]
    return ("osu file format v14\n\n[Metadata]\nTitle:Synth Song\nVersion:Hard\n\n"
            "[Difficulty]\nCircleSize:4\nOverallDifficulty:8\n\n[HitObjects]\n" + "\n".join(lines) + "\n")


def _play(tmp_path, **kw):
    osu, logs = _osu_dir(tmp_path, osu_text=_map_text(), extra_replays=False, **kw)
    res = analyze(osu, logs)
    (p,) = res.good_plays
    return p, osu, logs


def test_measure_play_fields(tmp_path):
    p, _, _ = _play(tmp_path)
    r = measure_play(p)
    assert r.key == p.replay_path.name == play_key(p)
    assert (r.title, r.version, r.source, r.failed) == ("Synth Song", "Hard", "replay", False)
    for f in ("jump_along_mm_x", "jump_along_mm_y", "jump_sd_mm_x", "jump_sd_mm_y", "stream_across_sd_osupx",
              "stream_gap_ms", "jump_dist_osupx", "stop_error_osupx", "shake_hold_mm"):
        assert np.isfinite(getattr(r, f)), f
    assert r.stream_gap_ms == pytest.approx(100, abs=1)
    assert r.setting is None  # synthetic header has no FilterParamsJson
    assert r.area_mm == [85.0, 58.0]
    assert r.results["ur_source"] == "replay estimate"
    assert r.start_utc == pytest.approx(p.wall_range[0])


def test_setting_read_from_log_header(tmp_path):
    import json
    p, _, _ = _play(tmp_path)
    p.log.header["FilterParamsJson"] = json.dumps(dict(SETTING, BrakingRefAccel=20000.0, PredictionEnabled=False))
    assert measure_play(p).setting == SETTING


def test_cache_round_trip_and_invalidation(tmp_path, monkeypatch):
    p, _, _ = _play(tmp_path)
    rec = measure_play(p)
    srcs = play_sources(p)
    assert p.replay_path in srcs and p.log.paths[0] in srcs
    cache = PlayCache(tmp_path / "cache")
    cache.put(rec, srcs)
    got = cache.get(rec.key, srcs)
    assert got.to_json() == rec.to_json()
    assert cache.valid(rec.key)
    monkeypatch.setattr(pr, "MEASURE_VERSION", pr.MEASURE_VERSION + 1)
    assert cache.get(rec.key, srcs) is None
    assert not cache.valid(rec.key)
    monkeypatch.undo()
    with open(p.replay_path, "ab") as f:  # a re-exported replay: size changes
        f.write(b"\0")
    assert cache.get(rec.key, srcs) is None
    assert not cache.valid(rec.key)


def test_record_json_keeps_nan(tmp_path):
    p, _, _ = _play(tmp_path)
    rec = measure_play(p)
    rec.results["ur"] = float("nan")
    back = PlayRecord.from_json(rec.to_json())
    assert np.isnan(back.results["ur"])


def test_analyze_skip_never_reads_replays(tmp_path, monkeypatch):
    osu, logs = _osu_dir(tmp_path, osu_text=_map_text())
    seen = []

    def boom(path):
        raise AssertionError("read_osr called")

    monkeypatch.setattr(analyze_mod, "read_osr", boom)
    res = analyze(osu, logs, skip=lambda k: seen.append(k) or True)
    assert res.plays == [] and res.skipped == []
    assert len(seen) == 3 and all(k.endswith(".osr") for k in seen)


def test_analyze_skip_tosu_key(tmp_path):
    osu, logs = _osu_dir(tmp_path, osu_text=_map_text(), replay=False, tosu=True, extra_replays=False)
    seen = []
    res = analyze(osu, logs, tmp_path / "plays", skip=lambda k: seen.append(k) or True)
    assert res.plays == []
    assert len(seen) == 1 and seen[0].startswith("tosu:tosu-2026-12-23.jsonl@")
    res = analyze(osu, logs, tmp_path / "plays")
    assert play_key(res.good_plays[0]) == seen[0]
    assert (tmp_path / "plays" / "tosu-2026-12-23.jsonl") in play_sources(res.good_plays[0])


def test_extra_logs_dirs_finds_old_logs(tmp_path):
    osu, logs = _osu_dir(tmp_path, osu_text=_map_text(), extra_replays=False)
    old = logs / "old"
    old.mkdir()
    for f in logs.glob("*.haim"):
        os.rename(f, old / f.name)
    assert analyze(osu, logs).good_plays == []
    assert len(analyze(osu, logs, extra_logs_dirs=[old]).good_plays) == 1


def test_growing_log_or_tosu_file_keeps_entry_but_rewrite_does_not(tmp_path):
    # the logger and the recorder append while you play: older plays in those files are unchanged
    p, _, _ = _play(tmp_path)
    rec = measure_play(p)
    srcs = play_sources(p)
    cache = PlayCache(tmp_path / "cache")
    cache.put(rec, srcs)
    log = p.log.paths[0]
    with open(log, "ab") as f:
        f.write(b"\0" * 20)
    assert cache.valid(rec.key) and cache.get(rec.key, srcs) is not None
    data = bytearray(log.read_bytes())
    data[100] ^= 0xFF
    log.write_bytes(bytes(data))
    assert not cache.valid(rec.key) and cache.get(rec.key, srcs) is None


def test_shrunk_log_invalidates(tmp_path):
    p, _, _ = _play(tmp_path)
    rec = measure_play(p)
    cache = PlayCache(tmp_path / "cache")
    cache.put(rec, play_sources(p))
    log = p.log.paths[0]
    log.write_bytes(log.read_bytes()[:-20])
    assert not cache.valid(rec.key)


def test_tosu_relax_and_autopilot_have_no_ur(tmp_path):
    from dataclasses import replace
    osu, logs = _osu_dir(tmp_path, osu_text=_map_text(), replay=False, tosu=True, extra_replays=False)
    (p,) = analyze(osu, logs, tmp_path / "plays").good_plays
    res = {"counts": [100, 1, 0, 2], "accuracy": 0.98, "max_combo": 90, "ur": 80.0, "tap_mean_ms": -3.0,
           "ur_source": "tosu"}
    for mods, nan in ((0, False), (128, True), (8192, True)):
        p.tosu = replace(p.tosu, mods=mods, results=dict(res))
        r = measure_play(p).results
        assert np.isnan(r["ur"]) == nan and np.isnan(r["tap_mean_ms"]) == nan
        assert r["accuracy"] == 0.98 and r["ur_source"] == "tosu"


def test_measuring_failure_on_a_tosu_play_is_reported_not_raised(tmp_path, monkeypatch):
    osu, logs = _osu_dir(tmp_path, osu_text=_map_text(), replay=False, tosu=True, extra_replays=False)

    def boom(*a, **k):
        raise ValueError("bad")

    monkeypatch.setattr(analyze_mod, "shake", boom)
    res = analyze(osu, logs, tmp_path / "plays")
    assert any(s.startswith("tosu tosu-2026-12-23.jsonl@") and "measuring failed (bad)" in s for s in res.skipped)


def test_plays_that_failed_to_sync_with_an_older_sync_are_tried_again(tmp_path, monkeypatch):
    import json
    from dataclasses import replace
    p, _, _ = _play(tmp_path)
    srcs = play_sources(p)
    cache = PlayCache(tmp_path / "cache")
    bad = replace(measure_play(p), ok=False)
    cache.put(bad, srcs)
    assert cache.get(bad.key, srcs) is not None
    f = cache._path(bad.key)
    d = json.loads(f.read_text())
    del d["sync_version"]  # written by 0.1.2
    f.write_text(json.dumps(d))
    assert cache.get(bad.key, srcs) is None and cache.all() == []
    good = measure_play(p)  # a play that synced keeps its entry: nothing to gain from syncing it again
    cache.put(good, srcs)
    d = json.loads(f.read_text())
    del d["sync_version"]
    f.write_text(json.dumps(d))
    assert cache.get(good.key, srcs) is not None


def test_concurrent_saves_dont_clash(tmp_path):
    import threading
    p, _, _ = _play(tmp_path)
    rec = measure_play(p)
    srcs = play_sources(p)
    cache = PlayCache(tmp_path / "cache")
    errors = []

    def save():
        try:
            for _ in range(60):
                cache.put(rec, srcs)
        except Exception as e:  # noqa: BLE001
            errors.append(e)
    threads = [threading.Thread(target=save) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert cache.get(rec.key, srcs).to_json() == rec.to_json()
    assert [f.name for f in (tmp_path / "cache").iterdir() if f.suffix == ".tmp"] == []


def test_a_failed_save_leaves_no_temp_file(tmp_path, monkeypatch):
    p, _, _ = _play(tmp_path)
    rec = measure_play(p)
    cache = PlayCache(tmp_path / "cache")
    monkeypatch.setattr(pr.os, "replace", lambda *a: (_ for _ in ()).throw(OSError("disk")))
    with pytest.raises(OSError):
        cache.put(rec, play_sources(p))
    assert list((tmp_path / "cache").iterdir()) == []


def test_file_checks_are_shared_while_memoised(tmp_path, monkeypatch):
    log = tmp_path / "a.haim"
    log.write_bytes(b"HAIM" + bytes(range(200)))
    stamp = pr._stamp(log)
    with open(log, "ab") as f:  # still being written: its measured part has to be hashed to know it is the same
        f.write(b"more")
    hashed = []
    real = pr._sha1_prefix
    monkeypatch.setattr(pr, "_sha1_prefix", lambda *a: (hashed.append(1), real(*a))[1])
    entry = {"sources": {str(log): stamp, str(tmp_path / "b.haim"): None}}
    plays = [dict(entry, sources={str(log): stamp}) for _ in range(5)]
    cache = PlayCache(tmp_path / "cache")
    assert all(cache._fresh(d) for d in plays) and len(hashed) == 5
    hashed.clear()
    with cache.memoised():
        assert all(cache._fresh(d) for d in plays)
    assert len(hashed) == 1
    assert all(cache._fresh(d) for d in plays) and len(hashed) == 6  # not kept after the run


def test_save_retries_when_windows_says_access_denied(tmp_path, monkeypatch):
    # Windows refuses to replace a file another run is replacing at that moment: try again, don't crash
    import hoveraim.playrecord as pr
    p, _, _ = _play(tmp_path)
    rec = measure_play(p)
    srcs = play_sources(p)
    cache = PlayCache(tmp_path / "cache")
    real, calls = os.replace, []

    def flaky(a, b):
        calls.append(a)
        if len(calls) < 3:
            raise PermissionError(13, "Access is denied")
        real(a, b)
    monkeypatch.setattr(pr.os, "replace", flaky)
    monkeypatch.setattr(pr.time, "sleep", lambda s: None)
    cache.put(rec, srcs)
    assert len(calls) == 3
    assert cache.get(rec.key, srcs).to_json() == rec.to_json()


def test_save_gives_up_quietly_when_the_file_stays_locked(tmp_path, monkeypatch):
    # another run is writing the same play: its copy is just as good, so this one is dropped
    import hoveraim.playrecord as pr
    p, _, _ = _play(tmp_path)
    rec = measure_play(p)
    cache = PlayCache(tmp_path / "cache")

    def locked(a, b):
        raise PermissionError(13, "Access is denied")
    monkeypatch.setattr(pr.os, "replace", locked)
    monkeypatch.setattr(pr.time, "sleep", lambda s: None)
    cache.put(rec, play_sources(p))
    assert list((tmp_path / "cache").iterdir()) == []


def test_save_closes_its_temp_file_when_opening_it_fails(tmp_path, monkeypatch):
    import tempfile
    p, _, _ = _play(tmp_path)
    rec = measure_play(p)
    cache = PlayCache(tmp_path / "cache")
    fds = []
    real = tempfile.mkstemp
    monkeypatch.setattr(pr.tempfile, "mkstemp", lambda *a, **k: (fds.append(real(*a, **k)), fds[-1])[1])
    monkeypatch.setattr(pr.os, "fdopen", lambda *a, **k: (_ for _ in ()).throw(OSError("no handles")))
    with pytest.raises(OSError):
        cache.put(rec, play_sources(p))
    (fd, _), = fds
    with pytest.raises(OSError):
        os.close(fd)  # already closed by put
    assert [f for f in (tmp_path / "cache").iterdir() if f.suffix == ".tmp"] == []
