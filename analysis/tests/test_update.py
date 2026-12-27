"""hoveraim's update check: the version from GitHub's redirect, once a day, silent offline, and when not to ask.

No test makes a network call: the HEAD request goes through a fake opener."""
import email.message
import json
import urllib.error

import pytest

from hoveraim import update

TAG = "https://github.com/zNyash/hoveraim/releases/tag/v0.2.3"


def _headers(**h):
    m = email.message.Message()
    for k, v in h.items():
        m[k] = v
    return m


def test_parse_version_numbers_and_suffix():
    assert update.parse_version("0.2.10") == (0, 2, 10)
    assert update.parse_version("0.3.0-rc1") is None
    assert update.parse_version("x") is None
    assert update.parse_version("") is None


def test_newer_compares_numbers():
    assert update.newer("0.2.10", "0.2.9") is True
    assert update.newer("0.2.2", "0.2.2") is False
    assert update.newer("0.2.1", "0.2.2") is False  # a dev build ahead of the release
    assert update.newer(None, "0.2.2") is False
    assert update.newer("0.3.0-rc1", "0.2.2") is False


def test_latest_from_redirect():
    assert update.latest_from_redirect(TAG) == "0.2.3"
    assert update.latest_from_redirect("https://github.com/zNyash/hoveraim/releases") is None
    assert update.latest_from_redirect("") is None
    assert update.latest_from_redirect("https://github.com/zNyash/hoveraim/releases/tag/vnope") is None


@pytest.mark.parametrize("exc", [OSError("offline"), TimeoutError("slow"), ValueError("odd")])
def test_fetch_latest_is_silent_on_errors(exc):
    def opener(req, timeout=None):
        raise exc
    assert update.fetch_latest(opener=opener) is None


def test_fetch_latest_reads_location():
    seen = {}

    def redirect(req, timeout=None):
        seen["method"], seen["url"], seen["timeout"] = req.get_method(), req.full_url, timeout
        raise urllib.error.HTTPError(req.full_url, 302, "Found", _headers(Location=TAG), None)

    assert update.fetch_latest(opener=redirect) == "0.2.3"
    assert seen == {"method": "HEAD", "url": update.LATEST_URL, "timeout": 3.0}

    class Resp:
        headers = _headers(Location=TAG)
        url = update.LATEST_URL

        def close(self):
            pass

    assert update.fetch_latest(opener=lambda req, timeout=None: Resp()) == "0.2.3"

    def odd(req, timeout=None):
        raise urllib.error.HTTPError(req.full_url, 302, "Found", _headers(Location="https://example.com/"), None)
    assert update.fetch_latest(opener=odd) is None


def test_due_once_a_day(tmp_path):
    cache = tmp_path / "update-check.json"
    assert update.due(cache, 1000.0) is True
    update.remember(cache, 1000.0, "0.2.3")
    assert json.loads(cache.read_text()) == {"checked_at": 1000.0, "latest": "0.2.3"}
    assert update.due(cache, 1000.0 + 3600) is False
    assert update.due(cache, 1000.0 + 86401) is True
    cache.write_text("not json{")
    assert update.due(cache, 1000.0) is True
    cache.write_text('{"checked_at": "yesterday"}')
    assert update.due(cache, 1000.0) is True
    update.remember(cache, 2000.0, None)  # garbage gets overwritten
    assert update.due(cache, 2000.0 + 60) is False


def _rules(**kw):
    base = dict(settings={}, env={}, tty=True, frozen=True, osu_running=False)
    base.update(kw)
    return base


def test_should_check_rules():
    assert update.should_check("tune", **_rules()) is True
    assert update.should_check("menu", **_rules()) is True
    assert update.should_check("record", **_rules()) is False
    assert update.should_check("completion", **_rules()) is False
    assert update.should_check("tune", **_rules(settings={"auto_update": False})) is False
    assert update.should_check("tune", **_rules(env={"HOVERAIM_NO_UPDATE_CHECK": "1"})) is False
    assert update.should_check("tune", **_rules(tty=False)) is False
    assert update.should_check("tune", **_rules(frozen=False)) is False
    assert update.should_check("tune", **_rules(osu_running=True)) is False


def test_osu_running_looks_for_osu_processes():
    from hoveraim.otd_process import Proc, Runner

    def runner(names, platform="linux"):
        return Runner(processes=lambda: [Proc(i, n, None) for i, n in enumerate(names)], platform=platform,
                      run=lambda *a, **k: (_ for _ in ()).throw(AssertionError("no run on Linux")))

    assert update.osu_running(runner(["bash", "osu!"])) is True
    assert update.osu_running(runner(["OSU!.EXE"])) is True
    assert update.osu_running(runner(["bash", "osu-wine"])) is False

    def broken():
        raise OSError("no /proc")
    assert update.osu_running(Runner(processes=broken, platform="linux")) is False


def test_osu_running_on_windows_asks_tasklist():
    import subprocess

    from hoveraim.otd_process import Runner

    def run(args, timeout=None):
        assert args[0] == "tasklist"
        return subprocess.CompletedProcess(args, 0, '"osu!.exe","1234","Console","1","200,000 K"\r\n', "")

    def none(args, timeout=None):
        return subprocess.CompletedProcess(args, 0, "INFO: No tasks are running which match the criteria.\r\n", "")

    assert update.osu_running(Runner(run=run, platform="win32")) is True
    assert update.osu_running(Runner(run=none, platform="win32")) is False
