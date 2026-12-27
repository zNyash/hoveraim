"""hoveraim.fit is a façade: every name it ever had still imports, the same object as in the module that owns it."""
import subprocess
import sys

import pytest

NAMES = """BASE_DEFAULTS SEARCH LOG_SEARCH EXTRA_STEPS STOP_WINDOW_MS STOP_SPEED_WINDOW_S PASSTHROUGH LAG_KEYS STEADY_KEYS
OFF_PREFIX FAST_MIN_MM_S SIM_ENV sim_stamp tune_input_key sim_name SIM_NAME REPO_SIM find_sim sim_start_error DEFAULT_SIM
SIM_DTYPE Metrics _is_sorted _stop_windows _rest_points stop_errors OVERSHOOT_MIN_MM overshoots_mm RAW_VEL_WINDOW_S
SLOW_BAND SLOW_MIN_RUN_S RISING_TOL_MM_S2 JUMP_END_MIN_MM_S JUMP_END_AFTER_S _raw_motion _lag _lag_prep _lag_on
_fast_mask _decel_mask _jump_end_mask _slow_mask lag_fast_ms lag_decel_ms lag_slow_ms _LogPre _Grid PlayPre score
START_REST_S START_REST_MM START_AWAY_S START_AWAY_MM START_AT_MM START_LOOK_S START_SKIP_S _starts_prep _start_lag
_shape_on _mean_metrics run_sim _sim_child_setup _sim_preexec _sim_popen_kwargs SIM_TIMEOUT_S REBUILD SimServer
sim_defaults _Group _file_span _groups _W _worker_init _worker_sim _worker_run _worker_info _worker_main _Workers
_assign Evaluator _SubsetEvaluator make_evaluator objective _Memo _memo _candidates _narrow _own_settings _locked
_search lightest SAMPLE_SIZE SAMPLE_ABOVE SAMPLE_MAX_PER_MAP CONFIRM_TOP _map_key _play_features pick_sample
LAG_SCALE_RANGE _lag_scale _best_distinct MIN_LANDING_GAIN MIN_WOBBLE_GAIN _within _measure _gain _lowers _pct
_choose_braking _stream_test _confirm fit_presets fit PRESETS DOTNET_HINT DOTNET_URL default_sim""".split()

OWNER = {"score": "hoveraim.score", "evaluator": "hoveraim.evaluator", "tune": "hoveraim.tune", "sim": "hoveraim.sim"}


@pytest.mark.parametrize("name", NAMES)
def test_every_old_fit_name_still_imports(name):
    import importlib

    from hoveraim import fit
    obj = getattr(fit, name)
    mod = getattr(obj, "__module__", None)
    if callable(obj) and mod and mod.startswith("hoveraim.") and mod != "hoveraim.fit":
        assert obj is getattr(importlib.import_module(mod), obj.__name__)
        assert mod != "hoveraim.fit"
    elif callable(obj) and mod == "hoveraim.fit":
        pytest.fail(f"{name} is defined in fit.py: the façade only re-exports")


def _imported_by(module: str) -> set[str]:
    code = (f"import sys, {module}\n"
            "print('LOADED:' + ','.join(m for m in ('hoveraim.score', 'hoveraim.evaluator', 'hoveraim.tune', "
            "'hoveraim.sim', 'hoveraim.fit') if m in sys.modules))\n")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout
    line = [ln for ln in out.splitlines() if ln.startswith("LOADED:")][-1]
    return {m for m in line[len("LOADED:"):].split(",") if m}


def test_split_modules_import_one_way():
    assert not {"hoveraim.evaluator", "hoveraim.tune", "hoveraim.fit"} & _imported_by("hoveraim.score")
    assert not {"hoveraim.tune", "hoveraim.fit"} & _imported_by("hoveraim.evaluator")
    assert not {"hoveraim.evaluator", "hoveraim.tune", "hoveraim.score", "hoveraim.fit"} & _imported_by("hoveraim.sim")


def test_the_owners_hold_their_code():
    from hoveraim import evaluator, fit, score, tune
    assert fit.score is score.score and fit.Evaluator is evaluator.Evaluator and fit.fit_presets is tune.fit_presets
