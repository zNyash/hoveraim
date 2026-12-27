"""The committed Rust fixtures must still say what today's Python readers say."""
import json
import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "oracle"))
import make_fixtures  # noqa: E402


def test_committed_fixtures_match_the_python_readers():
    assert make_fixtures.check() == []


def test_check_reports_a_changed_expectation(tmp_path):
    with_result = [p for p in sorted(make_fixtures.FIXTURES.glob("*/*.json")) if "expected" in json.loads(p.read_text("utf-8"))]
    if not with_result:
        pytest.skip("no cases yet")
    case = with_result[0]
    copy = tmp_path / case.parent.name
    shutil.copytree(case.parent, copy)
    target = copy / case.name
    data = json.loads(target.read_text("utf-8"))
    data["expected"] = {"changed": True}
    target.write_text(json.dumps(data), encoding="utf-8")
    problems = make_fixtures.check(tmp_path)
    assert any(f"{case.parent.name}/{case.stem}" in line for line in problems)


def test_check_reports_nothing_for_an_empty_folder(tmp_path):
    assert make_fixtures.check(tmp_path) == []
