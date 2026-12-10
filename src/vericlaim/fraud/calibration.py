"""Pure calibration of the raw prior score (SPEC-07 §3.4).

The calibrator is the JSON object written by ``training/fraud_lightgbm.ipynb``: no pickle, no
scikit-learn at inference. Any malformed calibrator raises ``ValueError``, including one
that would reverse the order of the risk (decreasing isotonic nodes, Platt slope ``a >= 0``).
"""

from __future__ import annotations

import math
from bisect import bisect_right
from collections.abc import Mapping
from itertools import pairwise
from typing import Any

#: Above this exponent ``exp`` overflows: the Platt probability is then 0 (or 1 below -this).
_EXP_LIMIT = 700.0


def _finite(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        raise ValueError(f"calibrator value is not a finite number: {value!r}")
    return float(value)


def _points(calibrator: Mapping[str, Any]) -> tuple[list[float], list[float]]:
    xs, ys = calibrator.get("x"), calibrator.get("y")
    if not isinstance(xs, list) or not isinstance(ys, list):
        raise ValueError("isotonic calibrator needs the lists 'x' and 'y'")
    x, y = [_finite(v) for v in xs], [_finite(v) for v in ys]
    if not x or len(x) != len(y) or any(b < a for a, b in pairwise(x)):
        raise ValueError("isotonic calibrator needs sorted 'x' and 'y' of the same length")
    if any(not 0.0 <= v <= 1.0 for v in (*x, *y)):
        raise ValueError("isotonic calibrator nodes must lie in [0, 1]")
    if any(b < a for a, b in pairwise(y)):
        raise ValueError("isotonic calibrator must be non-decreasing: it may not reverse the risk")
    return x, y


def _isotonic(raw: float, x: list[float], y: list[float]) -> float:
    """Linear interpolation clipped at the ends, as ``IsotonicRegression(out_of_bounds="clip")``."""
    if raw <= x[0]:
        return y[0]
    if raw >= x[-1]:
        return y[-1]
    i = bisect_right(x, raw) - 1  # x[i] <= raw < x[i + 1], hence x[i + 1] > x[i]
    t = (raw - x[i]) / (x[i + 1] - x[i])
    return y[i] + t * (y[i + 1] - y[i])


def _platt(raw: float, a: float, b: float) -> float:
    z = a * raw + b
    if z > _EXP_LIMIT:
        return 0.0
    if z < -_EXP_LIMIT:
        return 1.0
    return 1.0 / (1.0 + math.exp(z))


def apply_calibration(raw: float, calibrator: Mapping[str, Any]) -> float:
    """Calibrated probability of a raw model probability, bounded to [0, 1]."""
    value = _finite(raw)
    method = calibrator.get("method")
    if method == "isotonic":
        out = _isotonic(value, *_points(calibrator))
    elif method == "platt":
        slope = _finite(calibrator.get("a"))
        if slope >= 0.0:  # 1 / (1 + exp(a·raw + b)) increases with raw only when a < 0
            raise ValueError("platt calibrator must be increasing (a < 0)")
        out = _platt(value, slope, _finite(calibrator.get("b")))
    else:
        raise ValueError(f"unknown calibration method: {method!r}")
    return min(1.0, max(0.0, out))
