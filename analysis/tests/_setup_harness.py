"""A fake HoverAim release on 127.0.0.1 and a temp home, for driving packaging/setup/hoveraim-setup.sh.

Nothing here touches the real home, OpenTabletDriver or systemd: HOME is a temp folder, systemctl is a stand-in first
on PATH, downloads come from a local HTTP server, and answers come from a file named by HOVERAIM_TTY. Every run gets
its own session (no controlling terminal), so /dev/tty can't be opened and nothing can wait for a real keyboard.
"""
from __future__ import annotations

import functools
import hashlib
import http.server
import importlib.util
import json
import os
import stat
import subprocess
import threading
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SETUP = ROOT / "packaging" / "setup"
VERSIONS = ("0.1.9", "0.2.0", "0.2.1")


def load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "packaging" / f"{name}.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def exe(p: Path, body: str) -> Path:
    p.write_text("#!/bin/sh\n" + body + "\n")
    p.chmod(p.stat().st_mode | stat.S_IEXEC)
    return p


def tool_body(ver: str) -> str:
    """A stand-in hoveraim: answers --version and completion the way the real one does."""
    return (f'case "$1" in --version) echo "hoveraim {ver}";; completion) echo "# completion for $2";; esac\n'
            "exit 0")


class _Handler(http.server.SimpleHTTPRequestHandler):
    latest = "0.2.0"
    offline = False

    def do_GET(self):  # noqa: N802
        if self.offline:
            self.send_error(503)
            return
        if self.path.rstrip("/") == "/latest":
            self.send_response(302)
            self.send_header("Location", f"https://github.com/zNyash/hoveraim/releases/tag/v{self.latest}")
            self.end_headers()
            return
        super().do_GET()

    def do_HEAD(self):  # noqa: N802
        self.do_GET()

    def log_message(self, *a):
        pass


class Box:
    """One temp home plus the fake release server."""

    def __init__(self, tmp: Path):
        self.tmp = tmp
        self.rel = tmp / "rel"
        self.home = tmp / "home dir ü"
        self.home.mkdir()
        self.fake = tmp / "fakebin"
        self.fake.mkdir()
        self.calls = tmp / "systemctl.calls"
        exe(self.fake / "systemctl", f'echo "$*" >> "{self.calls}"\n'
                                     'case "$*" in *is-active*) [ -n "${OTD_ACTIVE:-}" ] && exit 0 || exit 3;; esac\n'
                                     "exit 0")
        self.system_path = ["/usr/bin", "/bin"]
        self.boot = load("bootstrap")
        for ver in VERSIONS:
            self._release(ver)
        handler = type("H", (_Handler,), {})
        self.handler = handler
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(handler, directory=str(self.rel)))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.srv = srv
        self.url = f"http://127.0.0.1:{srv.server_address[1]}"

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()

    def _release(self, ver: str):
        d = self.rel / f"v{ver}"
        d.mkdir(parents=True)
        with zipfile.ZipFile(d / "HoverAim.zip", "w") as z:
            z.writestr("HoverAim.dll", f"MZ plugin {ver}")
            z.writestr("metadata.json", '{"Name": "HoverAim", "PluginVersion": "' + ver + '.0"}')
            z.writestr("INSTALL.txt", f"HoverAim {ver}")
        exe(d / "hoveraim-linux-x64", tool_body(ver))
        self.boot.render(ver, d)
        self.boot.write_sums(d)

    # ---- where things go
    @property
    def plugins(self) -> Path:
        return self.home / ".config" / "OpenTabletDriver" / "Plugins"

    @property
    def plugin_dir(self) -> Path:
        return self.plugins / "HoverAim"

    @property
    def tool(self) -> Path:
        return self.home / ".local" / "bin" / "hoveraim"

    @property
    def data(self) -> Path:
        return self.home / ".local" / "share" / "hoveraim"

    @property
    def kept(self) -> Path:
        return self.data / "hoveraim-setup.sh"

    def state(self) -> dict:
        return json.loads((self.data / "install.json").read_text(encoding="utf-8"))

    def plugin_files(self, d: Path | None = None) -> list[str]:
        d = d or self.plugin_dir
        return sorted(p.name for p in d.iterdir()) if d.is_dir() else []

    # ---- setups
    def old_install(self, ver="0.1.9"):
        """An 0.1.9-style install: two DLLs, no version file, uninstall.sh kept, the tool, no install.json."""
        self.plugin_dir.mkdir(parents=True)
        (self.plugin_dir / "HoverAim.Plugin.dll").write_text("MZ old plugin")
        (self.plugin_dir / "HoverAim.Core.dll").write_text("MZ old core")
        self.tool.parent.mkdir(parents=True, exist_ok=True)
        exe(self.tool, tool_body(ver))
        self.data.mkdir(parents=True, exist_ok=True)
        (self.data / "uninstall.sh").write_text("# old uninstaller\n")

    def add_data(self) -> Path:
        logs = self.data / "logs"
        logs.mkdir(parents=True, exist_ok=True)
        f = logs / "2026-12-24_120000.haim"
        f.write_bytes(b"x")
        return f

    def set_latest(self, ver: str):
        self.handler.latest = ver

    def go_offline(self):
        self.handler.offline = True

    def corrupt(self, ver: str, name: str):
        with open(self.rel / f"v{ver}" / name, "ab") as f:
            f.write(b"tampered")

    # ---- runs
    def env(self, extra=None) -> dict:
        path = [str(self.home / ".local" / "bin"), str(self.fake), *self.system_path]
        env = {"HOME": str(self.home), "PATH": os.pathsep.join(path), "LANG": "C.UTF-8",
               "HOVERAIM_BASE_URL": self.url, "HOVERAIM_LATEST_URL": f"{self.url}/latest",
               "TMPDIR": str(self.tmp)}
        env.update(extra or {})
        return env

    def _answers(self, answers):
        if answers is None:
            return {}
        f = self.tmp / "answers.txt"
        f.write_text("".join(a + "\n" for a in answers), encoding="utf-8")
        return {"HOVERAIM_TTY": str(f)}

    def run(self, ver="0.2.0", *args, answers=None, env=None, script: bytes | None = None, cwd=None):
        """The one-line installer: the release's install.sh piped into sh, as `curl ... | sh -s -- ARGS`."""
        script = script if script is not None else (self.rel / f"v{ver}" / "install.sh").read_bytes()
        return self._go(["sh", "-s", "--", *args], script, answers, env, cwd)

    def run_file(self, path: Path, *args, answers=None, env=None):
        """A script file run as `sh FILE ARGS` (the kept copy, or the unzipped manual zip)."""
        return self._go(["sh", str(path), *args], b"", answers, env)

    def _go(self, cmd, stdin, answers, env, cwd=None):
        e = self.env({**self._answers(answers), **(env or {})})
        r = subprocess.run(cmd, input=stdin, capture_output=True, env=e, cwd=cwd or self.tmp, timeout=60,
                           start_new_session=True)
        r.out = r.stdout.decode("utf-8", "replace")
        r.err = r.stderr.decode("utf-8", "replace")
        return r

    def manual_zip(self, ver="0.2.0") -> Path:
        """The release's Linux zip, built by packaging/release_zip.py and unzipped into a folder with a space."""
        rz = load("release_zip")
        dlls = self.tmp / f"dlls-{ver}"
        dlls.mkdir()
        (dlls / "HoverAim.dll").write_text(f"MZ plugin {ver} (zip)")
        (dlls / "metadata.json").write_text('{"Name": "HoverAim", "PluginVersion": "' + ver + '.0"}')
        prog = exe(self.tmp / f"prog-{ver}", tool_body(ver))
        z = rz.make_zip("linux", ver, dlls, prog, self.tmp / "dist")
        out = self.tmp / "Downloads" / f"HoverAim {ver}"
        with zipfile.ZipFile(z) as zf:
            zf.extractall(out)
        for info in zipfile.ZipFile(z).infolist():
            mode = (info.external_attr >> 16) & 0o777
            if mode:
                (out / info.filename).chmod(mode)
        return out


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()
