"""When no play can be used, hoveraim says what it found and why nothing matched."""
from collections import Counter
from datetime import timedelta
from types import SimpleNamespace

import hoveraim.analyze as an
from conftest import filetime_name, frames_text, write_osr
from hoveraim.analyze import analyze, explain_no_plays
from hoveraim.mapping import OsuResolution
from synth import make_play
from test_cli import MD5, _osu_dir


def test_no_pen_logs(tmp_path):
    osu, logs = _osu_dir(tmp_path)
    for f in logs.glob("*.haim"):
        f.unlink()
    msg = explain_no_plays(analyze(osu, logs, tmp_path / "plays"))
    assert "Pen logs: 0 in " + str(logs) in msg
    assert "osu! replays: 3 in " + str(osu / "Data" / "r") in msg
    assert "Why: there are no pen logs" in msg and "HoverAim Logger" in msg


def test_replays_from_another_time(tmp_path):
    osu, logs = _osu_dir(tmp_path, replay=False, extra_replays=False)
    _, rep = make_play()
    end = rep.end_utc + timedelta(hours=1)  # an hour after the pen log ended
    write_osr(osu / "Data" / "r" / filetime_name(MD5, end), frames_text([tuple(f) for f in rep.frames]),
              end_utc=end, md5=MD5)
    res = analyze(osu, logs)
    assert not res.good_plays
    msg = explain_no_plays(res)
    assert "Pen logs: 1" in msg and "osu! replays: 1" in msg and "0 saved while a pen log" in msg
    assert "Plays recorded while a pen log was running: 0" in msg
    assert "Why: none of the plays happened while a pen log was being written" in msg


def test_no_replays_or_recordings(tmp_path):
    osu, logs = _osu_dir(tmp_path, replay=False, extra_replays=False)
    (tmp_path / "plays").mkdir()
    msg = explain_no_plays(analyze(osu, logs, tmp_path / "plays"))
    assert "tosu recordings (hoveraim record): 0 files with 0 plays in " + str(tmp_path / "plays") in msg
    assert "Why: no plays to match" in msg


def test_sync_failures_name_the_resolution(tmp_path, monkeypatch):
    # osu!'s config says 4K: the playfield it allows can't fit a pen that moved on a 1080p playfield
    osu, logs = _osu_dir(tmp_path, extra_replays=False, tosu=True)
    monkeypatch.setattr(an, "osu_resolution", lambda *a: OsuResolution(3840, 2160, True, osu / "osu!.x.cfg"))
    res = analyze(osu, logs, tmp_path / "plays")
    assert not res.good_plays
    msg = explain_no_plays(res)
    assert "tosu recordings (hoveraim record): 1 file with 1 play" in msg
    assert "Plays recorded while a pen log was running: 1, of which 1 could not be synced" in msg
    assert "Why: the cursor paths didn't line up (typical miss" in msg and "resolution" in msg


def test_typical_miss_counts_only_the_plays_that_did_not_line_up():
    def flagged_play(reason, miss):
        return SimpleNamespace(sync=SimpleNamespace(reason=reason, residual_osupx=miss))

    res = SimpleNamespace(found={"logs": 1, "replays": 1, "tosu_plays": 0}, why=Counter())
    did_not_line_up = "the cursor paths didn't line up"
    flagged = [flagged_play(did_not_line_up, 40.0), flagged_play(did_not_line_up, 60.0),
               flagged_play("tosu's start time for this play looks more than 0.4 s off", 900.0)]
    assert "typical miss 50 osu!px" in an._dominant_reason(res, flagged, len(flagged))


def test_fit_prints_the_explanation(tmp_path, monkeypatch, capsys):
    import hoveraim.cli as cli
    import hoveraim.fit as fit_mod
    osu, logs = _osu_dir(tmp_path)
    for f in logs.glob("*.haim"):
        f.unlink()
    monkeypatch.setattr(fit_mod, "sim_defaults", lambda sim: {})
    sim = tmp_path / "sim"
    sim.write_text("")
    rc = cli.main(["fit", "--osu", str(osu), "--logs", str(logs), "--plays", str(tmp_path / "none"), "--sim", str(sim),
                   "--out", str(tmp_path / "r.html")])
    out = capsys.readouterr().out
    assert rc == 1
    assert "No synced plays yet. What was found:" in out and "Why: there are no pen logs" in out


def test_progress_prints_the_explanation(tmp_path, capsys):
    import hoveraim.cli as cli
    osu, logs = _osu_dir(tmp_path)
    for f in logs.glob("*.haim"):
        f.unlink()
    rc = cli.main(["progress", "--osu", str(osu), "--logs", str(logs), "--plays", str(tmp_path / "none"),
                   "--out", str(tmp_path / "p.html"), "--cache", str(tmp_path / "cache")])
    out = capsys.readouterr().out
    assert rc == 0 and "Why: there are no pen logs" in out


def test_analyze_prints_the_explanation(tmp_path, capsys):
    import hoveraim.cli as cli
    osu, logs = _osu_dir(tmp_path)
    for f in logs.glob("*.haim"):
        f.unlink()
    assert cli.main(["analyze", "--osu", str(osu), "--logs", str(logs), "--out", str(tmp_path / "r.html")]) == 0
    assert "Why: there are no pen logs" in capsys.readouterr().out


