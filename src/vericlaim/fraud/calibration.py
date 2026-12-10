"""Pure calibration of the raw prior score (SPEC-07 §3.4)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


def apply_calibration(raw: float, calibrator: Mapping[str, Any]) -> float:
    raise NotImplementedError("T-07: apply_calibration")
