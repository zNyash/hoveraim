"""packaging/setup/hoveraim-setup.ps1 and its .bat wrappers: the one interactive Windows installer.

The static checks run everywhere. The runs need Windows PowerShell and only run in CI (the CI environment variable
set): they write the real user PATH in HKCU (with a temp folder, removed again on uninstall), which a developer's own
machine shouldn't get. Everything else is a temp LOCALAPPDATA and APPDATA, and a fake release on 127.0.0.1. The stand-in
hoveraim.exe is compiled with the .NET Framework's csc.exe, which every Windows has.
"""
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from _setup_harness import SETUP, Box

PS1 = SETUP / "hoveraim-setup.ps1"
TOOL_Q = "Install the hoveraim tool too?"
UPDATE_Q = "Update now? [Y/n]"
DATA_Q = "Also delete your logs, tunes and settings in"


# ---- static checks (any OS)

def _code_lines():
    text = PS1.read_bytes().decode("ascii")  # 5.1 may decode the download as Latin-1: ASCII only
    return [l.split("#", 1)[0] for l in text.splitlines()]


def test_ps1_is_ascii_one_block_and_never_exits():
    code = _code_lines()
    body = [l for l in code if l.strip()]
    assert body[0].strip() == "param("
    # after the param block: one script block, so a cut-off download fails to parse and runs nothing
    starts = [i for i, l in enumerate(body) if l.strip() == "& {"]
    assert len(starts) == 1
    assert body[-1].strip() == "} $MyInvocation.MyCommand.Path"
    assert not any(re.search(r"(^|[;{}(]|\|)\s*exit\b", l, re.I) for l in code)  # exit under iex closes the window
    text = PS1.read_text()
    assert "Tls12" in text and "'@VERSION@'" in text and "-UseBasicParsing" in text


def test_ps1_avoids_powershell_7_only_syntax():
    for l in _code_lines():
        assert "??" not in l, l
        assert "-AsHashtable" not in l, l
        assert not re.search(r"\?\s*\S+\s*:\s", l.replace("::", "")), l  # no ternary


def test_ps1_braces_balance():
    # a rough parse check for here, where there is no PowerShell; CI parses it for real
    text = re.sub(r"'[^'\n]*'", "''", PS1.read_text())
    text = re.sub(r'"(?:[^"`\n]|`.)*"', '""', text)
    text = "\n".join(l.split("#", 1)[0] for l in text.splitlines())
    for a, b in ("{}", "()"):
        assert text.count(a) == text.count(b), (a, text.count(a), text.count(b))


def test_ps1_has_every_option_and_its_environment_variable():
    text = PS1.read_text()
    for p in ("$Tool", "$NoTool", "$Update", "$Uninstall", "$DeleteData", "$Plugins", "$Version", "$Yes"):
        assert f"[switch]{p}" in text or f"[string]{p}" in text, p
    for e in ("HOVERAIM_TOOL", "HOVERAIM_UPDATE", "HOVERAIM_UNINSTALL", "HOVERAIM_DELETE_DATA", "HOVERAIM_YES",
              "HOVERAIM_VERSION", "HOVERAIM_PLUGINS", "HOVERAIM_BASE_URL", "HOVERAIM_LATEST_URL", "HOVERAIM_TTY"):
        assert f"$env:{e}" in text, e


def test_ps1_uses_the_spec_wording():
    text = PS1.read_text()
    for s in ("Install the hoveraim tool too? It reads HoverAim''s logs and tunes the filter to your own plays",
              "(about 70 MB). You can add it later.  [y/N]", "Update now? [Y/n]", "1  Reinstall",
              "2  Add the hoveraim tool", "3  Uninstall$ellipsis", "1  The hoveraim tool only", "2  The plugin only",
              "3  Both", "Also delete your logs, tunes and settings in"):
        assert s in text, s


def test_bat_wrappers_are_crlf_ascii_and_match_the_kept_copy():
    text = PS1.read_text()
    m = re.search(r"\$batText = \(@\(\n(.*?)\n    \) -join", text, re.S)
    lines = [re.fullmatch(r"\s*'(.*)',?", l).group(1).replace("''", "'") for l in m.group(1).splitlines()]
    want = ("\r\n".join(lines) + "\r\n").encode("ascii")
    for n in ("hoveraim-setup.bat", "install.bat"):
        raw = (SETUP / n).read_bytes()
        raw.decode("ascii")  # cmd reads .bat files in the OEM code page
        assert raw == want, n
        assert b"\n" not in raw.replace(b"\r\n", b"")  # CRLF only, or cmd mis-parses
        assert b"-ExecutionPolicy Bypass -File" in raw


# ---- runs (Windows, in CI)

win_ci = pytest.mark.skipif(os.name != "nt" or not os.environ.get("CI"),
                            reason="runs the Windows installer for real: Windows CI only (it writes HKCU PATH)")

CSC = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Microsoft.NET" / "Framework64" / "v4.0.30319" / "csc.exe"


class WinBox(Box):
    def __init__(self, tmp: Path):
        super().__init__(tmp)
        prof = tmp / "J\u00f6hn Sm\u00efth"
        self.la = prof / "AppData" / "Local"
        self.ad = prof / "AppData" / "Roaming"
        self.la.mkdir(parents=True)
        self.ad.mkdir(parents=True)
        boot = self.boot
        for ver in ("0.1.9", "0.2.0", "0.2.1"):
            d = self.rel / f"v{ver}"
            src = tmp / f"tool-{ver}.cs"
            src.write_text('class P { static void Main(string[] a) { if (a.Length > 0 && a[0] == "--version") '
                           f'System.Console.WriteLine("hoveraim {ver}"); }} }}')
            subprocess.run([str(CSC), "/nologo", f"/out:{d / 'hoveraim-windows-x64.exe'}", str(src)], check=True)
            boot.write_sums(d)

    @property
    def plugins(self):
        return self.la / "OpenTabletDriver" / "Plugins"

    @property
    def plugin_dir(self):
        return self.plugins / "HoverAim"

    @property
    def data(self):
        return self.la / "HoverAim"

    @property
    def tool(self):
        return self.data / "hoveraim.exe"

    @property
    def kept(self):
        return self.data / "hoveraim-setup.ps1"

    @property
    def lnk(self):
        return self.ad / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "HoverAim.lnk"

    def env(self, extra=None):
        env = dict(os.environ)
        env.pop("PSModulePath", None)  # CI runs us from PowerShell 7; 5.1 needs its own module path
        env.update({"LOCALAPPDATA": str(self.la), "APPDATA": str(self.ad), "HOVERAIM_BASE_URL": self.url,
                    "HOVERAIM_LATEST_URL": f"{self.url}/latest", "HOVERAIM_NO_PAUSE": "1"})
        for k in ("HOVERAIM_TTY", "HOVERAIM_TOOL", "HOVERAIM_UPDATE", "HOVERAIM_UNINSTALL", "HOVERAIM_DELETE_DATA",
                  "HOVERAIM_YES", "HOVERAIM_VERSION", "HOVERAIM_PLUGINS"):
            env.pop(k, None)
        env.update(extra or {})
        return env

    def _ps(self, args, answers, env):
        e = self.env({**self._answers(answers), **(env or {})})
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", *args],
                           capture_output=True, env=e, cwd=self.tmp, timeout=120, stdin=subprocess.DEVNULL)
        r.out = r.stdout.decode("utf-8", "replace")
        r.err = r.stderr.decode("utf-8", "replace")
        return r

    def run(self, ver="0.2.0", *args, answers=None, env=None, script=None):
        """The one-liner, irm | iex. Options go in as environment variables (env=)."""
        assert not args, "irm | iex takes no arguments: use env="
        url = f"{self.url}/v{ver}/install.ps1"
        return self._ps(["-Command", f"irm '{url}' | iex"], answers, env)

    def run_block(self, ver, *args, answers=None, env=None):
        """& ([scriptblock]::Create((irm URL))) -Option ..."""
        url = f"{self.url}/v{ver}/install.ps1"
        return self._ps(["-Command", f"& ([scriptblock]::Create((irm '{url}'))) {' '.join(args)}"], answers, env)

    def run_file(self, path, *args, answers=None, env=None):
        return self._ps(["-File", str(path), *args], answers, env)

    def run_bat(self, path, *args, answers=None, env=None):
        e = self.env({**self._answers(answers), **(env or {})})
        r = subprocess.run(["cmd", "/c", str(path), *args], capture_output=True, env=e, cwd=self.tmp, timeout=120,
                           stdin=subprocess.DEVNULL)
        r.out = r.stdout.decode("utf-8", "replace")
        r.err = r.stderr.decode("utf-8", "replace")
        return r

    def manual_zip(self, ver="0.2.0"):
        import zipfile
        from _setup_harness import load
        rz = load("release_zip")
        dlls = self.tmp / f"dlls-{ver}"
        dlls.mkdir()
        (dlls / "HoverAim.dll").write_text(f"MZ plugin {ver} (zip)")
        (dlls / "metadata.json").write_text('{"Name": "HoverAim", "PluginVersion": "' + ver + '.0"}')
        z = rz.make_zip("windows", ver, dlls, self.rel / f"v{ver}" / "hoveraim-windows-x64.exe", self.tmp / "dist")
        out = self.tmp / "Downloads" / f"Hover Aim {ver}"
        with zipfile.ZipFile(z) as zf:
            zf.extractall(out)
        return out

    def tool_version(self):
        return subprocess.run([str(self.tool), "--version"], capture_output=True, text=True).stdout.strip()

    def path_count(self):
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
            try:
                raw = winreg.QueryValueEx(k, "Path")[0]
            except FileNotFoundError:
                raw = ""
        return sum(1 for p in raw.split(";") if p.rstrip("\\").lower() == str(self.data).lower())


@pytest.fixture
def wbox(tmp_path):
    if not CSC.is_file():
        pytest.skip("no csc.exe to build the stand-in hoveraim.exe")
    b = WinBox(tmp_path)
    yield b
    if b.tool.exists():  # leave no temp folder on the real PATH
        b.run_file(b.kept, "-Uninstall", "all")
    b.close()


def ok(r):
    assert r.returncode == 0, r.out + r.err
    return r


@win_ci
def test_first_install_plugin_only_by_default(wbox):
    r = ok(wbox.run("0.2.0", answers=[""]))
    assert TOOL_Q in r.out
    assert wbox.plugin_files() == ["HoverAim.dll", "hoveraim-version.txt", "metadata.json"]
    assert not wbox.tool.exists() and wbox.state()["tool"] is False
    assert wbox.kept.is_file() and (wbox.data / "hoveraim-setup.bat").is_file()


@win_ci
def test_first_install_with_tool(wbox):
    ok(wbox.run("0.2.0", answers=["y"]))
    assert wbox.tool_version() == "hoveraim 0.2.0"
    assert wbox.lnk.is_file() and wbox.path_count() == 1
    assert wbox.state()["tool"] is True


@win_ci
def test_update_keeps_tool(wbox):
    ok(wbox.run("0.2.0", answers=["y"]))
    r = ok(wbox.run("0.2.1", answers=[""]))
    assert "Installed: plugin 0.2.0, hoveraim tool 0.2.0" in r.out and UPDATE_Q in r.out
    assert (wbox.plugin_dir / "HoverAim.dll").read_text() == "MZ plugin 0.2.1"
    assert wbox.tool_version() == "hoveraim 0.2.1" and wbox.path_count() == 1


@win_ci
def test_update_does_not_add_tool(wbox):
    ok(wbox.run("0.2.0", answers=["n"]))
    ok(wbox.run("0.2.1", answers=["y"]))
    assert (wbox.plugin_dir / "HoverAim.dll").read_text() == "MZ plugin 0.2.1" and not wbox.tool.exists()


@win_ci
def test_old_two_dll_install_migrated(wbox):
    wbox.plugin_dir.mkdir(parents=True)
    (wbox.plugin_dir / "HoverAim.Plugin.dll").write_text("MZ")
    (wbox.plugin_dir / "HoverAim.Core.dll").write_text("MZ")
    wbox.data.mkdir(parents=True)
    shutil.copy(wbox.rel / "v0.1.9" / "hoveraim-windows-x64.exe", wbox.tool)
    (wbox.data / "uninstall.bat").write_text("rem old")
    r = ok(wbox.run("0.2.0", answers=[""]))
    assert "Installed: plugin (an older version), hoveraim tool 0.1.9" in r.out
    assert wbox.plugin_files() == ["HoverAim.dll", "hoveraim-version.txt", "metadata.json"]
    assert wbox.tool_version() == "hoveraim 0.2.0"
    assert wbox.state() == {"plugins": str(wbox.plugins), "tool": True, "version": "0.2.0"}
    assert not (wbox.data / "uninstall.bat").exists() and wbox.kept.is_file()


@win_ci
def test_portable_plugins_remembered(wbox):
    portable = wbox.tmp / "OTD portable" / "userdata" / "Plugins"
    ok(wbox.run("0.2.0", answers=["n"], env={"HOVERAIM_PLUGINS": str(portable)}))
    assert (portable / "HoverAim" / "HoverAim.dll").is_file() and not wbox.plugins.exists()
    ok(wbox.run("0.2.1", answers=["y"]))
    assert (portable / "HoverAim" / "HoverAim.dll").read_text() == "MZ plugin 0.2.1"
    ok(wbox.run_file(wbox.kept, answers=["3", "2"]))
    assert not (portable / "HoverAim").exists()


@win_ci
def test_relative_plugins_path_is_remembered_as_absolute(wbox):
    portable = wbox.tmp / "portable" / "Plugins"
    url = f"{wbox.url}/v0.2.0/install.ps1"
    r = wbox._ps(["-Command", f"Set-Location -LiteralPath '{wbox.tmp}'; "
                  f"& ([scriptblock]::Create((irm '{url}'))) -Plugins portable\\Plugins"], [""], None)
    ok(r)
    assert (portable / "HoverAim" / "HoverAim.dll").is_file()
    assert wbox.state()["plugins"] == str(portable)


@win_ci
def test_stray_copy_removed(wbox):
    stray = wbox.plugins / "HoverAim-0.1.9"
    stray.mkdir(parents=True)
    (stray / "HoverAim.Plugin.dll").write_text("MZ")
    r = ok(wbox.run("0.2.0", answers=["n"]))
    assert not stray.exists() and "twice" in r.out


@win_ci
@pytest.mark.parametrize("answer", [" Y ", "yes"])
def test_answers_tolerate_case_and_space(wbox, answer):
    ok(wbox.run("0.2.0", answers=[answer]))
    assert wbox.tool.is_file()


@win_ci
def test_bad_menu_choice_quits_without_changes(wbox):
    ok(wbox.run("0.2.0", answers=["n"]))
    r = ok(wbox.run("0.2.0", answers=["7", "x"]))
    assert "Nothing was changed" in r.out and not wbox.tool.exists()


@win_ci
def test_uninstall_tool_only(wbox):
    ok(wbox.run("0.2.0", answers=["y"]))
    wbox.add_data()
    r = ok(wbox.run("0.2.0", answers=["3", "1", ""]))
    assert DATA_Q in r.out
    assert not wbox.tool.exists() and not wbox.lnk.exists() and wbox.path_count() == 0
    assert (wbox.data / "logs").is_dir() and (wbox.plugin_dir / "HoverAim.dll").is_file()


@win_ci
def test_uninstall_plugin_only(wbox):
    ok(wbox.run("0.2.0", answers=["y"]))
    r = ok(wbox.run("0.2.0", answers=["3", "2"]))
    assert DATA_Q not in r.out and not wbox.plugin_dir.exists() and wbox.tool.is_file()


@win_ci
def test_uninstall_both_keeps_data(wbox):
    ok(wbox.run("0.2.0", answers=["y"]))
    wbox.add_data()
    ok(wbox.run("0.2.0", answers=["3", "3", "n"]))
    assert (wbox.data / "logs").is_dir() and not wbox.kept.exists() and not wbox.tool.exists()


@win_ci
def test_uninstall_both_delete_data_on_yes(wbox):
    ok(wbox.run("0.2.0", answers=["y"]))
    wbox.add_data()
    ok(wbox.run("0.2.0", answers=["3", "3", "y"]))
    assert not wbox.data.exists() and wbox.path_count() == 0


@win_ci
def test_data_question_when_last_part_removed(wbox):
    ok(wbox.run("0.2.0", answers=["n"]))
    wbox.add_data()
    r = ok(wbox.run("0.2.0", answers=["3", "2", ""]))
    assert DATA_Q in r.out and (wbox.data / "logs").is_dir() and not wbox.kept.exists()


@win_ci
def test_no_terminal_never_prompts_or_removes(wbox):
    r = ok(wbox.run("0.2.0"))
    assert TOOL_Q not in r.out and not wbox.tool.exists()
    ok(wbox.run("0.2.0", env={"HOVERAIM_TOOL": "1"}))
    r = ok(wbox.run("0.2.1"))
    assert UPDATE_Q not in r.out and wbox.tool_version() == "hoveraim 0.2.1"
    r = ok(wbox.run("0.2.1"))
    assert "up to date" in r.out and wbox.tool.is_file()


@win_ci
def test_flags_as_environment_variables(wbox):
    ok(wbox.run("0.2.0", answers=["y"], env={"HOVERAIM_TOOL": "0"}))
    assert not wbox.tool.exists()
    ok(wbox.run("0.2.1", answers=["n"], env={"HOVERAIM_UPDATE": "1", "HOVERAIM_TOOL": "1"}))
    assert wbox.tool_version() == "hoveraim 0.2.1"
    wbox.add_data()
    ok(wbox.run("0.2.1", env={"HOVERAIM_UNINSTALL": "tool"}))
    assert not wbox.tool.exists() and (wbox.data / "logs").is_dir()
    ok(wbox.run("0.2.1", env={"HOVERAIM_UNINSTALL": "all", "HOVERAIM_DELETE_DATA": "1"}))
    assert not wbox.plugin_dir.exists() and not wbox.data.exists()


@win_ci
def test_flags_through_the_scriptblock_form(wbox):
    ok(wbox.run_block("0.2.0", "-Tool"))
    assert wbox.tool.is_file()
    ok(wbox.run_block("0.2.0", "-Uninstall", "all", "-DeleteData"))
    assert not wbox.data.exists()


@win_ci
def test_kept_copy_offline_offers_only_uninstall(wbox):
    ok(wbox.run("0.2.0", answers=["y"]))
    wbox.go_offline()
    r = ok(wbox.run_file(wbox.kept, answers=["1"]))
    assert "1  Reinstall" not in r.out and "3  Uninstall" in r.out


@win_ci
def test_bad_checksum_changes_nothing(wbox):
    wbox.corrupt("0.2.0", "HoverAim.zip")
    r = wbox.run("0.2.0", answers=["y"])
    assert r.returncode != 0 and "checksum" in r.out + r.err
    assert not wbox.plugins.exists() and not wbox.data.exists()


@win_ci
def test_bat_wrapper_runs_setup(wbox):
    unz = wbox.manual_zip("0.2.0")
    wbox.go_offline()
    r = wbox.run_bat(unz / "install.bat", "-Tool")
    assert r.returncode == 0, r.out + r.err
    assert (wbox.plugin_dir / "HoverAim.dll").read_text() == "MZ plugin 0.2.0 (zip)" and wbox.tool.is_file()
    r = wbox.run_bat(wbox.data / "hoveraim-setup.bat", "-Uninstall", "all")
    assert r.returncode == 0, r.out + r.err
    assert not wbox.data.exists() and "cannot find" not in (r.out + r.err).lower()
    r = wbox.run_bat(unz / "install.bat", "-Uninstall", "bogus")
    assert r.returncode == 1
