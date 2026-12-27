"""Start-up cost: commands that don't analyse plays must not pull in numpy, scipy or matplotlib."""
import subprocess
import sys

HEAVY = ("numpy", "scipy", "matplotlib")


def _loaded(code: str) -> list[str]:
    """Run code in a fresh interpreter; the heavy libraries it loaded."""
    script = ("import sys\n" + code + "\n"
              f"print('LOADED:' + ','.join(m for m in {HEAVY!r} if m in sys.modules))\n")
    out = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, check=True)
    last = [ln for ln in out.stdout.splitlines() if ln.startswith("LOADED:")][-1]  # after the command's printing
    return [m for m in last[len("LOADED:"):].split(",") if m]


def test_help_does_not_import_numpy():
    assert _loaded("import hoveraim.cli as c\ntry: c.main(['-h'])\nexcept SystemExit: pass") == []


def test_completion_does_not_import_numpy():
    assert _loaded("import hoveraim.cli as c\nc.main(['completion', 'fish'])") == []


def test_subcommand_help_does_not_import_numpy():
    assert _loaded("import hoveraim.cli as c\ntry: c.main(['tune', '-h'])\nexcept SystemExit: pass") == []


def test_history_and_doctor_do_not_import_numpy():
    assert _loaded("import hoveraim.history, hoveraim.doctor") == []


def test_settings_is_numpy_free_and_fit_re_exports_it():
    assert _loaded("import hoveraim.settings") == []
    from hoveraim import fit, settings
    assert fit.PRESETS is settings.PRESETS and fit.DOTNET_HINT == settings.DOTNET_HINT
    assert settings.PRESET_NAMES == tuple(settings.PRESETS)


def test_report_import_skips_matplotlib():
    assert "matplotlib" not in _loaded("import hoveraim.report")


def test_cli_analyze_is_a_patchable_module_attribute(monkeypatch):
    import hoveraim.cli as cli
    assert callable(cli.analyze)
    monkeypatch.setattr(cli, "analyze", lambda *a, **k: "patched")
    assert cli.analyze() == "patched"
