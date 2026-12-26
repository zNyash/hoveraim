"""Writing a tuned preset into OpenTabletDriver's settings file: only the four HoverAim sliders change, a backup
comes first, the write is atomic, and --undo steps back one apply at a time. Everything happens in tmp_path."""
import copy
import json
import os
from datetime import datetime, timedelta

import pytest

from hoveraim import otd_apply
from hoveraim.otd_apply import FILTER_PATH, SLIDERS, ApplyError, backups, read_back, undo, write_preset

T0 = datetime(2026, 12, 26, 21, 5, 0)


def _filter(enable, settings):
    return {"Path": FILTER_PATH, "Settings": [{"Property": k, "Value": v} for k, v in settings.items()],
            "Enable": enable}


def _otd(prediction=True):
    return {
        "Profiles": [
            {"Tablet": "Wacom CTL-472",
             "OutputMode": {"Path": "OpenTabletDriver.Desktop.Output.AbsoluteMode", "Settings": [], "Enable": True},
             "Filters": [{"Path": "HoverAim.Plugin.HoverAimLogger", "Settings": [], "Enable": True},
                         _filter(True, {"ShakeSmoothingHz": 6.0, "SpeedRelease": 0.2, "BrakingWeight": 4.0,
                                        "StreamSteadiness": 0.3, "PredictionEnabled": prediction,
                                        "PredictionMs": 3.0, "LogFilteredOutput": True})]},
            {"Tablet": "Huion H420",  # the filter is there but off, and has never saved Stream steadiness
             "Filters": [_filter(False, {"ShakeSmoothingHz": 9.0, "SpeedRelease": 0.5, "BrakingWeight": 0.0,
                                         "PredictionEnabled": False})]},
            {"Tablet": "XP-Pen G430", "Filters": [{"Path": "Other.Filter", "Settings": [{"Property": "X", "Value": 1}],
                                                   "Enable": True}]},
        ],
        "LockUsableAreaDisplay": True,
    }


PRESET = {"ShakeSmoothingHz": 3.25, "SpeedRelease": 0.57, "BrakingWeight": 0.0, "StreamSteadiness": 0.22,
          "BrakingRefAccel": 20000.0, "PredictionEnabled": False, "PredictionMs": 0.0, "GapResetMs": 25.0}


@pytest.fixture
def otd(tmp_path):
    d = tmp_path / "OpenTabletDriver"
    d.mkdir()
    p = d / "settings.json"
    p.write_text(json.dumps(_otd(), indent=2))
    return p


def _values(entry):
    return {s["Property"]: s["Value"] for s in entry["Settings"]}


def _strip_sliders(doc):
    doc = copy.deepcopy(doc)
    for prof in doc["Profiles"]:
        for f in prof.get("Filters") or []:
            if f.get("Path") == FILTER_PATH:
                f["Settings"] = [s for s in f["Settings"] if s["Property"] not in SLIDERS]
    return doc


def test_only_the_four_sliders_change(otd):
    before = json.loads(otd.read_text())
    backup, tablets = write_preset(otd, PRESET, T0)
    after = json.loads(otd.read_text())
    assert tablets == ["Wacom CTL-472", "Huion H420"]
    assert _strip_sliders(after) == _strip_sliders(before)  # Enable, prediction, other profiles: all as they were
    for prof in after["Profiles"][:2]:
        (entry,) = [f for f in prof["Filters"] if f["Path"] == FILTER_PATH]
        v = _values(entry)
        assert {k: v[k] for k in SLIDERS} == {k: PRESET[k] for k in SLIDERS}
    assert after["Profiles"][1]["Filters"][0]["Enable"] is False
    assert _values(after["Profiles"][0]["Filters"][1])["PredictionEnabled"] is True  # prediction is the player's
    assert json.loads(backup.read_text()) == before


def test_read_back_lists_each_tablet(otd):
    write_preset(otd, PRESET, T0)
    got = read_back(otd)
    assert [t for t, _ in got] == ["Wacom CTL-472", "Huion H420"]
    assert got[0][1] == {k: PRESET[k] for k in SLIDERS}


def test_backup_written_and_ten_kept(otd):
    for i in range(12):
        write_preset(otd, dict(PRESET, ShakeSmoothingHz=1.0 + i), T0 + timedelta(seconds=i))
    bs = backups(otd)
    assert len(bs) == 10
    assert bs[0].name == "settings.hoveraim-backup-2026-12-26_210511.json"  # newest first
    assert all(b.parent == otd.parent for b in bs)


def test_same_second_backups_do_not_overwrite(otd):
    a, _ = write_preset(otd, PRESET, T0)
    b, _ = write_preset(otd, dict(PRESET, SpeedRelease=1.0), T0)
    assert a != b and a.exists() and b.exists()
    assert backups(otd)[0] == b


def test_bad_json_writes_nothing(otd):
    otd.write_text("{not json")
    with pytest.raises(ApplyError):
        write_preset(otd, PRESET, T0)
    assert otd.read_text() == "{not json"
    assert backups(otd) == [] and sorted(p.name for p in otd.parent.iterdir()) == ["settings.json"]


def test_missing_settings_writes_nothing(tmp_path):
    p = tmp_path / "OpenTabletDriver" / "settings.json"
    with pytest.raises(ApplyError) as e:
        write_preset(p, PRESET, T0)
    assert "settings" in str(e.value)
    assert not p.parent.exists() or list(p.parent.iterdir()) == []


def test_no_filter_entry_explains(otd):
    doc = _otd()
    doc["Profiles"] = [doc["Profiles"][2]]
    otd.write_text(json.dumps(doc))
    with pytest.raises(ApplyError) as e:
        write_preset(otd, PRESET, T0)
    assert "HoverAim Filter" in str(e.value) and "Filters" in str(e.value)
    assert backups(otd) == []


def test_undo_steps_back_one_apply_at_a_time(otd):
    original = json.loads(otd.read_text())

    def shake():
        return read_back(otd)[0][1]["ShakeSmoothingHz"]
    for i, hz in enumerate((1.0, 2.0, 3.0)):
        write_preset(otd, dict(PRESET, ShakeSmoothingHz=hz), T0 + timedelta(seconds=i))
    assert shake() == 3.0
    assert undo(otd, T0 + timedelta(seconds=10)) is not None
    assert shake() == 2.0
    undo(otd, T0 + timedelta(seconds=11))
    assert shake() == 1.0
    undo(otd, T0 + timedelta(seconds=12))
    assert json.loads(otd.read_text()) == original
    assert undo(otd, T0 + timedelta(seconds=13)) is None  # nothing left to undo
    assert json.loads(otd.read_text()) == original
    assert any(".hoveraim-undone-" in b.name for b in backups(otd))


def test_a_new_apply_starts_the_undo_chain_again(otd):
    write_preset(otd, dict(PRESET, ShakeSmoothingHz=1.0), T0)
    write_preset(otd, dict(PRESET, ShakeSmoothingHz=2.0), T0 + timedelta(seconds=1))
    undo(otd, T0 + timedelta(seconds=2))  # back to 1.0
    write_preset(otd, dict(PRESET, ShakeSmoothingHz=5.0), T0 + timedelta(seconds=3))
    undo(otd, T0 + timedelta(seconds=4))
    assert read_back(otd)[0][1]["ShakeSmoothingHz"] == 1.0
    undo(otd, T0 + timedelta(seconds=5))
    assert read_back(otd)[0][1]["ShakeSmoothingHz"] == 6.0  # the original


def test_nothing_to_undo(otd):
    assert undo(otd, T0) is None
    assert json.loads(otd.read_text()) == _otd()


def test_atomic_write_keeps_old_file_on_failure(otd, monkeypatch):
    before = otd.read_text()

    def boom(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(otd_apply.os, "replace", boom)
    with pytest.raises(ApplyError):
        write_preset(otd, PRESET, T0)
    assert otd.read_text() == before
    assert sorted(p.name for p in otd.parent.iterdir()) == ["settings.json"]  # no temp file, no stray backup


def test_written_file_keeps_its_permissions(otd):
    if os.name != "posix":
        pytest.skip("POSIX file modes")
    otd.chmod(0o644)
    write_preset(otd, PRESET, T0)
    assert otd.stat().st_mode & 0o777 == 0o644


def _undo_to_the_end(otd, start):
    n = 0
    while undo(otd, start + timedelta(seconds=n)) is not None:
        n += 1
        assert n < 50
    return n


@pytest.mark.parametrize("applies,undos", [(10, 1), (12, 3)])
def test_the_original_settings_stay_restorable(otd, applies, undos):
    original = json.loads(otd.read_text())
    for i in range(applies):
        write_preset(otd, dict(PRESET, ShakeSmoothingHz=1.0 + i), T0 + timedelta(seconds=i))
    for k in range(undos):
        assert undo(otd, T0 + timedelta(minutes=1, seconds=k)) is not None
    assert len(backups(otd)) <= 10
    _undo_to_the_end(otd, T0 + timedelta(minutes=5))
    assert json.loads(otd.read_text()) == original


def test_pruning_drops_undone_copies_before_backups(otd):
    for i in range(9):
        write_preset(otd, dict(PRESET, ShakeSmoothingHz=1.0 + i), T0 + timedelta(seconds=i))
    undo(otd, T0 + timedelta(minutes=1))  # 8 backups + 2 undone copies = 10
    write_preset(otd, PRESET, T0 + timedelta(minutes=2))  # one too many: an undone copy goes, not a backup
    names = [b.name for b in backups(otd)]
    assert len(names) == 10
    assert sum("-backup-" in n for n in names) == 9
