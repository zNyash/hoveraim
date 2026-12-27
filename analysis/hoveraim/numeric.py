"""Finite means and medians, and JSON cleaning: one copy of each."""
from __future__ import annotations

import math
import sys

NAN = float("nan")


def finite(v):
    """`v` as a float array without the NaN and infinite values."""
    import numpy as np  # not at import: history.py uses json_safe and must start without numpy

    v = np.asarray(v, float)
    return v[np.isfinite(v)]


def finite_mean(v) -> float:
    v = finite(v)
    return float(v.mean()) if len(v) else NAN


def finite_median(v) -> float:
    import numpy as np

    v = finite(v)
    return float(np.median(v)) if len(v) else NAN


def finite_sd(v) -> float:
    """Standard deviation of the finite values; NaN under two of them."""
    v = finite(v)
    return float(v.std()) if len(v) >= 2 else NAN


def json_safe(obj):
    """numpy to Python, non-finite floats to None, tuples to lists, keys to str: safe for json.dumps(allow_nan=False)."""
    np = sys.modules.get("numpy")  # numpy values can only exist once numpy is loaded
    if isinstance(obj, dict):
        return {str(k): json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        out = []
        for v in obj:  # plain floats and ints are most of what there is: no call for them
            t = type(v)
            if t is float:
                out.append(v if math.isfinite(v) else None)
            elif t is int:
                out.append(v)
            else:
                out.append(json_safe(v))
        return out
    if np is not None and isinstance(obj, np.ndarray):
        if obj.dtype.kind in "iub" or (obj.dtype.kind == "f" and np.isfinite(obj).all()):
            return obj.tolist()
        return json_safe(obj.tolist())
    if isinstance(obj, (bool, np.bool_) if np else bool):
        return bool(obj)
    if isinstance(obj, (int, np.integer) if np else int):
        return int(obj)
    if isinstance(obj, (float, np.floating) if np else float):
        v = float(obj)
        return v if math.isfinite(v) else None
    return obj
