"""Tab-completion scripts built from the argparse tree."""
import shutil
import subprocess
import sys

import pytest

from hoveraim import cli, completion

SHELLS = ("bash", "zsh", "fish", "powershell")
VISIBLE = [n for _, n, _ in cli.COMMANDS]


@pytest.mark.parametrize("shell", SHELLS)
def test_completion_contains_visible_commands_only(shell):
    s = completion.script(shell, cli.build_parser())
    for name in VISIBLE:
        assert name in s, (shell, name)
    for word in ("--no-braking", "--no-stream-steadiness", "--preset", "--undo", "balanced", "responsive", "stable",
                 "fish", "powershell"):
        assert (word.lstrip("-") if shell == "fish" else word) in s, (shell, word)
    import re
    assert not re.search(r"(?<![\w-])(?<!-l )fit(?![\w-])", s), shell  # the option --fit is fine
    assert not re.search(r"(?<![\w-])analyze(?![\w-])", s), shell


# On Windows "bash" on PATH is usually the WSL launcher (no Linux inside), not a bash to check scripts with.
WSL_BASH = "bash on Windows is the WSL launcher, not a real bash"


def test_unknown_shell_is_refused():
    with pytest.raises(ValueError):
        completion.script("tcsh", cli.build_parser())


@pytest.mark.parametrize("shell,check", [("bash", ["bash", "-n"]), ("fish", ["fish", "-n"]), ("zsh", ["zsh", "-n"])])
def test_completion_scripts_parse(shell, check, tmp_path):
    if shell == "bash" and sys.platform == "win32":
        pytest.skip(WSL_BASH)
    if not shutil.which(check[0]):
        pytest.skip(f"{check[0]} not installed")
    f = tmp_path / f"hoveraim.{shell}"
    f.write_text(completion.script(shell, cli.build_parser()))
    r = subprocess.run(check + [str(f)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_bash_completion_offers_commands_and_presets(tmp_path):
    if sys.platform == "win32":
        pytest.skip(WSL_BASH)
    if not shutil.which("bash"):
        pytest.skip("bash not installed")
    f = tmp_path / "c.bash"
    f.write_text(completion.script("bash", cli.build_parser()))

    def complete(*words):
        line = " ".join(("hoveraim",) + words)
        script = (f"source {f}\nCOMP_WORDS=(hoveraim {' '.join(repr(w) for w in words)})\n"
                  f"COMP_CWORD={len(words)}\nCOMP_LINE='{line}'\n_hoveraim\nprintf '%s\\n' \"${{COMPREPLY[@]}}\"\n")
        return subprocess.run(["bash", "-c", script], capture_output=True, text=True).stdout.split()
    assert complete("tu") == ["tune"]
    assert sorted(complete("apply", "")) == sorted(["balanced", "responsive", "stable", "--undo", "--fit",
                                                     "--fits-dir", "--otd-settings", "-h", "--help"])
    assert complete("tune", "--preset", "ba") == ["balanced"]
    assert "--no-braking" in complete("tune", "--no")


def test_completion_command_prints_the_script(capsys):
    assert cli.main(["completion", "fish"]) == 0
    assert "complete -c hoveraim" in capsys.readouterr().out
