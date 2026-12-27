"""Settings every command can import without numpy: the presets' budgets, slider keys and labels, the .NET hint."""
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
