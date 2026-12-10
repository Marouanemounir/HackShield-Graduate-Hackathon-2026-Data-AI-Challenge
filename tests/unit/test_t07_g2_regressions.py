"""T-07 G2 regression: a calibrator that would reverse the risk order is refused at load."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from tests.fixtures.stores import kit_store
from vericlaim.config import FRAUD_ARTIFACT_FILES, FRAUD_MODEL_DIR
from vericlaim.consistency import audit
from vericlaim.fraud.calibration import apply_calibration
from vericlaim.fraud.prior import ModelUnavailableError, load_prior_model
from vericlaim.fraud.scorer import ExplainableFraudScorer

CALIBRATOR_FILE = "fraud_calibrator.json"
REVERSING: list[tuple[str, dict[str, Any]]] = [
    ("isotonic-decreasing", {"method": "isotonic", "x": [0.0, 1.0], "y": [1.0, 0.0]}),
    ("isotonic-out-of-range", {"method": "isotonic", "x": [0.0, 1.0], "y": [0.0, 1.5]}),
    ("platt-decreasing", {"method": "platt", "a": 4.0, "b": -2.0}),
    ("platt-flat", {"method": "platt", "a": 0.0, "b": 0.0}),
]


def _shipped_copy(target: Path, calibrator: dict[str, Any]) -> Path:
    target.mkdir()
    for name in FRAUD_ARTIFACT_FILES:
        shutil.copyfile(FRAUD_MODEL_DIR / name, target / name)
    (target / CALIBRATOR_FILE).write_text(json.dumps(calibrator), encoding="utf-8")
    return target


@pytest.mark.parametrize(("label", "calibrator"), REVERSING, ids=[r[0] for r in REVERSING])
def test_reversing_calibrator_is_refused_at_load(
    tmp_path: Path, label: str, calibrator: dict[str, Any]
) -> None:
    with pytest.raises(ValueError):
        apply_calibration(0.5, calibrator)
    with pytest.raises(ModelUnavailableError):
        load_prior_model(_shipped_copy(tmp_path / label, calibrator))


@pytest.mark.parametrize("claim_id", ["CLM-SYN-001", "CLM-SYN-003"])
def test_reversing_calibrator_falls_back_to_rules_only(tmp_path: Path, claim_id: str) -> None:
    model_dir = _shipped_copy(tmp_path / "artifact", REVERSING[0][1])
    evidences = list(kit_store(claim_id).evidences)
    report = audit(evidences)[0]

    loaded = ExplainableFraudScorer(loader=lambda: load_prior_model(model_dir))
    rules = ExplainableFraudScorer(prior=None, loader=None)

    assert loaded.score(evidences, report) == rules.score(evidences, report)


def test_shipped_calibrator_still_loads() -> None:
    prior = load_prior_model()
    assert prior.model_version
