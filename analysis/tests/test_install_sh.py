"""packaging/setup/hoveraim-setup.sh: the one interactive Linux installer (install, update, add the tool, uninstall).

Runs against a fake release on 127.0.0.1 and a temp HOME (see _setup_harness.py). Answers come from a file named by
HOVERAIM_TTY, read the way the script reads /dev/tty under `curl ... | sh`.
"""
import os
import shutil
import subprocess

import pytest

from _setup_harness import SETUP, Box, exe, tool_body

pytestmark = pytest.mark.skipif(os.name != "posix" or not shutil.which("curl"),
                                reason="the sh installer needs a POSIX shell and curl")

TOOL_Q = "Install the hoveraim tool too?"
UPDATE_Q = "Update now? [Y/n]"
DATA_Q = "Also delete your logs, tunes and settings in"


@pytest.fixture
def box(tmp_path):
    b = Box(tmp_path)
    yield b
    b.close()


def ok(r):
    assert r.returncode == 0, r.out + r.err
    return r


# ---- first install

def test_first_install_plugin_only_by_default(box):
    r = ok(box.run("0.2.0", answers=[""]))
    assert TOOL_Q in r.out and "[y/N]" in r.out and "(about 70 MB)" in r.out
    assert box.plugin_files() == ["HoverAim.dll", "hoveraim-version.txt", "metadata.json"]
    assert (box.plugin_dir / "HoverAim.dll").read_text() == "MZ plugin 0.2.0"
    assert (box.plugin_dir / "hoveraim-version.txt").read_text().strip() == "0.2.0"
    assert '"PluginVersion": "0.2.0.0"' in (box.plugin_dir / "metadata.json").read_text()  # OTD's Plugin Manager shows it
    assert not box.tool.exists()
    st = box.state()
    assert st["tool"] is False and st["version"] == "0.2.0" and st["plugins"] == str(box.plugins)
    assert box.kept.is_file()
    assert "HoverAim Filter" in r.out


def test_first_install_with_tool(box):
    r = ok(box.run("0.2.0", answers=["y"]))
    assert (box.plugin_dir / "HoverAim.dll").is_file()
    assert box.tool.is_file() and os.access(box.tool, os.X_OK)
    assert box.state()["tool"] is True
    assert (box.home / ".config" / "fish" / "completions" / "hoveraim.fish").read_text() == "# completion for fish\n"
    assert (box.home / ".local" / "share" / "bash-completion" / "completions" / "hoveraim").is_file()
    assert "hoveraim tune" in r.out


def test_first_install_writes_the_kept_copy_from_the_release(box):
    ok(box.run("0.2.0", answers=["n"]))
    assert box.kept.read_bytes() == (box.rel / "v0.2.0" / "install.sh").read_bytes()


def test_systemd_service_restarted_after_plugin_change(box):
    ok(box.run("0.2.0", answers=["n"], env={"OTD_ACTIVE": "1"}))
    assert "restart opentabletdriver" in box.calls.read_text()


def test_no_systemd_service_says_restart(box):
    r = ok(box.run("0.2.0", answers=["n"]))
    assert "restart opentabletdriver" not in (box.calls.read_text() if box.calls.exists() else "")
    assert "Restart OpenTabletDriver" in r.out


def test_xdg_folders_are_honoured(box):
    cfg, data = box.tmp / "xdg cfg", box.tmp / "xdg data"
    ok(box.run("0.2.0", answers=["y"], env={"XDG_CONFIG_HOME": str(cfg), "XDG_DATA_HOME": str(data)}))
    assert (cfg / "OpenTabletDriver" / "Plugins" / "HoverAim" / "HoverAim.dll").is_file()
    assert (data / "hoveraim" / "install.json").is_file() and (data / "hoveraim" / "hoveraim-setup.sh").is_file()
    assert (cfg / "fish" / "completions" / "hoveraim.fish").is_file()
    assert (data / "bash-completion" / "completions" / "hoveraim").is_file()


def test_local_bin_not_on_path_is_explained(box):
    box_path = [str(box.fake), *box.system_path]
    r = ok(box.run("0.2.0", answers=["y"], env={"PATH": os.pathsep.join(box_path)}))
    assert "not on your PATH" in r.out


# ---- updates

def test_update_keeps_tool(box):
    ok(box.run("0.2.0", answers=["y"]))
    r = ok(box.run("0.2.1", answers=[""]))
    assert "Installed: plugin 0.2.0, hoveraim tool 0.2.0" in r.out
    assert "Update available: 0.2.1. " + UPDATE_Q in r.out
    assert (box.plugin_dir / "HoverAim.dll").read_text() == "MZ plugin 0.2.1"
    assert "hoveraim 0.2.1" in subprocess.run([str(box.tool), "--version"], capture_output=True, text=True).stdout
    assert box.state()["tool"] is True and box.state()["version"] == "0.2.1"
    assert box.kept.read_bytes() == (box.rel / "v0.2.1" / "install.sh").read_bytes()


def test_update_does_not_add_tool(box):
    ok(box.run("0.2.0", answers=["n"]))
    r = ok(box.run("0.2.1", answers=["y"]))
    assert "Installed: plugin 0.2.0 (hoveraim tool not installed)" in r.out
    assert (box.plugin_dir / "HoverAim.dll").read_text() == "MZ plugin 0.2.1"
    assert not box.tool.exists() and box.state()["tool"] is False


def test_update_declined_shows_the_menu(box):
    ok(box.run("0.2.0", answers=["n"]))
    r = ok(box.run("0.2.1", answers=["n", "q"]))
    assert "1  Reinstall" in r.out and "2  Add the hoveraim tool" in r.out and "3  Uninstall" in r.out
    assert (box.plugin_dir / "HoverAim.dll").read_text() == "MZ plugin 0.2.0"


def test_up_to_date_menu_reinstall(box):
    ok(box.run("0.2.0", answers=["y"]))
    (box.plugin_dir / "HoverAim.dll").write_text("broken")
    r = ok(box.run("0.2.0", answers=["1"]))
    assert UPDATE_Q not in r.out
    assert "2  Add the hoveraim tool" not in r.out  # the tool is already there
    assert (box.plugin_dir / "HoverAim.dll").read_text() == "MZ plugin 0.2.0"
    assert box.tool.is_file()


def test_menu_adds_the_tool(box):
    ok(box.run("0.2.0", answers=["n"]))
    r = ok(box.run("0.2.0", answers=["2"]))
    assert box.tool.is_file() and box.state()["tool"] is True
    assert "hoveraim tune" in r.out


def test_menu_offers_the_plugin_when_only_the_tool_is_left(box):
    ok(box.run("0.2.0", answers=["y"]))
    ok(box.run("0.2.0", answers=["3", "2"]))  # uninstall the plugin only
    assert not box.plugin_dir.exists() and box.tool.is_file()
    r = ok(box.run("0.2.0", answers=["2"]))
    assert "Installed: hoveraim tool 0.2.0 (plugin not installed)" in r.out
    assert "2  Install the plugin" in r.out
    assert (box.plugin_dir / "HoverAim.dll").is_file()


def test_old_two_dll_install_migrated(box):
    """Review Focus 1: a 0.1.9 install ends with one DLL, the tool updated, install.json, the kept copy."""
    box.old_install()
    r = ok(box.run("0.2.0", answers=[""]))
    assert "Installed: plugin (an older version), hoveraim tool 0.1.9" in r.out
    assert UPDATE_Q in r.out
    assert box.plugin_files() == ["HoverAim.dll", "hoveraim-version.txt", "metadata.json"]
    assert "hoveraim 0.2.0" in subprocess.run([str(box.tool), "--version"], capture_output=True, text=True).stdout
    assert box.state() == {"plugins": str(box.plugins), "tool": True, "version": "0.2.0"}
    assert not (box.data / "uninstall.sh").exists() and box.kept.is_file()


def test_old_install_migrated_without_a_terminal(box):
    box.old_install()
    ok(box.run("0.2.0"))
    assert box.plugin_files() == ["HoverAim.dll", "hoveraim-version.txt", "metadata.json"]
    assert box.state()["tool"] is True


def test_portable_plugins_remembered(box):
    """Review Focus 4: --plugins once, then bare runs update and uninstall that folder, not the default one."""
    portable = box.tmp / "OTD portable" / "userdata" / "Plugins"
    ok(box.run("0.2.0", "--plugins", str(portable), answers=["n"]))
    assert (portable / "HoverAim" / "HoverAim.dll").is_file() and not box.plugins.exists()
    assert box.state()["plugins"] == str(portable)
    ok(box.run("0.2.1", answers=["y"]))
    assert (portable / "HoverAim" / "HoverAim.dll").read_text() == "MZ plugin 0.2.1"
    assert not box.plugins.exists()
    ok(box.run_file(box.kept, answers=["3", "2"]))
    assert not (portable / "HoverAim").exists() and portable.is_dir()


def test_relative_plugins_path_is_remembered_as_absolute(box):
    """A relative --plugins is resolved against where it was typed, so later runs from elsewhere use that folder."""
    portable = box.tmp / "portable" / "Plugins"
    ok(box.run("0.2.0", "--plugins", "portable/Plugins", answers=["n"], cwd=box.tmp))
    assert (portable / "HoverAim" / "HoverAim.dll").is_file()
    assert box.state()["plugins"] == str(portable)
    ok(box.run("0.2.1", "--update", cwd=box.home))
    assert (portable / "HoverAim" / "HoverAim.dll").read_text() == "MZ plugin 0.2.1"
    assert not (box.home / "portable").exists()


def test_plugins_argument_naming_the_hoveraim_folder(box):
    portable = box.tmp / "P"
    ok(box.run("0.2.0", "--plugins", str(portable / "HoverAim"), answers=["n"]))
    assert (portable / "HoverAim" / "HoverAim.dll").is_file()
    assert not (portable / "HoverAim" / "HoverAim").exists()


def test_stray_copy_removed(box):
    """Review Focus 5: a copy in Plugins/HoverAim-0.1.9 (as OTD's Plugin Manager names it) is removed, with a note."""
    stray = box.plugins / "HoverAim-0.1.9"
    stray.mkdir(parents=True)
    (stray / "HoverAim.Plugin.dll").write_text("MZ")
    (stray / "HoverAim.Core.dll").write_text("MZ")
    other = box.plugins / "SomeOtherPlugin"
    other.mkdir()
    (other / "Other.dll").write_text("MZ")
    r = ok(box.run("0.2.0", answers=["n"]))
    assert not stray.exists()
    assert str(stray) in r.out and "twice" in r.out
    assert (other / "Other.dll").is_file()
    assert (box.plugin_dir / "HoverAim.dll").is_file()


def test_stray_copy_with_other_files_keeps_them(box):
    stray = box.plugins / "Mixed"
    stray.mkdir(parents=True)
    (stray / "HoverAim.dll").write_text("MZ")
    (stray / "notes.txt").write_text("mine")
    ok(box.run("0.2.0", answers=["n"]))
    assert not (stray / "HoverAim.dll").exists() and (stray / "notes.txt").is_file()


# ---- answers

@pytest.mark.parametrize("answer", [" Y ", "yes", "YES", "y\r"])
def test_answers_tolerate_case_and_space(box, answer):
    """Review Focus 3: stray spaces and capitals take the expected branch."""
    ok(box.run("0.2.0", answers=[answer]))
    assert box.tool.is_file()


@pytest.mark.parametrize("answer", ["", " n", "No", "whatever"])
def test_other_answers_take_the_default(box, answer):
    ok(box.run("0.2.0", answers=[answer]))
    assert not box.tool.exists() and (box.plugin_dir / "HoverAim.dll").is_file()


def test_empty_answer_to_update_means_yes(box):
    ok(box.run("0.2.0", answers=["n"]))
    ok(box.run("0.2.1", answers=[" "]))
    assert (box.plugin_dir / "HoverAim.dll").read_text() == "MZ plugin 0.2.1"


def test_bad_menu_choice_quits_without_changes(box):
    ok(box.run("0.2.0", answers=["y"]))
    before = {p: p.read_bytes() for p in [box.plugin_dir / "HoverAim.dll", box.tool, box.data / "install.json"]}
    r = ok(box.run("0.2.0", answers=["7", "x"]))
    assert r.out.count("Choose") == 2
    assert "Nothing was changed" in r.out
    assert {p: p.read_bytes() for p in before} == before


def test_bad_menu_choice_then_a_good_one(box):
    ok(box.run("0.2.0", answers=["n"]))
    ok(box.run("0.2.0", answers=["9", " 2 "]))
    assert box.tool.is_file()


def test_menu_quit_and_end_of_input_change_nothing(box):
    ok(box.run("0.2.0", answers=["n"]))
    r = ok(box.run("0.2.0", answers=["Q"]))
    assert "Nothing was changed" in r.out
    r = ok(box.run("0.2.0", answers=[]))
    assert "Nothing was changed" in r.out and (box.plugin_dir / "HoverAim.dll").is_file()


# ---- uninstall from the menu

def test_uninstall_tool_only(box):
    ok(box.run("0.2.0", answers=["y"]))
    data = box.add_data()
    r = ok(box.run("0.2.0", answers=["3", "1", ""]))
    assert "1  The hoveraim tool only" in r.out and "2  The plugin only" in r.out and "3  Both" in r.out
    assert DATA_Q in r.out
    assert not box.tool.exists()
    assert not (box.home / ".config" / "fish" / "completions" / "hoveraim.fish").exists()
    assert (box.plugin_dir / "HoverAim.dll").is_file() and data.is_file()
    assert box.state()["tool"] is False and box.kept.is_file()
    assert "run the same line again" in r.out


def test_uninstall_plugin_only(box):
    ok(box.run("0.2.0", answers=["y"]))
    data = box.add_data()
    r = ok(box.run("0.2.0", answers=["3", "2"]))
    assert DATA_Q not in r.out  # the tool still uses the data
    assert not box.plugin_dir.exists() and box.tool.is_file() and data.is_file()
    assert box.state()["tool"] is True and box.kept.is_file()


def test_uninstall_both_keeps_data(box):
    ok(box.run("0.2.0", answers=["y"]))
    data = box.add_data()
    r = ok(box.run("0.2.0", answers=["3", "3", "n"]))
    assert DATA_Q in r.out
    assert not box.plugin_dir.exists() and not box.tool.exists()
    assert data.is_file()
    assert not box.kept.exists() and not (box.data / "install.json").exists()


def test_uninstall_both_delete_data_on_yes(box):
    ok(box.run("0.2.0", answers=["y"]))
    box.add_data()
    ok(box.run("0.2.0", answers=["3", "3", "y"]))
    assert not box.data.exists()
    assert (box.home / ".local" / "share").is_dir()


def test_uninstall_tool_only_delete_data_keeps_the_installer(box):
    ok(box.run("0.2.0", answers=["y"]))
    box.add_data()
    ok(box.run("0.2.0", answers=["3", "1", "yes"]))
    assert not (box.data / "logs").exists()
    assert box.kept.is_file() and box.state()["tool"] is False  # the plugin is still installed


def test_data_question_when_last_part_removed(box):
    ok(box.run("0.2.0", answers=["n"]))  # plugin only: the Logger's logs are the data
    data = box.add_data()
    r = ok(box.run("0.2.0", answers=["3", "2", ""]))
    assert DATA_Q in r.out
    assert not box.plugin_dir.exists() and data.is_file()
    assert not box.kept.exists() and not (box.data / "install.json").exists()


def test_uninstall_everything_without_data_removes_the_data_folder(box):
    ok(box.run("0.2.0", answers=["y"]))
    r = ok(box.run("0.2.0", answers=["3", "3"]))
    assert DATA_Q not in r.out  # nothing to delete
    assert not box.data.exists()


def test_uninstall_from_the_kept_copy(box):
    ok(box.run("0.2.0", answers=["y"]))
    box.add_data()
    ok(box.run_file(box.kept, answers=["3", "3", "y"]))
    assert not box.data.exists() and not box.plugin_dir.exists() and not box.tool.exists()


# ---- no terminal

def test_no_terminal_never_prompts_or_removes(box):
    r = ok(box.run("0.2.0"))
    assert TOOL_Q not in r.out
    assert (box.plugin_dir / "HoverAim.dll").is_file() and not box.tool.exists()
    ok(box.run("0.2.0", "--tool"))
    box.add_data()
    r = ok(box.run("0.2.1"))  # update: the tool stays and is updated
    assert UPDATE_Q not in r.out
    assert (box.plugin_dir / "HoverAim.dll").read_text() == "MZ plugin 0.2.1"
    assert "hoveraim 0.2.1" in subprocess.run([str(box.tool), "--version"], capture_output=True, text=True).stdout
    r = ok(box.run("0.2.1"))  # up to date: nothing changes, nothing is removed
    assert "up to date" in r.out
    assert box.tool.is_file() and (box.data / "logs").is_dir()


def test_no_terminal_installs_a_missing_plugin(box):
    ok(box.run("0.2.0", answers=["y"]))
    ok(box.run("0.2.0", "--uninstall", "plugin"))
    ok(box.run("0.2.0"))
    assert (box.plugin_dir / "HoverAim.dll").is_file() and box.tool.is_file()


def test_unreadable_tty_file_counts_as_no_terminal(box):
    r = ok(box.run("0.2.0", env={"HOVERAIM_TTY": str(box.tmp / "missing")}))
    assert TOOL_Q not in r.out and (box.plugin_dir / "HoverAim.dll").is_file()


# ---- flags

def test_flags(box):
    ok(box.run("0.2.0", "--no-tool", answers=["y"]))  # the flag wins, no question
    assert not box.tool.exists()
    r = ok(box.run("0.2.0", "--tool", answers=[]))
    assert box.tool.is_file()
    r = ok(box.run("0.2.1", "--update", answers=["n"]))
    assert UPDATE_Q not in r.out
    assert (box.plugin_dir / "HoverAim.dll").read_text() == "MZ plugin 0.2.1" and box.tool.is_file()
    box.add_data()
    r = ok(box.run("0.2.1", "--uninstall", "tool", answers=["y"]))
    assert DATA_Q not in r.out
    assert not box.tool.exists() and (box.data / "logs").is_dir() and box.plugin_dir.is_dir()
    ok(box.run("0.2.1", "--uninstall", "all", "--delete-data"))
    assert not box.plugin_dir.exists() and not box.data.exists()


def test_flag_yes_accepts_every_default(box):
    ok(box.run("0.2.0", "--yes", answers=["y"]))
    assert not box.tool.exists()  # the default is No
    ok(box.run("0.2.1", "--yes", answers=["n"]))
    assert (box.plugin_dir / "HoverAim.dll").read_text() == "MZ plugin 0.2.1"  # the default is Yes


def test_flag_tool_on_an_up_to_date_install_adds_it(box):
    ok(box.run("0.2.0"))
    ok(box.run("0.2.0", "--tool"))
    assert box.tool.is_file() and box.state()["tool"] is True


def test_uninstall_flag_keeps_data_without_delete_data(box):
    ok(box.run("0.2.0", "--tool"))
    box.add_data()
    ok(box.run("0.2.0", "--uninstall", "all"))
    assert (box.data / "logs").is_dir()
    assert not box.kept.exists() and not (box.data / "install.json").exists()


def test_uninstall_flag_on_nothing_installed(box):
    r = ok(box.run("0.2.0", "--uninstall", "all"))
    assert "not installed" in r.out


@pytest.mark.parametrize("args", [["--uninstall"], ["--uninstall", "everything"], ["--bogus"],
                                  ["--delete-data"], ["--tool", "--no-tool"], ["--uninstall", "tool", "--tool"],
                                  ["--version"], ["--plugins"]])
def test_bad_flags_change_nothing(box, args):
    r = box.run("0.2.0", *args)
    assert r.returncode == 2, r.out + r.err
    assert not box.plugins.exists() and not box.data.exists()


def test_help(box):
    r = ok(box.run("0.2.0", "--help"))
    for f in ("--tool", "--no-tool", "--update", "--uninstall", "--delete-data", "--plugins", "--version", "--yes"):
        assert f in r.out


def test_version_flag_installs_that_version(box):
    ok(box.run("0.2.1", "--version", "0.2.0"))
    assert (box.plugin_dir / "HoverAim.dll").read_text() == "MZ plugin 0.2.0"


# ---- the kept copy

def test_kept_copy_updates_to_the_latest_release(box):
    ok(box.run("0.2.0", answers=["y"]))
    box.set_latest("0.2.1")
    r = ok(box.run_file(box.kept, answers=["y"]))
    assert "Update available: 0.2.1" in r.out
    assert (box.plugin_dir / "HoverAim.dll").read_text() == "MZ plugin 0.2.1"
    assert box.kept.read_bytes() == (box.rel / "v0.2.1" / "install.sh").read_bytes()


def test_kept_copy_offline_offers_only_uninstall(box):
    ok(box.run("0.2.0", answers=["y"]))
    box.go_offline()
    r = ok(box.run_file(box.kept, answers=["1"]))
    assert "1  Reinstall" not in r.out and "Add the hoveraim tool" not in r.out
    assert "3  Uninstall" in r.out
    assert (box.plugin_dir / "HoverAim.dll").read_text() == "MZ plugin 0.2.0"
    r = ok(box.run_file(box.kept, answers=["3", "1", "n"]))
    assert not box.tool.exists() and (box.plugin_dir / "HoverAim.dll").is_file()


def test_kept_copy_offline_without_terminal_changes_nothing(box):
    ok(box.run("0.2.0", answers=["y"]))
    box.go_offline()
    r = ok(box.run_file(box.kept))
    assert box.tool.is_file() and (box.plugin_dir / "HoverAim.dll").is_file()
    assert "Nothing was changed" in r.out
    r = box.run_file(box.kept, "--update")
    assert r.returncode == 1


def test_kept_copy_unreachable_latest_url(box):
    ok(box.run("0.2.0", answers=["y"]))
    r = ok(box.run_file(box.kept, answers=["q"], env={"HOVERAIM_LATEST_URL": "http://127.0.0.1:9/latest"}))
    assert "3  Uninstall" in r.out and "1  Reinstall" not in r.out


# ---- the manual zip, offline

def test_manual_zip_installs_offline(box):
    unz = box.manual_zip("0.2.0")
    box.go_offline()
    r = ok(box.run_file(unz / "install.sh", answers=["y"]))
    assert (box.plugin_dir / "HoverAim.dll").read_text() == "MZ plugin 0.2.0 (zip)"
    assert box.tool.is_file()
    assert box.kept.read_bytes() == (unz / "hoveraim-setup.sh").read_bytes()
    assert "HoverAim 0.2.0" in r.out


def test_manual_zip_updates_an_old_install(box):
    box.old_install()
    unz = box.manual_zip("0.2.0")
    ok(box.run_file(unz / "hoveraim-setup.sh", answers=["y"]))
    assert box.plugin_files() == ["HoverAim.dll", "hoveraim-version.txt", "metadata.json"]
    assert not (box.data / "uninstall.sh").exists()


# ---- safety

def test_bad_checksum_changes_nothing(box):
    box.corrupt("0.2.0", "HoverAim.zip")
    r = box.run("0.2.0", answers=["y"])
    assert r.returncode == 1 and "checksum" in r.err
    assert not box.plugins.exists() and not box.tool.exists() and not box.data.exists()


def test_bad_tool_checksum_changes_nothing_on_update(box):
    ok(box.run("0.2.0", answers=["y"]))
    box.corrupt("0.2.1", "hoveraim-linux-x64")
    r = box.run("0.2.1", answers=["y"])
    assert r.returncode == 1
    assert (box.plugin_dir / "HoverAim.dll").read_text() == "MZ plugin 0.2.0"
    assert box.state()["version"] == "0.2.0"


def test_missing_release_changes_nothing(box):
    r = box.run("0.2.0", "--version", "0.0.9")
    assert r.returncode == 1 and not box.plugins.exists()


def test_piped_script_reads_answers_from_tty(box):
    """Review Focus 2: under `cat install.sh | sh` the answers come from the terminal, not from the piped script."""
    script = (box.rel / "v0.2.0" / "install.sh").read_bytes()
    r = ok(box._go(["sh"], script, ["y"], None))  # sh with no arguments reads the script from stdin
    assert box.tool.is_file()
    assert "Unknown option" not in r.err


def test_old_hoveraim_does_not_eat_the_piped_script(box):
    box.tool.parent.mkdir(parents=True)
    exe(box.tool, "cat > /dev/null\necho hoveraim 0.1.3")  # an old build that reads stdin
    r = ok(box.run("0.2.0", answers=["y"]))
    assert "hoveraim tool 0.1.3" in r.out


def test_tool_that_cannot_report_its_version(box):
    box.tool.parent.mkdir(parents=True)
    exe(box.tool, "exit 1")
    r = ok(box.run("0.2.0", answers=["y", "n"]))
    assert "hoveraim tool (version unknown)" in r.out


def test_temp_folder_is_removed(box):
    t = box.tmp / "tmpdir"
    t.mkdir()
    ok(box.run("0.2.0", answers=["y"], env={"TMPDIR": str(t)}))
    assert list(t.iterdir()) == []


def test_the_scripts_are_posix_sh():
    for n in ("hoveraim-setup.sh", "install.sh"):
        r = subprocess.run(["bash", "--posix", "-n", str(SETUP / n)], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        r = subprocess.run(["sh", "-n", str(SETUP / n)], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr


@pytest.mark.skipif(not shutil.which("shellcheck"), reason="shellcheck not installed")
def test_shellcheck():
    r = subprocess.run(["shellcheck", "-s", "sh", str(SETUP / "hoveraim-setup.sh"), str(SETUP / "install.sh")],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout


def test_old_scripts_are_gone():
    root = SETUP.parent
    for p in ("bootstrap/install.sh", "scripts/install.sh", "scripts/uninstall.sh"):
        assert not (root / p).exists(), p


def test_tool_body_is_a_real_stand_in(tmp_path):
    p = exe(tmp_path / "t", tool_body("9.9.9"))
    assert subprocess.run([str(p), "--version"], capture_output=True, text=True).stdout.strip() == "hoveraim 9.9.9"
