"""Fit filter slider values by running the real filter (HoverAim.Sim) over logged plays.

The code lives in score.py (measures), evaluator.py (the simulator over many plays), tune.py (the search) and
sim.py; this module only re-exports their names, so `from hoveraim.fit import ...` keeps working.
"""
from __future__ import annotations

from .settings import (  # noqa: F401  (re-exports)
    BASE_DEFAULTS, DOTNET_HINT, DOTNET_URL, LAG_KEYS, PASSTHROUGH, PRESETS, SEARCH, STEADY_KEYS
)
from .sim import (  # noqa: F401  (re-exports)
    default_sim, find_sim, REBUILD, REPO_SIM, run_sim, _sim_child_setup, sim_defaults, SIM_DTYPE, SIM_ENV, sim_name,
    SIM_NAME, _sim_popen_kwargs, _sim_preexec, sim_stamp, sim_start_error, SIM_TIMEOUT_S, SimServer
)
from .score import (  # noqa: F401  (re-exports)
    _decel_mask, _fast_mask, FAST_MIN_MM_S, _Grid, _is_sorted, JUMP_END_AFTER_S, _jump_end_mask, JUMP_END_MIN_MM_S,
    _lag, lag_decel_ms, lag_fast_ms, _lag_on, _lag_prep, lag_slow_ms, _LogPre, _mean_metrics, Metrics,
    OFF_PREFIX, OVERSHOOT_MIN_MM, overshoots_mm, PlayPre, _raw_motion, RAW_VEL_WINDOW_S, _rest_points,
    RISING_TOL_MM_S2, score, _shape_on, SLOW_BAND, _slow_mask, SLOW_MIN_RUN_S, START_AT_MM, START_AWAY_MM,
    START_AWAY_S, _start_lag, START_LOOK_S, START_REST_MM, START_REST_S, START_SKIP_S, _starts_prep,
    stop_errors, STOP_SPEED_WINDOW_S, STOP_WINDOW_MS, _stop_windows
)
from .evaluator import (  # noqa: F401  (re-exports)
    _assign, Evaluator, _file_span, _Group, _groups, make_evaluator, _SubsetEvaluator, _W, _worker_info,
    _worker_init, _worker_main, _worker_run, _worker_sim, _Workers
)
from .tune import (  # noqa: F401  (re-exports)
    _best_distinct, _candidates, _choose_braking, _confirm, CONFIRM_TOP, EXTRA_STEPS, fit, fit_presets, _gain,
    _lag_scale, LAG_SCALE_RANGE, lightest, _locked, LOG_SEARCH, _lowers, _map_key, _measure, _Memo, _memo,
    MIN_LANDING_GAIN, MIN_WOBBLE_GAIN, _narrow, objective, _own_settings, _pct, pick_sample, _play_features,
    SAMPLE_ABOVE, SAMPLE_MAX_PER_MAP, SAMPLE_SIZE, _search, _stream_test, tune_input_key, _within
)


def __getattr__(name: str):
    if name == "DEFAULT_SIM":  # looked up when asked for, not at import
        return default_sim()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
