"""Finding the simulator: frozen bundle, then the repo build, then $HOVERAIM_SIM; a missing .NET runtime is named."""
import os
import sys

import pytest

from hoveraim import fit

posix_only = pytest.mark.skipif(os.name != "posix", reason="Linux process behaviour (fork, nice, shell-script fakes)")


def _exe(d, name):
    d.mkdir(parents=True, exist_ok=True)
    p = d / name
    p.write_text("#!/bin/sh\n")
    p.chmod(0o755)
    return p


def test_frozen_bundle_comes_first(tmp_path, monkeypatch):
    bundled = _exe(tmp_path / "mei" / "sim", fit.SIM_NAME)
    repo = _exe(tmp_path / "repo", fit.SIM_NAME)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path / "mei"), raising=False)
    assert fit.find_sim(repo_sim=repo, env={"HOVERAIM_SIM": str(repo)}) == bundled


def test_not_frozen_uses_the_repo_build_then_the_env(tmp_path, monkeypatch):
    monkeypatch.delattr(sys, "frozen", raising=False)
    repo = _exe(tmp_path / "repo", fit.SIM_NAME)
    env_sim = _exe(tmp_path / "env", "my-sim")
    assert fit.find_sim(repo_sim=repo, env={"HOVERAIM_SIM": str(env_sim)}) == repo
    assert fit.find_sim(repo_sim=tmp_path / "missing", env={"HOVERAIM_SIM": str(env_sim)}) == env_sim
    assert fit.find_sim(repo_sim=tmp_path / "missing", env={}) is None


def test_frozen_without_a_bundled_sim_falls_through(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path / "empty"), raising=False)
    repo = _exe(tmp_path / "repo", fit.SIM_NAME)
    assert fit.find_sim(repo_sim=repo, env={}) == repo


def test_sim_name_per_os():
    assert fit.sim_name("win32") == "HoverAim.Sim.exe"
    assert fit.sim_name("linux") == "HoverAim.Sim"


def test_missing_runtime_message():
    linux = ("You must install or update .NET to run this application.\n\nFramework: 'Microsoft.NETCore.App', "
             "version '8.0.0' (x64)\n.NET location: Not found")
    win = "The framework 'Microsoft.NETCore.App', version '8.0.0' (x64) was not found."
    for text in (linux, win):
        msg = fit.sim_start_error(text)
        assert msg.startswith("HoverAim needs the .NET 8 runtime (OpenTabletDriver needs it too): https://")
    assert fit.sim_start_error("Unhandled exception: boom") is None


@posix_only
def test_fit_command_names_the_runtime_when_the_sim_cannot_start(tmp_path, monkeypatch, capsys):
    sim = tmp_path / "sim"
    sim.write_text("#!/bin/sh\necho 'You must install or update .NET to run this application.' >&2\nexit 150\n")
    sim.chmod(0o755)
    osu = tmp_path / "osu"
    osu.mkdir()
    (osu / "osu!.db").write_bytes(b"")
    from hoveraim.cli import main
    rc = main(["fit", "--sim", str(sim), "--osu", str(osu), "--logs", str(tmp_path / "logs"),
               "--out", str(tmp_path / "r.html"), "--params-out", str(tmp_path / "p.json"),
               "--fits-dir", str(tmp_path / "fits"), "--threads", "1"])
    assert rc == 1
    assert ".NET 8 runtime" in capsys.readouterr().out
