"""hoveraim record starts tosu when it isn't running, and stops only the tosu it started."""
import asyncio
import os
import signal
import socket
import sys
import time
from pathlib import Path

import pytest

from hoveraim import recorder

pytestmark = pytest.mark.skipif(os.name != "posix", reason="Linux process behaviour (shell-script fakes, signals)")
from hoveraim.recorder import find_tosu, port_open, run_record


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _fake_tosu(folder: Path, port: int, live_s: float = 60.0, delay_s: float = 0.3) -> Path:
    """A stand-in for tosu: listens on `port` after `delay_s`, exits after `live_s`. Writes its pid and cwd."""
    folder.mkdir(parents=True, exist_ok=True)
    exe = folder / "tosu"
    exe.write_text(f"""#!{sys.executable}
import os, socket, time
open("pid", "w").write(str(os.getpid()))
open("cwd", "w").write(os.getcwd())
print("fake tosu says hi", flush=True)
time.sleep({delay_s})
s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
s.bind(("127.0.0.1", {port})); s.listen(8)
end = time.time() + {live_s}
s.settimeout(0.1)
while time.time() < end:
    try:
        c, _ = s.accept(); c.close()
    except OSError:
        pass
""")
    exe.chmod(0o755)
    return exe


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    # a zombie still answers kill(0); check its state
    try:
        return Path(f"/proc/{pid}/stat").read_text().split()[2] != "Z"
    except FileNotFoundError:
        return False


def _short_recorder(seconds=0.3, seen=None):
    async def fake_record(url, directory):
        if seen is not None:
            seen.append(url)
        await asyncio.sleep(seconds)
    return fake_record


def _forever_recorder():
    async def fake_record(url, directory):
        await asyncio.sleep(3600)
    return fake_record


def _interrupting_recorder():
    async def fake_record(url, directory):
        await asyncio.sleep(0.2)
        os.kill(os.getpid(), signal.SIGINT)  # what Ctrl+C does
        await asyncio.sleep(3600)
    return fake_record


# --- finding tosu -------------------------------------------------------------------------------------------

def test_find_tosu_order(tmp_path):
    flag, env_exe, on_path, fallback = (tmp_path / n for n in ("flag", "env", "path", "opt"))
    for p in (flag, env_exe, on_path, fallback):
        p.write_text("")
        p.chmod(0o755)
    which = lambda name: str(on_path) if name == "tosu" else None  # noqa: E731
    env = {"HOVERAIM_TOSU": str(env_exe)}
    assert find_tosu(flag, env=env, which=which, fallback=fallback) == flag
    assert find_tosu(None, env=env, which=which, fallback=fallback) == env_exe
    assert find_tosu(None, env={}, which=which, fallback=fallback) == on_path
    assert find_tosu(None, env={}, which=lambda n: None, fallback=fallback) == fallback
    assert find_tosu(None, env={}, which=lambda n: None, fallback=tmp_path / "missing") is None


def test_find_tosu_explicit_flag_that_does_not_exist_is_not_found(tmp_path):
    fallback = tmp_path / "opt"
    fallback.write_text("")
    fallback.chmod(0o755)
    assert find_tosu(tmp_path / "nope", env={}, which=lambda n: None, fallback=fallback) is None


def test_no_tosu_installed_waits_for_one_started_by_something_else(tmp_path, capsys):
    # osu-winello starts tosu with osu!: record keeps retrying instead of giving up
    port = _free_port()
    seen = []
    rc = run_record(f"ws://127.0.0.1:{port}/websocket/v2", tmp_path / "plays", recorder=_short_recorder(seen=seen),
                    env={}, which=lambda n: None, fallback=tmp_path / "opt-tosu", log_path=tmp_path / "tosu.log")
    out = capsys.readouterr().out
    assert rc == 0 and seen == [f"ws://127.0.0.1:{port}/websocket/v2"]
    assert "tosu not installed" in out and "HOVERAIM_TOSU" in out and str(tmp_path / "opt-tosu") in out
    assert f"waiting for a running tosu (e.g. started with osu! by osu-winello) on 127.0.0.1:{port}" in out
    assert "starting tosu" not in out and not (tmp_path / "tosu.log").exists()


def test_explicit_tosu_that_does_not_exist_is_an_error(tmp_path, capsys):
    port = _free_port()
    rc = run_record(f"ws://127.0.0.1:{port}/websocket/v2", tmp_path / "plays", tosu=tmp_path / "nope",
                    recorder=_short_recorder(), env={}, which=lambda n: None, fallback=tmp_path / "opt-tosu",
                    log_path=tmp_path / "tosu.log")
    out = capsys.readouterr().out
    assert rc == 1 and str(tmp_path / "nope") in out and "--tosu" in out
    assert len(out.strip().splitlines()) == 1


# --- already running -----------------------------------------------------------------------------------------

def test_already_running_records_without_launching(tmp_path, capsys):
    port = _free_port()
    srv = socket.socket()
    srv.bind(("127.0.0.1", port))
    srv.listen(1)
    try:
        exe = _fake_tosu(tmp_path / "tosu-dir", _free_port())
        seen = []
        rc = run_record(f"ws://127.0.0.1:{port}/websocket/v2", tmp_path / "plays", tosu=exe,
                        recorder=_short_recorder(seen=seen), log_path=tmp_path / "tosu.log")
    finally:
        srv.close()
    assert rc == 0
    assert seen == [f"ws://127.0.0.1:{port}/websocket/v2"]
    assert not (tmp_path / "tosu-dir" / "pid").exists()
    assert "starting tosu" not in capsys.readouterr().out


def test_no_tosu_flag_never_launches(tmp_path):
    port = _free_port()
    exe = _fake_tosu(tmp_path / "tosu-dir", port)
    rc = run_record(f"ws://127.0.0.1:{port}/websocket/v2", tmp_path / "plays", launch=False, tosu=exe,
                    recorder=_short_recorder(), log_path=tmp_path / "tosu.log")
    assert rc == 0
    assert not (tmp_path / "tosu-dir" / "pid").exists()


# --- launching -----------------------------------------------------------------------------------------------

def test_launches_waits_for_port_records_then_stops_it(tmp_path, capsys):
    port = _free_port()
    folder = tmp_path / "tosu-dir"
    exe = _fake_tosu(folder, port, delay_s=0.5)
    connected = []

    async def rec(url, directory):
        connected.append(port_open("127.0.0.1", port))
        await asyncio.sleep(0.2)

    log = tmp_path / "logs" / "tosu.log"
    rc = run_record(f"ws://127.0.0.1:{port}/websocket/v2", tmp_path / "plays", tosu=exe, recorder=rec, log_path=log)
    assert rc == 0
    assert connected == [True]  # recording began only once the port was up
    assert (folder / "cwd").read_text() == str(folder)
    assert "fake tosu says hi" in log.read_text()
    pid = int((folder / "pid").read_text())
    assert not _alive(pid)
    out = capsys.readouterr().out
    assert "starting tosu" in out and "recording" in out
    assert "fake tosu says hi" not in out


def test_ctrl_c_stops_the_tosu_we_started(tmp_path):
    port = _free_port()
    folder = tmp_path / "tosu-dir"
    exe = _fake_tosu(folder, port)
    rc = run_record(f"ws://127.0.0.1:{port}/websocket/v2", tmp_path / "plays", tosu=exe,
                    recorder=_interrupting_recorder(), log_path=tmp_path / "tosu.log")
    assert rc == 0
    assert not _alive(int((folder / "pid").read_text()))


def test_ctrl_c_leaves_the_users_tosu_alone(tmp_path):
    import subprocess

    port = _free_port()
    folder = tmp_path / "users-tosu"
    exe = _fake_tosu(folder, port, delay_s=0)
    user_proc = subprocess.Popen([str(exe)], cwd=folder)
    try:
        deadline = time.time() + 5
        while not port_open("127.0.0.1", port) and time.time() < deadline:
            time.sleep(0.05)
        rc = run_record(f"ws://127.0.0.1:{port}/websocket/v2", tmp_path / "plays", tosu=exe,
                        recorder=_interrupting_recorder(), log_path=tmp_path / "tosu.log")
        assert rc == 0
        assert user_proc.poll() is None
    finally:
        user_proc.kill()
        user_proc.wait()


def test_tosu_we_started_dying_while_recording_exits_non_zero(tmp_path, capsys):
    port = _free_port()
    exe = _fake_tosu(tmp_path / "tosu-dir", port, live_s=0.5, delay_s=0.1)
    t0 = time.time()
    rc = run_record(f"ws://127.0.0.1:{port}/websocket/v2", tmp_path / "plays", tosu=exe,
                    recorder=_forever_recorder(), log_path=tmp_path / "tosu.log")
    assert rc != 0
    assert time.time() - t0 < 10
    assert "tosu exited" in capsys.readouterr().out


def test_port_never_comes_up_times_out_and_stops_tosu(tmp_path, capsys):
    port = _free_port()
    folder = tmp_path / "tosu-dir"
    exe = _fake_tosu(folder, port, delay_s=30)
    rc = run_record(f"ws://127.0.0.1:{port}/websocket/v2", tmp_path / "plays", tosu=exe,
                    recorder=_short_recorder(), log_path=tmp_path / "tosu.log", wait_s=1.0)
    assert rc != 0
    out = capsys.readouterr().out
    assert str(port) in out and "tosu.log" in out
    assert not _alive(int((folder / "pid").read_text()))


def test_tosu_dying_before_port_opens_fails_fast(tmp_path, capsys):
    folder = tmp_path / "tosu-dir"
    folder.mkdir()
    exe = folder / "tosu"
    exe.write_text(f"#!{sys.executable}\nraise SystemExit(3)\n")
    exe.chmod(0o755)
    t0 = time.time()
    rc = run_record(f"ws://127.0.0.1:{_free_port()}/websocket/v2", tmp_path / "plays", tosu=exe,
                    recorder=_short_recorder(), log_path=tmp_path / "tosu.log", wait_s=15)
    assert rc != 0
    assert time.time() - t0 < 5
    assert "tosu exited" in capsys.readouterr().out


def test_cli_passes_flags_through(monkeypatch, tmp_path):
    from hoveraim import cli

    got = {}

    def fake_run_record(url, directory, **kw):
        got.update(url=url, directory=directory, **kw)
        return 0

    monkeypatch.setattr(recorder, "run_record", fake_run_record)
    assert cli.main(["record", "--tosu", str(tmp_path / "t"), "--out", str(tmp_path)]) == 0
    assert got["tosu"] == tmp_path / "t" and got["launch"] is True and got["url"] == recorder.DEFAULT_URL
    assert cli.main(["record", "--no-tosu"]) == 0
    assert got["launch"] is False


def test_cli_returns_run_record_exit_code(monkeypatch):
    from hoveraim import cli

    monkeypatch.setattr(recorder, "run_record", lambda url, directory, **kw: 1)
    assert cli.main(["record"]) == 1


@pytest.mark.parametrize("url,expected", [
    ("ws://127.0.0.1:24050/websocket/v2", ("127.0.0.1", 24050)),
    ("ws://localhost:9999", ("localhost", 9999)),
    ("ws://127.0.0.1/websocket/v2", ("127.0.0.1", 80)),
])
def test_host_port_from_url(url, expected):
    assert recorder.host_port(url) == expected


def test_sigterm_also_stops_the_tosu_we_started(tmp_path):
    port = _free_port()
    folder = tmp_path / "tosu-dir"
    exe = _fake_tosu(folder, port)

    async def rec(url, directory):
        await asyncio.sleep(0.2)
        os.kill(os.getpid(), signal.SIGTERM)
        await asyncio.sleep(3600)

    before = signal.getsignal(signal.SIGTERM)
    rc = run_record(f"ws://127.0.0.1:{port}/websocket/v2", tmp_path / "plays", tosu=exe, recorder=rec,
                    log_path=tmp_path / "tosu.log")
    assert rc == 0
    assert not _alive(int((folder / "pid").read_text()))
    assert signal.getsignal(signal.SIGTERM) is before
