"""Applying OTD's settings live: console client first, then a restart of the systemd unit or of the daemon
process. Every system call goes through a fake Runner: no test touches real processes or systemd."""
import subprocess
from pathlib import Path

import pytest

from hoveraim.otd_apply import ApplyError
from hoveraim.otd_process import Proc, Runner, apply_live, console_client, find_daemons, ux_running

SETTINGS = Path("/home/ann/.config/OpenTabletDriver/settings.json")
DAEMON = Proc(100, "OpenTabletDrive", "/usr/lib/opentabletdriver/OpenTabletDriver.Daemon",
              ["/usr/lib/opentabletdriver/OpenTabletDriver.Daemon"])
WIN_DAEMON = Proc(200, "OpenTabletDriver.Daemon", r"C:\OTD\OpenTabletDriver.Daemon.exe")


class Fake:
    """A scripted machine. procs: process lists returned one after another (the last one repeats)."""

    def __init__(self, platform="linux", procs=([],), which=None, results=None, exists=(), env=None):
        self.calls, self.kills, self.spawns, self.slept = [], [], [], 0.0
        self._procs = list(procs)
        self._which = which or {}
        self._results = results or {}
        self._exists = set(exists)
        self.runner = Runner(run=self.run, which=self._which.get, processes=self.processes, kill=self.kill,
                             spawn=self.spawns.append, sleep=self.sleep, platform=platform,
                             exists=lambda p: p in self._exists, env=env or {})

    def run(self, args, timeout=None):
        self.calls.append(list(args))
        for key, res in self._results.items():
            if list(args[:len(key)]) == list(key):
                if isinstance(res, BaseException):
                    raise res
                rc, out = res
                return subprocess.CompletedProcess(args, rc, out, "")
        return subprocess.CompletedProcess(args, 1, "", "")

    def processes(self):
        return self._procs.pop(0) if len(self._procs) > 1 else self._procs[0]

    def kill(self, pid, force):
        self.kills.append((pid, force))

    def sleep(self, s):
        self.slept += s


IS_ACTIVE = ("systemctl", "--user", "is-active", "opentabletdriver.service")
RESTART = ("systemctl", "--user", "restart", "opentabletdriver.service")


def test_live_client_called_with_settings_path():
    f = Fake(procs=[[DAEMON]], which={"otd": "/usr/bin/otd", "systemctl": "/usr/bin/systemctl"},
             results={("/usr/bin/otd",): (0, "")})
    assert apply_live(SETTINGS, f.runner) == "applied live"
    assert ["/usr/bin/otd", "loadsettings", str(SETTINGS)] in f.calls
    assert f.kills == [] and f.spawns == []


def test_console_client_linux_falls_back_to_the_package_path():
    f = Fake(exists={"/usr/lib/opentabletdriver/OpenTabletDriver.Console"})
    assert console_client(f.runner) == ["/usr/lib/opentabletdriver/OpenTabletDriver.Console"]
    assert console_client(Fake().runner) is None


def test_console_client_windows_beside_the_daemon():
    f = Fake(platform="win32", procs=[[WIN_DAEMON]], exists={r"C:\OTD\OpenTabletDriver.Console.exe"})
    assert console_client(f.runner) == [r"C:\OTD\OpenTabletDriver.Console.exe"]
    g = Fake(platform="win32", env={"LOCALAPPDATA": r"C:\Users\ann\AppData\Local"},
             exists={r"C:\Users\ann\AppData\Local\OpenTabletDriver\OpenTabletDriver.Console.exe"})
    assert console_client(g.runner) == [r"C:\Users\ann\AppData\Local\OpenTabletDriver\OpenTabletDriver.Console.exe"]


def test_systemd_restart_when_client_fails():
    f = Fake(procs=[[DAEMON]], which={"otd": "/usr/bin/otd", "systemctl": "/usr/bin/systemctl"},
             results={("/usr/bin/otd",): (1, ""), IS_ACTIVE: (0, "active\n"), RESTART: (0, "")})
    assert apply_live(SETTINGS, f.runner) == "restarted the OTD service"
    assert list(RESTART) in f.calls
    assert f.kills == [] and f.spawns == []


def test_systemd_restart_when_client_times_out():
    f = Fake(procs=[[DAEMON]], which={"otd": "/usr/bin/otd", "systemctl": "/usr/bin/systemctl"},
             results={("/usr/bin/otd",): subprocess.TimeoutExpired("otd", 15), IS_ACTIVE: (0, "active\n"),
                      RESTART: (0, "")})
    assert apply_live(SETTINGS, f.runner) == "restarted the OTD service"


def test_process_restart_when_no_systemd():
    # no console client, no systemd unit: SIGTERM the daemon, wait for it to go, start the same command again
    f = Fake(procs=[[DAEMON], [DAEMON], []], which={"systemctl": "/usr/bin/systemctl"},
             results={IS_ACTIVE: (3, "inactive\n")})
    assert apply_live(SETTINGS, f.runner) == "restarted the OTD daemon"
    assert f.kills == [(100, False)]
    assert f.spawns == [["/usr/lib/opentabletdriver/OpenTabletDriver.Daemon"]]


def test_process_restart_forces_a_daemon_that_ignores_sigterm():
    f = Fake()
    f.processes = lambda: [] if (100, True) in f.kills else [DAEMON]  # only SIGKILL stops it
    f.runner.processes = f.processes
    assert apply_live(SETTINGS, f.runner) == "restarted the OTD daemon"
    assert f.kills == [(100, False), (100, True)]
    assert f.slept <= 6.5
    assert len(f.spawns) == 1


def test_process_that_will_not_stop_is_not_started_twice():
    f = Fake(procs=[[DAEMON]])
    with pytest.raises(ApplyError):
        apply_live(SETTINGS, f.runner)
    assert f.spawns == []


def test_windows_force_after_polite_close_times_out():
    f = Fake(platform="win32", procs=[[WIN_DAEMON]] * 23 + [[]])
    assert apply_live(SETTINGS, f.runner) == "restarted the OTD daemon"
    assert ["taskkill", "/PID", "200"] in f.calls
    assert not any("/F" in c for c in f.calls)  # the polite close never forces
    assert f.kills == [(200, True)]
    assert f.spawns == [[r"C:\OTD\OpenTabletDriver.Daemon.exe"]]


def test_windows_no_second_daemon_when_one_reappears():
    again = Proc(201, "OpenTabletDriver.Daemon", r"C:\OTD\OpenTabletDriver.Daemon.exe")
    f = Fake(platform="win32", procs=[[WIN_DAEMON], [WIN_DAEMON], [], [again]],
             results={("taskkill",): (0, "")})
    assert apply_live(SETTINGS, f.runner) == "restarted the OTD daemon"
    assert f.kills == [] and f.spawns == []


def test_windows_never_touches_other_processes():
    ux = Proc(300, "OpenTabletDriver.UX.Wpf", r"C:\OTD\OpenTabletDriver.UX.Wpf.exe")
    f = Fake(platform="win32", procs=[[ux, WIN_DAEMON], [ux], [ux]], results={("taskkill",): (0, "")})
    apply_live(SETTINGS, f.runner)
    assert all(c[:3] != ["taskkill", "/PID", "300"] for c in f.calls)
    assert all(pid != 300 for pid, _ in f.kills)


def test_not_running_returns_not_running():
    f = Fake(procs=[[]], which={"otd": "/usr/bin/otd", "systemctl": "/usr/bin/systemctl"},
             results={IS_ACTIVE: (3, "inactive\n")})
    assert apply_live(SETTINGS, f.runner) == "not running"
    assert not any(c[0] == "/usr/bin/otd" for c in f.calls) and f.spawns == []


def test_every_route_failing_raises():
    f = Fake(procs=[[]], which={"systemctl": "/usr/bin/systemctl"},
             results={IS_ACTIVE: (0, "active\n"), RESTART: (1, "")})
    with pytest.raises(ApplyError):
        apply_live(SETTINGS, f.runner)


def test_daemon_found_by_name_exe_or_command():
    dotnet = Proc(5, "dotnet", "/usr/share/dotnet/dotnet",
                  ["dotnet", "/usr/lib/opentabletdriver/OpenTabletDriver.Daemon.dll"])
    script = Proc(6, "otd-daemon", "/usr/bin/bash", ["/bin/sh", "/usr/bin/otd-daemon"])
    other = Proc(7, "bash", "/usr/bin/bash", ["bash"])
    gui = Proc(8, "OpenTabletDrive", "/usr/lib/opentabletdriver/OpenTabletDriver.UX.Gtk", None)
    f = Fake(procs=[[dotnet, script, other, gui]])
    assert [p.pid for p in find_daemons(f.runner)] == [5, 6]
    assert ux_running(f.runner)
    assert not ux_running(Fake(procs=[[dotnet]]).runner)


def test_programs_that_merely_name_otd_are_never_the_daemon():
    decoys = [Proc(10, "vim", "/usr/bin/vim", ["vim", "/usr/bin/otd-daemon"]),
              Proc(11, "man", "/usr/bin/man", ["man", "otd-daemon"]),
              Proc(12, "less", "/usr/bin/less", ["less", "/usr/lib/opentabletdriver/OpenTabletDriver.Daemon.dll"]),
              Proc(13, "code", "/usr/bin/code", ["code", "OpenTabletDriver.UX.Gtk"])]
    f = Fake(procs=[decoys])
    assert find_daemons(f.runner) == [] and not ux_running(f.runner)
    assert apply_live(SETTINGS, f.runner) == "not running"
    assert f.kills == [] and f.spawns == []


def test_daemon_run_by_dotnet_or_a_wrapper_script_is_found():
    f = Fake(procs=[[Proc(5, "dotnet", "/usr/share/dotnet/dotnet",
                          ["/usr/bin/dotnet", "/usr/lib/opentabletdriver/OpenTabletDriver.Daemon.dll"]),
                     Proc(6, "sh", "/usr/bin/dash", ["/bin/sh", "/usr/bin/otd-daemon"])]])
    assert [p.pid for p in find_daemons(f.runner)] == [5, 6]


def test_failed_service_restart_never_falls_back_to_killing_its_daemon():
    f = Fake(procs=[[DAEMON]], which={"otd": "/usr/bin/otd", "systemctl": "/usr/bin/systemctl"},
             results={("/usr/bin/otd",): (1, ""), IS_ACTIVE: (0, "active\n"), RESTART: (1, "")})
    with pytest.raises(ApplyError) as e:
        apply_live(SETTINGS, f.runner)
    msg = str(e.value)
    assert "systemctl --user restart opentabletdriver.service" in msg and "written" in msg
    assert f.kills == [] and f.spawns == []
    assert not any(c[0] == "taskkill" for c in f.calls)
