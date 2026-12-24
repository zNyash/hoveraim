"""The fast implementations give the same numbers as the slow ones they replaced (copies in _reference.py)."""
import os

import numpy as np
import pytest

import _reference as ref
from hoveraim import metrics, sync as sync_mod, tosu
from hoveraim.beatmap import Beatmap, HitObject
from hoveraim.sync import coarse_start, fine_sync
from synth import START, make_play, osu_path


def _times():
    """Streams (100 ms apart, close together), isolated circles (400 ms) and a few sliders."""
    out, t = [], 2000.0
    while t < 56000:
        out += [t + 100 * k for k in range(6)]
        t += 600 + 400
        out.append(t)
        t += 450
    return np.array(out)


def _noisy_play(seed=1):
    rng = np.random.default_rng(seed)
    log, rep = make_play(gaps=[(20000, 20400), (41000, 41100)])
    log.raw["x"] += rng.normal(0, 3, len(log.raw)).astype(np.float32)
    log.raw["y"] += rng.normal(0, 3, len(log.raw)).astype(np.float32)
    log.raw["hover"] = rng.integers(10, 40, len(log.raw))
    log.raw["hover"][::17] = 255
    times = _times()
    pts = osu_path(times)
    kinds = ["slider" if i % 11 == 5 else "circle" for i in range(len(times))]
    bm = Beatmap([HitObject(float(t), float(x), float(y), k) for t, (x, y), k in zip(times, pts, kinds)], 4.0)
    return log, rep, bm, fine_sync(log, rep, coarse_start(rep))


def _same(a, b):
    np.testing.assert_array_equal(np.asarray(a), np.asarray(b))


def test_sample_matches_reference():
    log, rep, bm, s = _noisy_play()
    t, xy = sync_mod.pen_track(log)
    for q in (s.wall_of_song(rep.frames[:, 0]), s.wall_of_song(rep.frames[:200, 0]) + 0.31,
              np.array([t[0] - 5, t[0], t[-1], t[-1] + 3]), np.array([t[0] - 5, t[0] - 1]), np.array([t[-1] + 1.0]),
              s.wall_of_song(rep.frames[::-1, 0])):
        p1, ok1 = sync_mod._sample(t, xy, q)
        p0, ok0 = ref._sample(t, xy, q)
        _same(p1, p0)
        _same(ok1, ok0)


def test_hover_matches_reference():
    log, rep, bm, s = _noisy_play()
    q = s.wall_of_song(np.arange(-3000, 70000, 7.3))
    _same(metrics.hover_at(log, q), ref.hover_at(log, q))
    fast, slow = metrics.hover_profile(log, s, bm), ref.hover_profile(log, s, bm)
    assert fast.keys() == slow.keys() and fast
    for k in fast:
        _same(fast[k], slow[k])


def test_hold_stream_masks_match_reference():
    log, rep, bm, s = _noisy_play()
    t = log.raw["t"].astype(float)
    for tt in (t, t[::3], np.arange(t[0], t[-1], 0.001)):
        h1, s1 = metrics.hold_stream_masks(tt, s, bm)
        h0, s0 = ref.hold_stream_masks(tt, s, bm)
        assert h0.any() and s0.any()
        _same(h1, h0)
        _same(s1, s0)
    shuffled = np.random.default_rng(0).permutation(t)  # unsorted times still work
    _same(metrics.hold_stream_masks(shuffled, s, bm)[0], ref.hold_stream_masks(shuffled, s, bm)[0])


def test_shake_matches_reference():
    log, rep, bm, s = _noisy_play()
    fast, slow = metrics.shake(log, s, bm), ref.shake(log, s, bm)
    assert fast["by_hover"] and fast.keys() == slow.keys()
    assert fast["hold"] == slow["hold"] and fast["stream"] == slow["stream"]
    assert fast["by_hover"] == slow["by_hover"]


def test_fine_sync_objects_matches_reference():
    log, rep, bm, _ = _noisy_play()
    rough = tosu.tosu_sync(START.timestamp() + 0.137 - 0.080, 1.0)
    fast = tosu.fine_sync_objects(log, bm, rough, (0, 58000))
    slow = ref.fine_sync_objects(log, bm, rough, (0, 58000))
    assert fast == slow
    assert fast.ok


def test_fine_sync_matches_reference(monkeypatch):
    log, rep, bm, fast = _noisy_play()
    monkeypatch.setattr(sync_mod, "_sample", ref._sample)
    slow = fine_sync(log, rep, coarse_start(rep))
    assert fast == slow
    assert fast.ok


def test_jitter_and_wobble_match_reference():
    log, rep, bm, s = _noisy_play()
    t = log.raw["t"].astype(float)
    mm = np.column_stack([log.raw["x"], log.raw["y"]]) / 100.0
    hold, stream = metrics.hold_stream_masks(t, s, bm)
    for m in (hold, stream, np.zeros(len(t), bool)):
        assert metrics.jitter_rms(t, mm, m) == ref.jitter_rms(t, mm, m) or np.isnan(ref.jitter_rms(t, mm, m))
        a, b = metrics.across_jitter_rms(t, mm, m), ref.across_jitter_rms(t, mm, m)
        assert a == b or (np.isnan(a) and np.isnan(b))
        a, b = metrics.stream_wobble_rms(t, mm, m), ref.stream_wobble_rms(t, mm, m)
        assert a == b or (np.isnan(a) and np.isnan(b))


# ---------- fit ----------

from hoveraim import fit as fit_mod  # noqa: E402


def _fake_sim_output(log, seed=2):
    """1 kHz, lightly smoothed and noisy, with a gap: what the simulator might give."""
    rng = np.random.default_rng(seed)
    rt = log.raw["t"].astype(float)
    t = np.arange(rt[0], rt[-1], 0.001)
    t = t[(t < rt[0] + 25.0) | (t > rt[0] + 25.2)]
    u = np.column_stack([np.interp(t - 0.004, rt, log.raw[c].astype(float)) for c in ("x", "y")])
    return t, u + rng.normal(0, 1.0, u.shape)


def _metrics_equal(a, b):
    a = {k: v for k, v in a.items() if k != "lag_decel_ms"}  # measured since; the old score had no such key
    b = {k: v for k, v in b.items() if k != "lag_decel_ms"}
    assert a.keys() == b.keys()
    for k in a:
        assert a[k] == b[k] or (np.isnan(a[k]) and np.isnan(b[k])), k


def test_stop_errors_match_reference():
    log, rep, bm, s = _noisy_play()
    t, u = _fake_sim_output(log)
    song = (t - s.start_wall - s.offset_s) * 1000.0
    cursor = u / 10.0
    hits = np.array([o.time_ms for o in bm.objects])
    targets = np.array([[o.x, o.y] for o in bm.objects])
    _same(fit_mod.stop_errors(song, cursor, targets, hits), ref.stop_errors(song, cursor, targets, hits))
    shuffled = np.random.default_rng(1).permutation(len(song))  # not sorted: the slow way, same answer
    _same(fit_mod.stop_errors(song[shuffled], cursor[shuffled], targets, hits),
          ref.stop_errors(song[shuffled], cursor[shuffled], targets, hits))


def test_score_matches_reference_and_reuses_its_grid():
    from hoveraim.analyze import Play
    log, rep, bm, s = _noisy_play()
    play = Play(None, rep, log, bm, s)
    pre = fit_mod.PlayPre(play)
    t, u = _fake_sim_output(log)
    first = fit_mod.score(t, u, play, pre)
    _metrics_equal(first, ref.score(t, u, play))
    assert np.isfinite(first["lag_slow_ms"]) and np.isfinite(first["stream_wobble_mm"])
    _, u2 = _fake_sim_output(log, seed=3)  # another parameter set: same grid
    _metrics_equal(fit_mod.score(t, u2, play, pre), ref.score(t, u2, play))
    assert len(pre._grids) == 1
    t3, u3 = t[::2], u[::2]  # another grid
    _metrics_equal(fit_mod.score(t3, u3, play, pre), ref.score(t3, u3, play))
    _metrics_equal(fit_mod.score(t, u, play), first)  # without a PlayPre


def _need_sim():
    if not fit_mod.DEFAULT_SIM.exists():
        pytest.skip("HoverAim.Sim not built (dotnet build src/HoverAim.Sim -c Release)")


def test_sim_serve_gives_the_same_output_as_one_run_per_process(tmp_path):
    _need_sim()
    from test_cli import _osu_dir
    _, logs = _osu_dir(tmp_path)
    lp = next(logs.glob("*.haim"))
    span = fit_mod._file_span(lp)
    params = [dict(fit_mod.BASE_DEFAULTS), dict(fit_mod.BASE_DEFAULTS, ShakeSmoothingHz=2.5, SpeedRelease=0.7)]
    srv = fit_mod.SimServer(fit_mod.DEFAULT_SIM, tmp_path)
    try:
        for p in params + params:  # the second round comes from the server's cached log
            a = srv.run(lp, p, span[0] + 3.0, span[1] - 2.0)
            b = fit_mod.run_sim(fit_mod.DEFAULT_SIM, lp, p, span[0] + 3.0, span[1] - 2.0)
            _same(a[0], b[0])
            _same(a[1], b[1])
        with pytest.raises(RuntimeError):
            srv.run(tmp_path / "missing.haim", params[0], 0.0, 1.0)
        assert len(srv.run(lp, params[0], span[0], span[1])[0]) > 1000  # still serving after an error
    finally:
        srv.close()
    assert srv.proc.returncode == 0


def _old_evaluate(plays, params):
    """make_evaluator before the speed-ups: one simulator process per file, score() from _reference."""
    def run(pr):
        by_log = {}
        for p in plays:
            by_log.setdefault(p.log.path, []).append(p)
        ms = []
        for ps in by_log.values():
            w = [p.sync.wall_of_song(list(p.song_range)) for p in ps]
            t0, t1 = min(a for a, _ in w) - 1.0, max(b for _, b in w) + 1.0
            parts = [fit_mod.run_sim(fit_mod.DEFAULT_SIM, fp, pr, t0, t1) for fp in ps[0].log.paths]
            t = np.concatenate([pt for pt, _ in parts])
            units = np.concatenate([pu for _, pu in parts])
            order = np.argsort(t, kind="stable")
            ms += [ref.score(t[order], units[order], p) for p in ps]
        return ms
    base = run(dict(params[0], **fit_mod.PASSTHROUGH))
    out = []
    for pr in params:
        ms = run(pr)
        for m, b in zip(ms, base):
            for k in fit_mod.LAG_KEYS:
                if k in m and k in b:
                    m[k] = m[k] - b[k]
        out.append(fit_mod._mean_metrics([m for m in ms if m]))
    return out


@pytest.mark.parametrize("split", [None, (30000, 31000)])
def test_evaluator_matches_the_old_one(tmp_path, split):
    _need_sim()
    from test_cli import _osu_dir
    from hoveraim.cli import analyze
    res = analyze(*_osu_dir(tmp_path, split_gap=split))
    assert res.good_plays
    if split:
        assert len(res.good_plays[0].log.paths) == 2
    params = [dict(fit_mod.BASE_DEFAULTS), dict(fit_mod.BASE_DEFAULTS, ShakeSmoothingHz=3.0, StreamSteadiness=0.5),
              dict(fit_mod.BASE_DEFAULTS, SpeedRelease=0.8, BrakingWeight=1.0)]
    old = _old_evaluate(res.good_plays, params)
    with fit_mod.make_evaluator(res.good_plays, threads=2) as ev:
        new = ev.many(params)
        again = ev(params[1])
    for a, b in zip(new, old):
        assert {k for k in a if not k.startswith(fit_mod.OFF_PREFIX)} == set(b) | {"lag_decel_ms"}
        _metrics_equal({k: a[k] for k in b}, b)
    _metrics_equal({k: again[k] for k in old[1]}, old[1])


def _probe(_):
    sim = fit_mod._worker_sim()
    return os.getpriority(os.PRIO_PROCESS, 0), os.getpriority(os.PRIO_PROCESS, sim.proc.pid)


def test_evaluator_workers_and_simulators_run_at_low_priority(tmp_path):
    _need_sim()
    from hoveraim.parallel import LOW_PRIORITY
    from test_cli import _osu_dir
    from hoveraim.cli import analyze
    res = analyze(*_osu_dir(tmp_path))
    before = os.getpriority(os.PRIO_PROCESS, 0)
    with fit_mod.make_evaluator(res.good_plays, threads=2) as ev:
        for worker, sim in ev._pool.map(_probe, range(4), chunksize=1):
            assert worker >= LOW_PRIORITY and sim >= LOW_PRIORITY
    assert os.getpriority(os.PRIO_PROCESS, 0) == before


def test_shake_with_shared_parts_matches_reference():
    log, rep, bm, s = _noisy_play()
    parts = metrics.shake_parts(log)
    for sy in (s, sync_mod.PlaySync(None, None, s.start_wall, 1.0, s.offset_s + 0.4, 0.0, s.pf, 0.0, True)):
        assert metrics.shake(log, sy, bm, parts) == ref.shake(log, sy, bm)


def _fake_sim(tmp_path, body):
    import sys
    p = tmp_path / "fakesim"
    p.write_text(f"#!{sys.executable}\nimport sys, time\n{body}\n")
    p.chmod(0o755)
    return p


@pytest.mark.parametrize("body, says, not_says", [
    ("sys.stdin.readline(); time.sleep(30)", "no answer in 1 s", "rebuild"),
    ("sys.stdin.readline(); sys.exit(3)", "exited with code 3", "rebuild"),
    ("print('usage: hoveraim-sim ...', file=sys.stderr); sys.exit(2)", "rebuild", None),
    ("sys.stdin.readline(); print('error file not found', flush=True); time.sleep(30)", "file not found", "rebuild"),
])
def test_sim_server_errors_say_what_happened(tmp_path, body, says, not_says):
    import time
    srv = fit_mod.SimServer(_fake_sim(tmp_path, body), tmp_path, timeout_s=1.0)
    t0 = time.monotonic()
    with pytest.raises(RuntimeError) as e:
        srv.run(tmp_path / "x.haim", {}, 0.0, 1.0)
    assert time.monotonic() - t0 < 10
    assert says in str(e.value) and (not_says is None or not_says not in str(e.value))
    srv.close()
    assert srv.proc.poll() is not None  # never left running
