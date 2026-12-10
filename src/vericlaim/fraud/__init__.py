"""Explainable fraud scorer (SPEC-07): rule signals + calibrated tabular prior + SHAP.

A score or a signal is an indication that orients towards a fraud review, never proof.
"""

from __future__ import annotations

from vericlaim.fraud.calibration import apply_calibration
from vericlaim.fraud.features import FeatureRow, FeatureValue, extract_features
from vericlaim.fraud.prior import (
    ModelUnavailableError,
    PriorModel,
    PriorPrediction,
    load_prior_model,
)
from vericlaim.fraud.rules import rule_signals
from vericlaim.fraud.scorer import ExplainableFraudScorer

__all__ = [
    "ExplainableFraudScorer",
    "FeatureRow",
    "FeatureValue",
    "ModelUnavailableError",
    "PriorModel",
    "PriorPrediction",
    "apply_calibration",
    "extract_features",
    "load_prior_model",
    "rule_signals",
]
