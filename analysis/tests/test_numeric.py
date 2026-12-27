import json
import math

import numpy as np

from hoveraim import numeric
from hoveraim.numeric import finite_mean, finite_median, finite_sd, json_safe


# the old copies, as they were
def _old_mean(v):
    v = np.asarray(v, float)
    v = v[np.isfinite(v)]
    return float(np.mean(v)) if len(v) else float("nan")


def _old_sd(v):
    v = np.asarray(v, float)
    v = v[np.isfinite(v)]
    return float(np.std(v)) if len(v) >= 2 else float("nan")


def _old_median(v):
    v = np.asarray(v, float)
    v = v[np.isfinite(v)]
    return float(np.median(v)) if len(v) else float("nan")


def _old_progress_finite(v):
    return [float(x) for x in v if isinstance(x, (int, float)) and not isinstance(x, bool) and np.isfinite(x)]


def _old_report_clean(obj):
    if isinstance(obj, dict):
        return {str(k): _old_report_clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        out = []
        for v in obj:
            t = type(v)
            if t is float:
                out.append(v if math.isfinite(v) else None)
            elif t is int:
                out.append(v)
            else:
                out.append(_old_report_clean(v))
        return out
    if isinstance(obj, np.ndarray):
        if obj.dtype.kind in "iub" or (obj.dtype.kind == "f" and np.isfinite(obj).all()):
            return obj.tolist()
        return _old_report_clean(obj.tolist())
    if isinstance(obj, (bool, np.bool_)):
        return bool(obj)
    if isinstance(obj, (int, np.integer)):
        return int(obj)
    if isinstance(obj, (float, np.floating)):
        v = float(obj)
        return v if np.isfinite(v) else None
    return obj


def _old_history_clean(v):
    if isinstance(v, float) and not math.isfinite(v):
        return None
    if isinstance(v, dict):
        return {str(k): _old_history_clean(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_old_history_clean(x) for x in v]
    if hasattr(v, "item") and not isinstance(v, (str, bytes)):
        return _old_history_clean(v.item())
    return v


def _old_playrecord_clean(v):
    if isinstance(v, float) and not math.isfinite(v):
        return None
    if isinstance(v, dict):
        return {k: _old_playrecord_clean(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_old_playrecord_clean(x) for x in v]
    return v


def _same(a, b):
    return (math.isnan(a) and math.isnan(b)) or a == b


def _random_inputs(n=2000):
    rng = np.random.default_rng(7)
    specials = [np.nan, np.inf, -np.inf]
    for _ in range(n):
        k = int(rng.integers(0, 12))
        v = list(rng.normal(0, 10, k))
        for i in range(k):
            if rng.random() < 0.25:
                v[i] = specials[int(rng.integers(0, 3))]
        kind = int(rng.integers(0, 3))
        if kind == 1:
            v = np.array(v, float)
        elif kind == 2:
            v = [np.float64(x) for x in v]
        yield v


def test_finite_helpers_are_bit_equal_to_the_old_copies():
    for v in _random_inputs():
        assert _same(finite_mean(v), _old_mean(v))
        assert _same(finite_median(v), _old_median(v))
        assert _same(finite_sd(v), _old_sd(v))
        assert numeric.finite(v).tolist() == [x for x in np.asarray(v, float) if np.isfinite(x)]


def test_finite_of_empty_and_single():
    assert math.isnan(finite_mean([])) and math.isnan(finite_median([])) and math.isnan(finite_sd([5.0]))
    assert finite_mean([5.0]) == 5.0


def _documents():
    rng = np.random.default_rng(3)
    arr = rng.normal(size=(4, 3))
    arr[1, 1] = np.nan
    yield {"a": 1.5, "b": float("nan"), "c": [1, 2.5, float("inf"), None, "x", True],
           "d": (1.0, float("-inf")), "e": {"f": np.float64(2.5), "g": np.float32("nan"), "h": np.int64(7)}}
    yield {"results": {"accuracy": float("nan"), "ur": 3.2}, "n": [np.bool_(True), np.int32(3)]}
    yield {"arr": arr, "ints": np.arange(5), "flags": np.array([True, False]), "t": (np.nan, 1)}
    yield []
    yield {}
    yield {1: {2: [3.0, float("nan")]}}


def test_json_safe_matches_old_report_and_history_cleaners():
    for doc in _documents():
        want = json.dumps(_old_report_clean(doc), allow_nan=False)
        assert json.dumps(json_safe(doc), allow_nan=False) == want
        if not any(isinstance(x, np.ndarray) for x in _walk(doc)):
            assert json.dumps(_old_history_clean(doc), allow_nan=False) == want


def test_json_safe_matches_old_playrecord_cleaner_on_plain_data():
    doc = {"a": float("nan"), "b": [1.0, (2.0, float("inf"))], "c": {"d": 3, "e": float("-inf")}, "s": "x"}
    assert json.dumps(json_safe(doc), allow_nan=False) == json.dumps(_old_playrecord_clean(doc), allow_nan=False)


def _walk(o):
    yield o
    if isinstance(o, dict):
        for v in o.values():
            yield from _walk(v)
    elif isinstance(o, (list, tuple)):
        for v in o:
            yield from _walk(v)
