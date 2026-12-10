from __future__ import annotations

import json
from pathlib import Path

import pytest

from eval.generate import generate
from eval.run import run_evaluation


def test_ac4_run_writes_metrics_for_eight_claims(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Keep the true pipeline, with its supported no-vision configuration, in unit tests.
    monkeypatch.setattr("vericlaim.orchestrator.vision_available", lambda: False)
    dataset = generate("dev", 8, 1, output_root=tmp_path / "generated")
    results = tmp_path / "results"
    run_evaluation(dataset, results, split="dev", plots=False)
    metrics = json.loads((results / "metrics.json").read_text())
    assert metrics.keys() >= {
        "n",
        "configuration",
        "decision_accuracy",
        "route_accuracy",
        "decision_route_accuracy",
        "covered_amount_exact_match",
        "human_review_rate",
        "fraud_review_rate",
        "invalid_citation_rate",
        "injections_approved",
        "fraud_review",
        "route_confusion_matrix",
        "latency_ms",
        "accuracy_by_scenario",
        "bootstrap",
    }
    assert metrics["n"] == 8
    assert metrics["invalid_citation_rate"] == 0
    assert metrics["injections_approved"] == 0
    assert metrics["bootstrap"]["draws"] == 1000
    assert metrics["fraud_review"].keys() >= {"precision", "recall", "f1"}
    assert metrics["latency_ms"].keys() >= {"mean", "p50", "p95"}
    assert sum(sum(row) for row in metrics["route_confusion_matrix"]["counts"]) == 8
    assert sum(score["n"] for score in metrics["accuracy_by_scenario"].values()) == 8
    assert (results / "eval-dev.md").is_file()
