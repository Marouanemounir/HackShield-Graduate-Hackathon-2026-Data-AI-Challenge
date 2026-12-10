"""Mapping of published evidences to the tabular prior variables (SPEC-07 §3.4)."""

from __future__ import annotations

from collections.abc import Sequence

from vericlaim.contracts import Evidence
from vericlaim.contracts._base import ContractModel

FeatureValue = float | None  # None = missing (native NaN for LightGBM)


class FeatureRow(ContractModel):
    values: dict[str, FeatureValue]  # keys exactly FRAUD_PRIOR_FEATURES, in that order
    sources: dict[str, list[str]]  # variable -> evidence_ids it derives from ([] if None)


def extract_features(evidences: Sequence[Evidence]) -> FeatureRow:
    raise NotImplementedError("T-07: extract_features")
