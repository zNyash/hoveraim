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


# ---------- offering the update ----------

class _Calls:
    def __init__(self, result=None):
        self.calls, self.result = [], result

    def __call__(self, *a, **k):
        self.calls.append((a, k))
        return self.result


def _kept(tmp_path, name="hoveraim-setup.sh"):
    (tmp_path / name).write_text("echo fake\n")
    return tmp_path / name


def _offer(tmp_path, answer="", code=0, platform="linux"):
    import subprocess
    out, asked = [], []
    run = _Calls(subprocess.CompletedProcess([], code))
    popen = _Calls()

    def ask(q):
        asked.append(q)
        return answer

    rc = update.offer("0.2.3", "0.2.2", ask=ask, run=run, popen=popen, data_dir=tmp_path, platform=platform,
                      out=out.append)
    return rc, out, asked, run, popen


def test_offer_prints_the_prompt_and_runs_the_kept_copy_on_enter(tmp_path):
    kept = _kept(tmp_path)
    rc, out, asked, run, popen = _offer(tmp_path, answer="")
    assert rc == 0
    assert out[0] == f"HoverAim 0.2.3 is out (you have 0.2.2): {TAG}"
    assert asked == ["Update now? [Y/n] "]
    assert run.calls[0][0][0] == ["sh", str(kept), "--update", "--yes"]
    assert out[-1] == "Updated to 0.2.3. Run that again."
    assert not popen.calls


def test_offer_no_carries_on(tmp_path):
    _kept(tmp_path)
    for answer in ("n", "No"):
        rc, out, asked, run, popen = _offer(tmp_path, answer=answer)
        assert rc is None and not run.calls and not popen.calls


def test_offer_failed_update_carries_on(tmp_path):
    _kept(tmp_path)
    rc, out, asked, run, popen = _offer(tmp_path, code=1)
    assert rc is None
    assert out[-1] == "The update didn't finish (see above). Your current version still works."


def test_offer_windows_hands_off_to_the_bat(tmp_path):
    bat = _kept(tmp_path, "hoveraim-setup.bat")
    rc, out, asked, run, popen = _offer(tmp_path, platform="win32")
    assert rc == 0 and not run.calls
    args, kw = popen.calls[0]
    assert args[0] == [str(bat), "-Update", "-Yes"]
    assert kw["creationflags"] & 0x10  # CREATE_NEW_CONSOLE
    assert out[-1] == "Updating to 0.2.3 in a new window. Run that again when it's done."


def test_offer_without_kept_copy_only_tells(tmp_path):
    rc, out, asked, run, popen = _offer(tmp_path)
    assert rc is None and not asked and not run.calls and not popen.calls
    assert out == ["HoverAim 0.2.3 is out (you have 0.2.2). To update, run the install line again: "
                   "https://github.com/zNyash/hoveraim#install"]


def test_maybe_offer_update_never_raises(monkeypatch):
    monkeypatch.setattr(update, "should_check", lambda *a, **k: True)
    monkeypatch.setattr(update, "osu_running", lambda *a, **k: False)

    def boom(*a, **k):
        raise RuntimeError("kaboom")
    monkeypatch.setattr(update, "fetch_latest", boom)
    assert update.maybe_offer_update("tune") is None


def test_maybe_offer_update_checks_once_a_day_and_offers(monkeypatch, _own_data_dir):
    monkeypatch.setattr(update, "should_check", lambda *a, **k: True)
    monkeypatch.setattr(update, "osu_running", lambda *a, **k: False)
    fetches, offers = [], []
    monkeypatch.setattr(update, "fetch_latest", lambda: fetches.append(1) or "9.0.0")
    monkeypatch.setattr(update, "offer", lambda latest, current, **k: offers.append(latest) or 0)
    assert update.maybe_offer_update("tune") == 0
    assert update.maybe_offer_update("tune") is None  # checked already today
    assert fetches == [1] and offers == ["9.0.0"]


def test_maybe_offer_update_offline_records_nothing(monkeypatch, _own_data_dir):
    from hoveraim import paths
    monkeypatch.setattr(update, "should_check", lambda *a, **k: True)
    monkeypatch.setattr(update, "osu_running", lambda *a, **k: False)
    monkeypatch.setattr(update, "fetch_latest", lambda: None)
    assert update.maybe_offer_update("tune") is None
    assert not (paths.data_dir() / "update-check.json").exists()


def test_main_skips_update_for_completion_and_help(monkeypatch, capsys):
    from hoveraim import cli
    seen = []
    monkeypatch.setattr(update, "maybe_offer_update", lambda cmd: seen.append(cmd))
    assert cli.main(["completion", "bash"]) == 0
    for argv in (["-h"], ["--version"], ["tune", "-h"]):
        with pytest.raises(SystemExit):
            cli.main(argv)
    assert seen == []


def test_main_stops_after_an_update(monkeypatch, capsys):
    from hoveraim import cli
    seen = []
    monkeypatch.setattr(update, "maybe_offer_update", lambda cmd: seen.append(cmd) or 0)
    monkeypatch.setattr(cli, "_presets", lambda args: pytest.fail("the command ran after updating"))
    assert cli.main(["presets"]) == 0
    assert seen == ["presets"]


def test_menu_offers_once_at_the_start(monkeypatch):
    from hoveraim import menu
    seen = []
    monkeypatch.setattr(update, "maybe_offer_update", lambda cmd: seen.append(cmd) or 0)
    assert menu.run_menu(dispatch=lambda argv: pytest.fail("ran a command"),
                         input_fn=lambda q: pytest.fail("showed the menu")) == 0
    assert seen == ["menu"]


def test_doctor_check_lines():
    c = update.doctor_check(fetch=lambda: "0.9.0", current="0.2.2")
    assert (c.name, c.ok) == ("Updates", None)
    assert c.detail == "HoverAim 0.9.0 is out (you have 0.2.2): https://github.com/zNyash/hoveraim/releases/tag/v0.9.0"
    c = update.doctor_check(fetch=lambda: "0.2.2", current="0.2.2")
    assert (c.ok, c.detail) == (True, "on the newest version (0.2.2)")
    c = update.doctor_check(fetch=lambda: None, current="0.2.2")
    assert (c.ok, c.detail) == (True, "couldn't check (offline?)")
