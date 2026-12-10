"""Tabular prior port and artifact loader (SPEC-07 §3.4). ``lightgbm`` is imported lazily."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Protocol

from vericlaim.config import FRAUD_MODEL_DIR
from vericlaim.contracts._base import ContractModel
from vericlaim.fraud.features import FeatureValue


class PriorPrediction(ContractModel):
    probability: float  # calibrated probability, [0, 1]
    contributions: dict[str, float]  # SHAP (log-odds of the raw model) per variable
    model_version: str


class PriorModel(Protocol):
    model_version: str

    def predict(self, features: Mapping[str, FeatureValue]) -> PriorPrediction: ...


class ModelUnavailableError(RuntimeError):
    """The model artifact cannot be used (absent, oversized, inconsistent, no lightgbm)."""


def load_prior_model(model_dir: Path = FRAUD_MODEL_DIR) -> PriorModel:
    raise NotImplementedError("T-07: load_prior_model")
