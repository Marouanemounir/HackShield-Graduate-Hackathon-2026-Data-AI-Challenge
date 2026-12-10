"""Mapping of published evidences to the tabular prior variables (SPEC-07 §3.4).

Fields are found by ``source_type`` and attribute key, never by exact id (SPEC-07 §3.2). The
first evidence that carries the key with a usable value wins; an ill-typed value (a boolean for
a number, a non-finite float, a string for a list...) is treated as absent, never raised.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence

from vericlaim.config import (
    FRAUD_BASE_POLICY_CODES,
    FRAUD_DAYS_POLICY_BINS,
    FRAUD_PRIOR_FEATURES,
)
from vericlaim.contracts import Evidence, SourceType
from vericlaim.contracts._base import ContractModel

FeatureValue = float | None  # None = missing (native NaN for LightGBM)

#: Number of days in a week, for ``report_delay_weeks``.
_DAYS_PER_WEEK = 7


class FeatureRow(ContractModel):
    values: dict[str, FeatureValue]  # keys exactly FRAUD_PRIOR_FEATURES, in that order
    sources: dict[str, list[str]]  # variable -> evidence_ids it derives from ([] if None)


# --- typed lookup (shared with the rule signals) ---------------------------------------


def as_int(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def as_number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value) if math.isfinite(value) else None


def as_bool(value: object) -> bool | None:
    return value if isinstance(value, bool) else None


def as_str(value: object) -> str | None:
    return value if isinstance(value, str) else None


def as_str_list(value: object) -> list[str] | None:
    if not isinstance(value, list):
        return None
    return [item for item in value if isinstance(item, str)]


def first[T](
    evidences: Sequence[Evidence],
    source: SourceType,
    key: str,
    parse: Callable[[object], T | None],
) -> tuple[Evidence, T] | None:
    """First evidence of ``source`` whose attribute ``key`` parses to a usable value."""
    for ev in evidences:
        if ev.source_type is source and key in ev.attributes:
            value = parse(ev.attributes[key])
            if value is not None:
                return ev, value
    return None


# --- encodings of SPEC-07 §3.4 ----------------------------------------------------------


def days_policy_code(days: int) -> int | None:
    """Kaggle ``Days_Policy_*`` code of a number of days (``None`` below 0)."""
    if days < 0:
        return None
    for code, (low, high) in enumerate(FRAUD_DAYS_POLICY_BINS):
        if low <= days <= high:
            return code
    return len(FRAUD_DAYS_POLICY_BINS)


def base_policy_code(coverage: list[str]) -> int:
    """Kaggle ``BasePolicy`` code of the coverage list of the policy evidence."""
    if "collision_damage" in coverage:
        if "theft" in coverage or "glass" in coverage:
            return FRAUD_BASE_POLICY_CODES["all_perils"]
        return FRAUD_BASE_POLICY_CODES["collision"]
    return FRAUD_BASE_POLICY_CODES["liability"]


def extract_features(evidences: Sequence[Evidence]) -> FeatureRow:
    """Values of ``FRAUD_PRIOR_FEATURES`` and the evidence ids each one derives from."""
    found: dict[str, tuple[float, list[str]]] = {}

    period = first(evidences, SourceType.CONTRACT, "days_since_policy_start", as_int)
    delay = first(evidences, SourceType.FORM, "reporting_delay_days", as_int)
    deductible = first(evidences, SourceType.CONTRACT, "deductible_eur", as_number)
    coverage = first(evidences, SourceType.CONTRACT, "coverage", as_str_list)

    if period is not None and (code := days_policy_code(period[1])) is not None:
        found["days_policy_accident"] = (float(code), [period[0].evidence_id])
    if period is not None and delay is not None:
        claim_code = days_policy_code(period[1] + delay[1])
        if claim_code is not None:
            ids = [period[0].evidence_id, delay[0].evidence_id]
            found["days_policy_claim"] = (float(claim_code), ids)
    if delay is not None and delay[1] >= 0:
        found["report_delay_weeks"] = (delay[1] / _DAYS_PER_WEEK, [delay[0].evidence_id])
    if deductible is not None and deductible[1] >= 0:
        found["deductible"] = (deductible[1], [deductible[0].evidence_id])
    if coverage is not None:
        policy_code = base_policy_code(coverage[1])
        found["base_policy"] = (float(policy_code), [coverage[0].evidence_id])

    values: dict[str, FeatureValue] = {}
    sources: dict[str, list[str]] = {}
    for name in FRAUD_PRIOR_FEATURES:
        value, ids = found.get(name, (None, []))
        values[name] = value
        sources[name] = ids
    return FeatureRow(values=values, sources=sources)
