"""Settings every command can import without numpy: the presets, slider keys, labels and ranges, the metric and
preset tables, the .NET hint."""
from __future__ import annotations

# Added lag allowed per preset (ms over the glide-only baseline): (fast moves, slow moves, end of jumps,
# jump starts).
# The budget alone decides how heavy a preset may go: within it, the steadiest setting wins. The end-of-jump
# limit is what keeps braking in check: braking only adds lag on the final approach of a jump (see _jump_end_mask).
# Its 2/5/10 ms kept their meaning when that measure moved down to the final approach: on the player's plays it
# reads about 1.7x lag_fast_ms and 0.55x lag_slow_ms at the same smoothing, so it still sits between those limits.
# The jump-start limit (lag_start_ms, how late the cursor follows the pen leaving rest) keeps the start of a jump
# from feeling heavy: no other limit covers the first millimetre of a movement (see _starts_prep).
PRESETS: dict[str, tuple[float, float, float, float]] = {
    "responsive": (1.0, 4.0, 2.0, 4.0),
    "balanced": (2.5, 8.0, 5.0, 7.0),
    "stable": (5.0, 15.0, 10.0, 10.0),
}
PRESET_NAMES = tuple(PRESETS)

DOTNET_URL = "https://dotnet.microsoft.com/download/dotnet/8.0"
DOTNET_HINT = f"HoverAim needs the .NET 8 runtime (OpenTabletDriver needs it too): {DOTNET_URL}"

SLIDER_KEYS = ("ShakeSmoothingHz", "SpeedRelease", "BrakingWeight", "StreamSteadiness")
SLIDER_LABELS = {"ShakeSmoothingHz": "Shake smoothing", "SpeedRelease": "Speed release",
                 "BrakingWeight": "Braking weight", "StreamSteadiness": "Stream steadiness"}

# Mirrors HoverAim.Core FilterParams defaults (checked against `HoverAim.Sim --defaults` in tests).
BASE_DEFAULTS = {
    "ShakeSmoothingHz": 6.0, "SpeedRelease": 0.2, "BrakingWeight": 0.0, "BrakingRefAccel": 20000.0,
    "StreamSteadiness": 0.0, "PredictionEnabled": False, "PredictionMs": 0.0, "GapResetMs": 25.0, "OutputHz": 1000.0,
}

SEARCH = {  # name: (low, high). Light enough at the top that "responsive" has settings within its budget.
    "ShakeSmoothingHz": (1.0, 20.0),
    "SpeedRelease": (0.01, 3.0),
    "BrakingWeight": (0.0, 4.0),
    "StreamSteadiness": (0.0, 0.9),
}
# Smoothing switched off: the filter then only glides between reports. Lag is measured against this,
# so the limits are about what the sliders add (the glide's own ~4 ms is a fixed cost). Steadiness is
# measured against it too: each steadiness measure is scored as a fraction of what it is with smoothing off.
PASSTHROUGH = {"ShakeSmoothingHz": 10000.0, "SpeedRelease": 0.0, "BrakingWeight": 0.0, "StreamSteadiness": 0.0,
               "PredictionEnabled": False, "PredictionMs": 0.0}
LAG_KEYS = ("lag_fast_ms", "lag_slow_ms", "lag_decel_ms", "lag_start_ms")  # in the order of a PRESETS budget
# What the fit makes as small as it can: wobble in streams, shake on circles, how far from the centre you stop.
STEADY_KEYS = ("stream_wobble_mm", "jitter_hold_mm", "stop_error_osupx")

PRESET_ORDER = ("balanced", "responsive", "stable")  # the order the apply prompt offers them in
PRESET_NOTE = {"responsive": "Least lag", "balanced": "In the middle", "stable": "Steadiest, most lag"}

# `hoveraim presets`: slider and metric rows, (key, label, format).
PRESET_ROWS = [("ShakeSmoothingHz", "Shake smoothing (Hz)", "{:.1f}"), ("SpeedRelease", "Speed release", "{:.2f}"),
               ("BrakingWeight", "Braking weight", "{:.2f}"), ("StreamSteadiness", "Stream steadiness", "{:.2f}")]
METRIC_ROWS = [("lag_fast_ms", "Added lag, fast (ms)", "{:.1f}"), ("lag_slow_ms", "Added lag, slow (ms)", "{:.1f}"),
               ("lag_decel_ms", "Lag at jump end (ms)", "{:.1f}"),
               ("lag_start_ms", "Added lag, starts (ms)", "{:.1f}"),
               ("jitter_hold_mm", "Shake on circles (mm)", "{:.4f}"),
               ("stream_wobble_mm", "Stream wobble (mm)", "{:.4f}"),
               ("stop_error_osupx", "Stop distance (osu!px)", "{:.2f}"),
               ("jump_overshoot_mm", "Landing overshoot (mm)", "{:.2f}")]
# `hoveraim apply`.
APPLY_ROWS = [("ShakeSmoothingHz", "Shake smoothing", "{:.2f} Hz"), ("SpeedRelease", "Speed release", "{:.2f}"),
              ("BrakingWeight", "Braking weight", "{:.2f}"), ("StreamSteadiness", "Stream steadiness", "{:.2f}")]
# The report page.
REPORT_SLIDERS = [("ShakeSmoothingHz", "Shake smoothing (Hz)"), ("SpeedRelease", "Speed release"),
                  ("BrakingWeight", "Braking weight"), ("StreamSteadiness", "Stream steadiness")]
REPORT_METRICS = [("jitter_hold_mm", "Shake left on circles (mm)"),
                  ("jitter_stream_mm", "Sideways shake left in streams (mm)"),
                  ("stream_wobble_mm", "Fast sideways wobble in streams (mm)"),
                  ("stream_shape_mm", "Stream notes rounded off (mm)"),
                  ("lag_fast_ms", "Added lag, fast moves (ms)"), ("lag_slow_ms", "Added lag, slow moves (ms)"),
                  ("lag_decel_ms", "Added lag as jumps slow down (ms)"),
                  ("lag_start_ms", "Added lag as jumps start (ms)"),
                  ("stop_error_osupx", "Stop distance from circle centre (osu!px)"),
                  ("jump_overshoot_mm", "Landing overshoot past where you stop (mm, shown only)")]
REPORT_LAG_LABELS = [("lag_fast_ms", "fast moves"), ("lag_slow_ms", "slow moves"), ("lag_decel_ms", "jump ends"),
                     ("lag_start_ms", "jump starts")]
