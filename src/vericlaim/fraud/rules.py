"""Rule-based fraud signals (SPEC-07 §3.3)."""

from __future__ import annotations

from collections.abc import Sequence

from vericlaim.contracts import ConsistencyReport, Evidence, FraudSignal


def rule_signals(
    evidences: Sequence[Evidence], consistency: ConsistencyReport
) -> list[FraudSignal]:
    raise NotImplementedError("T-07: rule_signals")
