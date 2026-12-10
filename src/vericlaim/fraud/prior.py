"""Tabular prior port and artifact loader (SPEC-07 §3.4). ``lightgbm`` is imported lazily.

``load_prior_model`` is the only function of the package that opens files, and only the
``FRAUD_ARTIFACT_FILES`` of the model folder. It reads and checks the model card (including the
§7 minima of a deliverable artifact, recomputed here) before importing ``lightgbm``, and turns
every failure into ``ModelUnavailableError``: the scorer then falls back to its rule signals.
"""

from __future__ import annotations

import importlib
import json
import math
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Protocol

from vericlaim.config import (
    FRAUD_ARTIFACT_FILES,
    FRAUD_MAX_ECE,
    FRAUD_MIN_ROC_AUC,
    FRAUD_MODEL_DIR,
    FRAUD_MODEL_MAX_BYTES,
    FRAUD_PRIOR_FEATURES,
    FRAUD_SENSITIVE_COLUMNS,
    FRAUD_SPLIT_FRACTIONS,
    FRAUD_SPLIT_PREVALENCE_TOLERANCE,
    FRAUD_SPLIT_SIZE_TOLERANCE,
    FRAUD_UNKNOWN_MODEL_VERSION,
)
from vericlaim.contracts._base import ContractModel
from vericlaim.fraud.calibration import apply_calibration
from vericlaim.fraud.features import FeatureValue

MODEL_FILE, CALIBRATOR_FILE, CARD_FILE = FRAUD_ARTIFACT_FILES

#: Scalar test metrics of the model card that must be finite numbers in [0, 1] (SPEC-07 §7).
SCALAR_TEST_METRICS: tuple[str, ...] = (
    "precision",
    "recall",
    "f1",
    "pr_auc",
    "roc_auc",
    "brier",
    "ece",
    "fpr_at_review_threshold",
    "fpr_at_medium_threshold",
)
_SPLIT_PARTS: tuple[str, ...] = ("train", "val", "test")


class PriorPrediction(ContractModel):
    probability: float  # calibrated probability, [0, 1]
    contributions: dict[str, float]  # SHAP (log-odds of the raw model), one per variable
    model_version: str  # untrusted text: filtered by the scorer (SPEC-07 §3.7)


class PriorModel(Protocol):
    model_version: str

    def predict(self, features: Mapping[str, FeatureValue]) -> PriorPrediction: ...


class ModelUnavailableError(RuntimeError):
    """The model artifact cannot be used (absent, oversized, inconsistent, no lightgbm)."""


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value) if math.isfinite(value) else None


def _count(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def minima_violations(card: Mapping[str, Any]) -> list[str]:
    """Minima of a deliverable artifact (SPEC-07 §7) that ``card`` breaks; ``[]`` if none.

    Recomputed from the card values and the constants of ``config.py``: the ``acceptance``
    field a card may carry is never trusted.
    """
    try:
        return _violations(card)
    except (KeyError, TypeError, AttributeError) as exc:
        return [f"malformed card: {type(exc).__name__}"]


def _violations(card: Mapping[str, Any]) -> list[str]:
    bad: list[str] = []
    test, split, dataset = card["metrics"]["test"], card["split"], card["dataset"]

    metric: dict[str, float] = {}
    for key in SCALAR_TEST_METRICS:
        value = _number(test[key])
        if value is None or not 0.0 <= value <= 1.0:
            bad.append(f"{key} is not a finite number in [0, 1]")
        else:
            metric[key] = value

    matrix = test["confusion_matrix"]
    shaped = (
        isinstance(matrix, list)
        and len(matrix) == 2
        and all(isinstance(row, list) and len(row) == 2 for row in matrix)
    )
    if not shaped or not all(_count(v) for row in matrix for v in row):
        bad.append("confusion_matrix is not a 2x2 matrix of integers >= 0")
    elif sum(sum(row) for row in matrix) != split["test"]["size"]:
        bad.append("confusion_matrix does not sum to split.test.size")

    test_prevalence = _number(split["test"]["prevalence"])
    if test_prevalence is None or not metric.get("pr_auc", math.nan) > test_prevalence:
        bad.append("pr_auc is not above the test prevalence")
    if not metric.get("roc_auc", math.nan) >= FRAUD_MIN_ROC_AUC:
        bad.append("roc_auc below FRAUD_MIN_ROC_AUC")
    if not metric.get("ece", math.nan) <= FRAUD_MAX_ECE:
        bad.append("ece above FRAUD_MAX_ECE")
    for key in ("fpr_at_medium_threshold", "fpr_at_review_threshold"):
        if metric.get(key) != 0.0:
            bad.append(f"{key} is not 0")

    rows, prevalence = dataset["rows"], _number(dataset["prevalence"])
    if not _count(rows) or prevalence is None:
        return [*bad, "dataset.rows or dataset.prevalence is malformed"]
    total = 0
    for part, fraction in zip(_SPLIT_PARTS, FRAUD_SPLIT_FRACTIONS, strict=True):
        size, part_prevalence = split[part]["size"], _number(split[part]["prevalence"])
        if not _count(size):
            bad.append(f"split.{part}.size is not a count")
            continue
        total += size
        if abs(size - round(rows * fraction)) > FRAUD_SPLIT_SIZE_TOLERANCE:
            bad.append(f"split.{part}.size is off round(rows x fraction)")
        if part_prevalence is None or (
            abs(part_prevalence - prevalence) > FRAUD_SPLIT_PREVALENCE_TOLERANCE
        ):
            bad.append(f"split.{part}.prevalence is off dataset.prevalence")
    if total != rows:
        bad.append("split sizes do not sum to dataset.rows")
    return bad


class LightGBMPrior:
    """Calibrated LightGBM booster; contributions are its native TreeSHAP values."""

    def __init__(self, booster: Any, calibrator: Mapping[str, Any], model_version: str) -> None:
        self._booster = booster
        self._calibrator = dict(calibrator)
        self.model_version = model_version

    def predict(self, features: Mapping[str, FeatureValue]) -> PriorPrediction:
        import numpy as np

        row = [features.get(name) for name in FRAUD_PRIOR_FEATURES]
        x = np.array([[np.nan if v is None else float(v) for v in row]], dtype=np.float64)
        raw = float(self._booster.predict(x)[0])
        contrib = self._booster.predict(x, pred_contrib=True)[0]  # last column: bias, dropped
        return PriorPrediction(
            probability=apply_calibration(raw, self._calibrator),
            contributions={name: float(contrib[i]) for i, name in enumerate(FRAUD_PRIOR_FEATURES)},
            model_version=self.model_version,
        )


def _read(model_dir: Path, name: str) -> str:
    path = model_dir / name
    if not path.is_file():
        raise ModelUnavailableError(f"missing artifact file: {name}")
    if path.stat().st_size > FRAUD_MODEL_MAX_BYTES:
        raise ModelUnavailableError(f"artifact file too large: {name}")
    return path.read_text(encoding="utf-8")


def _check_card(card: object) -> str:
    """Model version of a usable card; raises ``ModelUnavailableError`` otherwise."""
    if not isinstance(card, dict) or not isinstance(card.get("features"), list):
        raise ModelUnavailableError("unreadable model card")
    if set(map(str, card["features"])) & set(FRAUD_SENSITIVE_COLUMNS):
        raise ModelUnavailableError("the model card lists a sensitive column")
    if card["features"] != list(FRAUD_PRIOR_FEATURES):
        raise ModelUnavailableError("model features differ from FRAUD_PRIOR_FEATURES")
    if minima_violations(card):
        raise ModelUnavailableError("the model card is below the deliverable minima")
    version = card.get("model_version")
    return version if isinstance(version, str) else FRAUD_UNKNOWN_MODEL_VERSION


def _load(model_dir: Path) -> LightGBMPrior:
    model_version = _check_card(json.loads(_read(model_dir, CARD_FILE)))

    calibrator = json.loads(_read(model_dir, CALIBRATOR_FILE))
    if not isinstance(calibrator, dict):
        raise ModelUnavailableError("unreadable calibrator")
    apply_calibration(0.5, calibrator)  # ValueError on an invalid calibrator

    model_text = _read(model_dir, MODEL_FILE)
    lightgbm = importlib.import_module("lightgbm")
    booster = lightgbm.Booster(model_str=model_text)
    if list(booster.feature_name()) != list(FRAUD_PRIOR_FEATURES):  # same names, same order
        raise ModelUnavailableError("booster features differ from FRAUD_PRIOR_FEATURES")
    return LightGBMPrior(booster, calibrator, model_version)


def load_prior_model(model_dir: Path = FRAUD_MODEL_DIR) -> PriorModel:
    """Load the versioned artifact; any failure raises ``ModelUnavailableError``."""
    try:
        return _load(model_dir)
    except ModelUnavailableError:
        raise
    except Exception as exc:  # unreadable JSON, invalid calibrator, no lightgbm, bad model
        raise ModelUnavailableError(f"{type(exc).__name__} while loading the prior") from exc
