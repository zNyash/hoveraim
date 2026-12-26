"""Logs with no play are marked unused; hoveraim clean deletes them (or every log) after asking; doctor shows disk use."""
import os
import time
from datetime import datetime, timezone

import pytest

from conftest import to_ticks, write_haim
from hoveraim import cli, doctor, logclean, menu
from hoveraim.analyze import analyze
from test_cli import _osu_dir

OLD = time.time() - 3600


def _log(logs, name, when: datetime, seconds=30, size_pad=0, mtime=OLD):
    t0 = to_ticks(when)
    recs = [(t0 + i * 10_000_000 // 100, 100.0, 100.0, 0, 1, 255) for i in range(seconds * 100)]
    p = write_haim(logs / name, recs, tail=b"\0" * size_pad)
    os.utime(p, (mtime, mtime))
    return p


def _age_all(logs):
    for p in logs.glob("*.haim"):
        os.utime(p, (OLD, OLD))


def test_log_without_play_is_marked_and_log_with_play_is_not(tmp_path):
    osu, logs = _osu_dir(tmp_path)  # logs/s.haim holds a synced play on 2026-12-23 12:00
    empty = _log(logs, "2026-12-22_100000.haim", datetime(2026, 12, 22, 10, tzinfo=timezone.utc))
    newest = _log(logs, "2026-12-24_100000.haim", datetime(2026, 12, 24, 10, tzinfo=timezone.utc))
    _age_all(logs)
    res = analyze(osu, logs, measure=False)
    assert [p.name for p in res.unused_logs] == [empty.name]
    assert newest not in res.unused_logs


def test_newest_log_is_never_marked_even_without_play(tmp_path):
    logs = tmp_path / "logs"; logs.mkdir()
    a = _log(logs, "2026-12-20_100000.haim", datetime(2026, 12, 20, 10, tzinfo=timezone.utc))
    b = _log(logs, "2026-12-21_100000.haim", datetime(2026, 12, 21, 10, tzinfo=timezone.utc))
    osu = tmp_path / "osu"; (osu / "Data" / "r").mkdir(parents=True)
    res = analyze(osu, logs, measure=False)
    assert res.unused_logs == [a]
    assert b not in res.unused_logs


def test_log_being_written_is_never_marked(tmp_path):
    logs = tmp_path / "logs"; logs.mkdir()
    a = _log(logs, "2026-12-20_100000.haim", datetime(2026, 12, 20, 10, tzinfo=timezone.utc), mtime=time.time())
    _log(logs, "2026-12-21_100000.haim", datetime(2026, 12, 21, 10, tzinfo=timezone.utc))
    osu = tmp_path / "osu"; (osu / "Data" / "r").mkdir(parents=True)
    assert analyze(osu, logs, measure=False).unused_logs == []
    assert logclean.active_log(logs) == a


def test_unchecked_logs_are_not_marked(tmp_path):
    osu, logs = _osu_dir(tmp_path)
    (osu / "osu!.db").write_bytes(b"garbage")  # analyze stops before checking any play
    _log(logs, "2026-12-22_100000.haim", datetime(2026, 12, 22, 10, tzinfo=timezone.utc))
    _log(logs, "2026-12-24_100000.haim", datetime(2026, 12, 24, 10, tzinfo=timezone.utc))
    (logs / "broken.haim").write_bytes(b"nope")
    _age_all(logs)
    assert analyze(osu, logs, measure=False).unused_logs == []


def test_unreadable_log_is_not_marked(tmp_path):
    logs = tmp_path / "logs"; logs.mkdir()
    (logs / "2026-12-19_100000.haim").write_bytes(b"nope")
    _log(logs, "2026-12-21_100000.haim", datetime(2026, 12, 21, 10, tzinfo=timezone.utc))
    _age_all(logs)
    osu = tmp_path / "osu"; (osu / "Data" / "r").mkdir(parents=True)
    assert analyze(osu, logs, measure=False).unused_logs == []


def test_mark_unused_appends_without_duplicates(tmp_path):
    logclean.mark_unused(tmp_path, ["a.haim", "b.haim"])
    logclean.mark_unused(tmp_path, ["b.haim", "c.haim"])
    assert (tmp_path / "unused.txt").read_text().split() == ["a.haim", "b.haim", "c.haim"]


def test_cli_analyze_writes_unused_txt(tmp_path, monkeypatch):
    osu, logs = _osu_dir(tmp_path)
    empty = _log(logs, "2026-12-22_100000.haim", datetime(2026, 12, 22, 10, tzinfo=timezone.utc))
    _log(logs, "2026-12-24_100000.haim", datetime(2026, 12, 24, 10, tzinfo=timezone.utc))
    _age_all(logs)
    monkeypatch.setattr("hoveraim.report.write_report", lambda res, out, *a: out)
    assert cli.main(["analyze", "--osu", str(osu), "--logs", str(logs), "--plays", str(tmp_path / "none"),
                     "--out", str(tmp_path / "r.html"), "--threads", "1"]) == 0
    assert (logs / "unused.txt").read_text().split() == [empty.name]


def _three(tmp_path, active_too=False):
    logs = tmp_path / "logs"; logs.mkdir()
    a = _log(logs, "2026-12-20_100000.haim", datetime(2026, 12, 20, 10, tzinfo=timezone.utc), size_pad=2_000_000)
    b = _log(logs, "2026-12-21_100000.haim", datetime(2026, 12, 21, 10, tzinfo=timezone.utc))
    c = _log(logs, "2026-12-22_100000.haim", datetime(2026, 12, 22, 10, tzinfo=timezone.utc),
             mtime=time.time() if active_too else OLD)
    return logs, a, b, c


def test_clean_lists_count_and_mb_asks_and_deletes_on_y(tmp_path, capsys):
    logs, a, b, c = _three(tmp_path)
    logclean.mark_unused(logs, [a.name, b.name, "gone.haim"])
    asked = []
    rc = logclean.run_clean(logs, all_logs=False, yes=False, input_fn=lambda q: asked.append(q) or "y")
    out = capsys.readouterr().out
    assert rc == 0 and asked
    assert "2 unused logs, 2.1 MB" in out
    assert not a.exists() and not b.exists() and c.exists()
    assert (logs / "unused.txt").read_text().split() == []


def test_clean_keeps_everything_on_n_or_no_answer(tmp_path, capsys):
    logs, a, b, c = _three(tmp_path)
    logclean.mark_unused(logs, [a.name])
    assert logclean.run_clean(logs, all_logs=False, yes=False, input_fn=lambda q: "n") == 0
    assert a.exists()

    def eof(q):
        raise EOFError
    assert logclean.run_clean(logs, all_logs=True, yes=False, input_fn=eof) == 0
    assert a.exists() and b.exists() and c.exists()
    assert "Nothing deleted" in capsys.readouterr().out


def test_clean_yes_skips_the_question(tmp_path):
    logs, a, b, c = _three(tmp_path)
    logclean.mark_unused(logs, [b.name])

    def never(q):
        raise AssertionError("asked")
    assert logclean.run_clean(logs, all_logs=False, yes=True, input_fn=never) == 0
    assert not b.exists() and a.exists()


def test_clean_all_skips_the_active_log(tmp_path, capsys):
    logs, a, b, c = _three(tmp_path, active_too=True)
    (logs / "old").mkdir()
    kept = _log(logs / "old", "2026-01-01_100000.haim", datetime(2026, 1, 1, tzinfo=timezone.utc))
    assert logclean.clean_plan(logs, all=True) == [a, b]
    assert logclean.run_clean(logs, all_logs=True, yes=True) == 0
    assert c.exists() and not a.exists() and not b.exists() and kept.exists()
    assert c.name in capsys.readouterr().out  # says which one it skipped and why


def test_clean_with_nothing_to_do(tmp_path, capsys):
    logs, *_ = _three(tmp_path)
    assert logclean.run_clean(logs, all_logs=False, yes=False, input_fn=lambda q: "y") == 0
    assert "No unused logs" in capsys.readouterr().out
    assert logclean.run_clean(tmp_path / "missing", all_logs=True, yes=True) == 0


def test_clean_command_line(tmp_path, monkeypatch):
    logs, a, b, c = _three(tmp_path)
    logclean.mark_unused(logs, [a.name])
    assert cli.main(["clean", "--logs", str(logs), "--yes"]) == 0
    assert not a.exists() and b.exists()
    assert cli.main(["clean", "--all", "--logs", str(logs), "--yes"]) == 0
    assert not b.exists() and not c.exists()


def test_menu_has_clean():
    assert any(argv == ["clean"] for _, _, _, argv in menu.CHOICES)


def test_doctor_shows_count_mb_and_limit(tmp_path):
    from test_doctor import ALL_ON, _setup
    kw = _setup(tmp_path, settings=ALL_ON)
    data = doctor.paths.data_dir(kw["env"])
    (data / "logs" / "2026-12-23_120000.haim").write_bytes(b"\0" * 3_000_000)
    (data / "settings.json").write_text('{"max_logs": 40}')
    line = next(c for c in doctor.run_checks(**kw) if c.name == "Log disk use")
    assert line.ok is True
    assert line.detail.startswith("2 logs, 3.0 MB (limit 40; hoveraim clean frees unused ones)")


def test_max_logs_setting():
    assert logclean.max_logs({}) == 100
    assert logclean.max_logs({"max_logs": 30}) == 30
    for bad in ("30", 0, -1, 2.5, None, True):
        assert logclean.max_logs({"max_logs": bad}) == 100
