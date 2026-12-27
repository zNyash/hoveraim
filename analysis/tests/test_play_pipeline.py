"""analyze() places, syncs and records replay plays and tosu plays the same way: a snapshot of what it makes of a
set of scenarios (taken from the code before the two copies were merged), so any change in order, texts or what is
kept shows up."""
import json
import math
import os
from datetime import timedelta
from pathlib import Path

import hoveraim.analyze as an
from conftest import filetime_name, frames_text, write_osr
from hoveraim.analysis_cache import AnalysisCache
from synth import START, make_play
from test_cli import MD5, _osu_dir

FIXTURE = Path(__file__).parent / "data" / "analyze_reference.json"


def _r(v, n=9):
    return None if v is None else round(float(v), n)


def _play(p):
    return {"name": p.name, "source": p.source, "failed": p.failed, "label": p.label, "offset": _r(p.sync.offset_s),
            "pf": [_r(p.sync.pf.scale, 6), _r(p.sync.pf.x0, 6), _r(p.sync.pf.y0, 6)], "ok": bool(p.sync.ok),
            "song_range": [_r(p.song_range[0], 3), _r(p.song_range[1], 3)],
            "replay": p.replay_path is not None and Path(p.replay_path).name.endswith(".osr")}


def _text(s, tmp: Path) -> str:
    """s with the temp folder as <tmp> and forward slashes (Windows prints backslashes, and may name the folder in
    its short 8.3 form where the code prints the resolved one)."""
    out = str(s)
    for root in sorted({str(tmp), str(tmp.resolve())}, key=len, reverse=True):
        out = out.replace(root, "<tmp>")
    return out.replace("\\", "/")


def _snapshot(res, tmp: Path, cache_dir: Path | None = None) -> dict:
    def text(s):
        return _text(s, tmp)
    out = {
        "plays": [_play(p) for p in res.plays],
        "skipped": [text(s) for s in res.skipped],
        "why": dict(sorted(res.why.items())),
        "sync_failed": [{"key": d["key"], "source": d["source"], "failed": d["failed"],
                         "beatmap_is_none": d["beatmap"] is None, "md5": d["md5"], "mods": d["mods"],
                         "sources": [Path(s).name if str(s).endswith((".osr", ".haim")) else "tosu" for s in d["sources"]],
                         "start": _r(d["start"], 3), "end": _r(d["end"], 3)} for d in res.sync_failed],
        "found": {k: (text(v) if isinstance(v, (Path, list)) else v) for k, v in sorted(res.found.items())
                  if k not in ("logs_dirs",)},
    }
    if cache_dir is not None:
        import pickle
        files = sorted(cache_dir.glob("*.pkl")) if cache_dir.exists() else []
        out["cache"] = sorted(("measured" in pickle.loads(f.read_bytes())["value"]) for f in files)
    return out


def _scenarios(tmp_path, monkeypatch):
    out = {}

    def sub(name):
        d = tmp_path / name
        d.mkdir()
        return d

    # a synced replay, a replay of another map, a replay of another mode, a tosu play the replay covers; then again
    d = sub("covered")
    osu, logs = _osu_dir(d, tosu=True)
    res = an.analyze(osu, logs, d / "plays", cache=AnalysisCache(d / "cache"))
    out["covered"] = _snapshot(res, d, d / "cache")
    res = an.analyze(osu, logs, d / "plays", cache=AnalysisCache(d / "cache"))
    out["covered_cached"] = _snapshot(res, d, d / "cache")

    d = sub("not_logged")
    osu, logs = _osu_dir(d, log_until_ms=5000, tosu=True, tosu_end_ms=20000)
    out["not_logged"] = _snapshot(an.analyze(osu, logs, d / "plays"), d)

    d = sub("file_missing")
    osu, logs = _osu_dir(d, tosu=True, extra_replays=False)
    (osu / "Songs" / "f" / "map.osu").unlink()
    out["file_missing_replay"] = _snapshot(an.analyze(osu, logs, d / "plays"), d)
    d = sub("file_missing_tosu")
    osu, logs = _osu_dir(d, tosu=True, replay=False, extra_replays=False)
    (osu / "Songs" / "f" / "map.osu").unlink()
    out["file_missing_tosu"] = _snapshot(an.analyze(osu, logs, d / "plays"), d)

    bad = "osu file format v14\n\n[Difficulty]\nCircleSize:abc\n\n[HitObjects]\n"
    d = sub("unreadable")
    osu, logs = _osu_dir(d, osu_text=bad, tosu=True, extra_replays=False)
    out["unreadable_replay"] = _snapshot(an.analyze(osu, logs, d / "plays"), d)
    d = sub("unreadable_tosu")
    osu, logs = _osu_dir(d, osu_text=bad, tosu=True, replay=False, extra_replays=False)
    out["unreadable_tosu"] = _snapshot(an.analyze(osu, logs, d / "plays"), d)

    # tosu only: a play that went on, one that failed near the end
    d = sub("tosu_only")
    osu, logs = _osu_dir(d, tosu=True, replay=False, extra_replays=False)
    out["tosu_only"] = _snapshot(an.analyze(osu, logs, d / "plays", cache=AnalysisCache(d / "cache")), d, d / "cache")
    d = sub("tosu_failed")
    osu, logs = _osu_dir(d, tosu=True, replay=False, extra_replays=False, tosu_end_ms=30000)
    out["tosu_failed"] = _snapshot(an.analyze(osu, logs, d / "plays"), d)

    # a short replay at the start of the log, a longer tosu play it only half covers (so it is placed with the
    # playfield the replay fitted)
    d = sub("replay_then_tosu")
    osu, logs = _osu_dir(d, tosu=True, replay=False, extra_replays=False)
    log, rep = make_play()
    cut = rep.frames[rep.frames[:, 0] <= 20000]
    end = START + timedelta(milliseconds=float(cut[-1, 0]))
    write_osr(osu / "Data" / "r" / filetime_name(MD5, end), frames_text([tuple(f) for f in cut]), end_utc=end, md5=MD5)
    out["replay_then_tosu"] = _snapshot(an.analyze(osu, logs, d / "plays", cache=AnalysisCache(d / "cache")), d,
                                        d / "cache")

    # a sync that raises
    real_fine, real_obj = an.fine_sync, an.fine_sync_objects

    def boom(*a, **k):
        raise ValueError("boom")

    def disk(*a, **k):
        raise OSError("disk went away")

    for name, fn in (("raises", boom), ("transient", disk)):
        d = sub(name + "_dir")
        osu, logs = _osu_dir(d, tosu=True, extra_replays=False)
        monkeypatch.setattr(an, "fine_sync", fn)
        res = an.analyze(osu, logs, d / "plays", cache=AnalysisCache(d / "cache"))
        out[name + "_replay"] = _snapshot(res, d, d / "cache")
        monkeypatch.setattr(an, "fine_sync", real_fine)
        monkeypatch.setattr(an, "fine_sync_objects", fn)
        d2 = sub(name + "_tosu_dir")
        osu, logs = _osu_dir(d2, tosu=True, replay=False, extra_replays=False)
        res = an.analyze(osu, logs, d2 / "plays", cache=AnalysisCache(d2 / "cache"))
        out[name + "_tosu"] = _snapshot(res, d2, d2 / "cache")
        monkeypatch.setattr(an, "fine_sync_objects", real_obj)
        res = an.analyze(osu, logs, d2 / "plays", cache=AnalysisCache(d2 / "cache"))  # tried again when transient
        out[name + "_tosu_again"] = _snapshot(res, d2, d2 / "cache")
    return out


def test_analyze_matches_the_reference_snapshot(tmp_path, monkeypatch):
    got = _scenarios(tmp_path, monkeypatch)
    if os.environ.get("HOVERAIM_REGEN") == "1":
        FIXTURE.write_text(json.dumps(got, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    want = json.loads(FIXTURE.read_text(encoding="utf-8"))
    got = json.loads(json.dumps(got, sort_keys=True))
    assert sorted(got) == sorted(want)
    for name in want:
        assert _same(got[name], want[name]), name


def _same(a, b) -> bool:
    """Equal, with floats compared to 1e-5 relative: fitted playfields differ in the 5th digit between machines."""
    if isinstance(a, float) or isinstance(b, float):
        return isinstance(a, (int, float)) and isinstance(b, (int, float)) and math.isclose(a, b, rel_tol=1e-5, abs_tol=1e-6)
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_same(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))
    return a == b


def test_same_allows_only_float_noise():
    assert _same({"pf": [2.25, 130.018964]}, {"pf": [2.25, 130.019035]})
    assert not _same({"pf": [2.25, 130.0]}, {"pf": [2.25, 130.1]})
    assert not _same({"x": "a"}, {"x": "b"})
    assert not _same([1.0, 2.0], [1.0])


def test_the_scenarios_cover_what_they_claim(tmp_path, monkeypatch):
    got = _scenarios(tmp_path, monkeypatch)
    assert [p["source"] for p in got["covered"]["plays"]] == ["replay"]
    assert got["covered_cached"] == got["covered"]
    assert any("not in osu!.db" in s for s in got["covered"]["skipped"])
    assert any("only" in s and "logged" in s for s in got["not_logged"]["skipped"])
    assert any("beatmap file missing" in s for s in got["file_missing_replay"]["skipped"])
    assert any("not found" in s for s in got["file_missing_tosu"]["skipped"])
    assert any("beatmap could not be read" in s for s in got["unreadable_replay"]["skipped"])
    assert any("could not be synced" in s for s in got["unreadable_tosu"]["skipped"])
    assert [p["source"] for p in got["replay_then_tosu"]["plays"]] == ["replay", "tosu"]
    assert got["tosu_failed"]["plays"][0]["failed"]
    assert got["raises_replay"]["sync_failed"][0]["beatmap_is_none"] is False
    assert got["raises_tosu"]["sync_failed"][0]["beatmap_is_none"] is True
    assert len(got["transient_tosu_again"]["plays"]) == 1 and not got["transient_tosu"]["plays"]


class _WinTmp:
    """A temp folder as Windows names it (no Windows needed to run the normaliser on it)."""

    def __init__(self, s):
        self.s = s

    def __str__(self):
        return self.s

    def resolve(self):
        return _WinTmp(self.s.replace("RUNNER~1", "runneradmin"))


def test_text_normaliser_reads_windows_paths_like_posix_ones():
    posix = _text("/tmp/pytest-1/t0/osu/Songs/f/map.osu", _WinTmp("/tmp/pytest-1/t0"))
    win = _text(r"C:\Users\runneradmin\AppData\Local\Temp\pytest-1\t0\osu\Songs\f\map.osu",
                _WinTmp(r"C:\Users\runneradmin\AppData\Local\Temp\pytest-1\t0"))
    short = _text(r"C:\Users\runneradmin\AppData\Local\Temp\pytest-1\t0\osu\Songs\f\map.osu",
                  _WinTmp(r"C:\Users\RUNNER~1\AppData\Local\Temp\pytest-1\t0"))
    assert posix == "<tmp>/osu/Songs/f/map.osu"
    assert win == posix
    assert short == posix


def test_analyze_and_evaluator_drop_the_pen_tracks(tmp_path, monkeypatch):
    import hoveraim.evaluator as evaluator
    from hoveraim.pen import pen_of
    osu, logs = _osu_dir(tmp_path, tosu=True)
    res = an.analyze(osu, logs, tmp_path / "plays", threads=1)
    assert res.good_plays
    assert all("_pen" not in p.log.__dict__ for p in res.plays)
    for p in res.good_plays:
        pen_of(p.log)
        assert "_pen" in p.log.__dict__
    monkeypatch.setattr(evaluator, "_Workers", lambda *a, **k: None)
    evaluator.Evaluator(res.good_plays, sim_path=tmp_path / "sim")
    assert all("_pen" not in p.log.__dict__ for p in res.good_plays)
