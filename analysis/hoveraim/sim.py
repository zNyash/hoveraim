"""The simulator (HoverAim.Sim): finding it, starting it, and getting its output. Found on first use, not at import."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

from .parallel import lower_priority
from .paths import below_normal_kwargs
from .settings import DOTNET_HINT

SIM_ENV = "HOVERAIM_SIM"


def sim_stamp(sim: Path) -> list:
    """Name, size and mtime of the simulator and of every .dll and .json next to it (a rebuild changes them)."""
    sim = Path(sim)
    files = {sim}
    try:
        files |= {f for f in sim.parent.iterdir() if f.suffix.lower() in (".dll", ".json")}
    except OSError:
        pass
    out = []
    for f in sorted(files):
        try:
            st = f.stat()
            out.append([f.name, st.st_size, st.st_mtime_ns])
        except OSError:
            out.append([f.name, None, None])
    return out


def sim_name(platform: str | None = None) -> str:
    return "HoverAim.Sim.exe" if (platform or sys.platform).startswith("win") else "HoverAim.Sim"


SIM_NAME = sim_name()
REPO_SIM = Path(__file__).resolve().parents[2] / "src" / "HoverAim.Sim" / "bin" / "Release" / "net8.0" / SIM_NAME


def find_sim(repo_sim: Path = REPO_SIM, env=None) -> Path | None:
    """The simulator: inside the ready-to-run hoveraim file (sys._MEIPASS/sim), then the repo's build output,
    then $HOVERAIM_SIM. None when there is none."""
    env = os.environ if env is None else env
    cands = []
    if getattr(sys, "frozen", False) and getattr(sys, "_MEIPASS", None):
        cands.append(Path(sys._MEIPASS) / "sim" / SIM_NAME)
    cands.append(Path(repo_sim))
    if env.get(SIM_ENV):
        cands.append(Path(env[SIM_ENV]))
    for c in cands:
        if c.is_file():
            if os.name == "posix" and not os.access(c, os.X_OK):
                try:  # an unpacked bundle can lose the executable bit
                    c.chmod(c.stat().st_mode | 0o111)
                except OSError:
                    pass
            return c
    return None


def sim_start_error(stderr: str) -> str | None:
    """The .NET runtime message when the simulator's error output says the runtime is missing, else None."""
    t = (stderr or "").lower()
    missing = ("you must install" in t and ".net" in t) or ("framework" in t and ("not found" in t or "was not found" in t))
    return DOTNET_HINT if missing else None


def default_sim() -> Path:
    """The simulator to use when none is named: the one find_sim finds, else where the repo build would put it.
    Looked up on each call, so importing this module touches no files."""
    return find_sim() or REPO_SIM


def __getattr__(name: str):
    if name == "DEFAULT_SIM":  # kept for `from hoveraim.sim import DEFAULT_SIM`; computed when asked for
        return default_sim()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


SIM_DTYPE = np.dtype([("t", "<f8"), ("x", "<f4"), ("y", "<f4")])


# ---------- running the simulator ----------

def run_sim(sim_path: Path, log_path: Path, params: dict, t_from: float, t_to: float) -> tuple[np.ndarray, np.ndarray]:
    """One simulator run in its own process (the fit keeps one SimServer per worker instead)."""
    with tempfile.TemporaryDirectory() as d:
        pp, op = Path(d) / "p.json", Path(d) / "o.bin"
        pp.write_text(json.dumps(params))
        subprocess.run([str(sim_path), "--log", str(log_path), "--params", str(pp), "--from", repr(float(t_from)),
                        "--to", repr(float(t_to)), "--out", str(op)], check=True, capture_output=True,
                       **_sim_popen_kwargs())
        a = np.fromfile(op, dtype=SIM_DTYPE)
    return a["t"], np.column_stack([a["x"], a["y"]]).astype(float)


def _sim_child_setup() -> None:
    """In the simulator process before it starts: low priority, and on Linux it dies with the process that
    started it, so an interrupted fit never leaves simulators behind."""
    lower_priority()
    try:
        import ctypes
        import signal
        ctypes.CDLL(None, use_errno=True).prctl(1, signal.SIGKILL)  # PR_SET_PDEATHSIG
    except Exception:  # noqa: BLE001  not Linux: closing stdin still ends it
        pass


def _sim_preexec():
    return _sim_child_setup if os.name == "posix" else None


def _sim_popen_kwargs() -> dict:
    """Low priority for the simulator: nice and die-with-parent on Linux, below-normal class on Windows."""
    return {"preexec_fn": _sim_preexec()} if os.name == "posix" else below_normal_kwargs()


SIM_TIMEOUT_S = 120.0
REBUILD = "rebuild it: dotnet build src/HoverAim.Sim -c Release"


class SimServer:
    """A long-running `HoverAim.Sim --serve` at low priority: reads each log once, runs many parameter sets."""

    def __init__(self, sim_path: Path, out_dir: Path, timeout_s: float = SIM_TIMEOUT_S):
        self.out_dir = Path(out_dir)
        self.timeout_s = timeout_s
        self.n = 0
        self.proc = subprocess.Popen([str(sim_path), "--serve"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     text=True, bufsize=1, **_sim_popen_kwargs())

    def _reply(self, log_path: Path) -> str:
        import select
        try:
            ready, _, _ = select.select([self.proc.stdout], [], [], self.timeout_s)
        except (OSError, ValueError):  # no select on pipes here: wait without a limit
            ready = [self.proc.stdout]
        if not ready:
            self.proc.kill()
            self.proc.wait()
            raise RuntimeError(f"HoverAim.Sim gave no answer in {self.timeout_s:g} s on {log_path}; stopped it")
        reply = self.proc.stdout.readline().strip()
        if reply:
            return reply
        code = self.proc.wait(timeout=10)
        if code == 2:  # its usage error: a simulator from before --serve
            raise RuntimeError(f"HoverAim.Sim does not know --serve (built before it?): {REBUILD}")
        raise RuntimeError(f"HoverAim.Sim exited with code {code} while running {log_path}")

    def run(self, log_path: Path, params: dict, t_from: float, t_to: float) -> tuple[np.ndarray, np.ndarray]:
        self.n += 1
        out = self.out_dir / f"sim-{os.getpid()}-{self.n}.bin"
        req = {"log": str(log_path), "params": params, "from": float(t_from), "to": float(t_to), "out": str(out)}
        try:
            self.proc.stdin.write(json.dumps(req) + "\n")
            self.proc.stdin.flush()
        except (BrokenPipeError, OSError):
            pass  # it has exited: _reply says how
        reply = self._reply(log_path)
        if not reply.startswith("ok"):
            raise RuntimeError(f"HoverAim.Sim could not run {log_path}: {reply.removeprefix('error ').strip()}")
        a = np.fromfile(out, dtype=SIM_DTYPE)
        out.unlink()
        return a["t"], np.column_stack([a["x"], a["y"]]).astype(float)

    def close(self) -> None:
        if self.proc.poll() is None:
            try:
                self.proc.stdin.close()
                self.proc.wait(timeout=5)
            except (OSError, subprocess.TimeoutExpired):
                self.proc.kill()
                self.proc.wait()


def sim_defaults(sim_path: Path | None = None) -> dict:
    sim_path = default_sim() if sim_path is None else sim_path
    return json.loads(subprocess.run([str(sim_path), "--defaults"], check=True, capture_output=True, text=True).stdout)
