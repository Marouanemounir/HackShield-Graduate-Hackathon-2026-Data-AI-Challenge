"""End-to-end check of the J1 milestone: the real pipeline on the four kit cases.

No fake specialist here: form (T-02), contract RAG (T-05) and the real document agent
(T-03) run through the deterministic pipeline (T-09), the consistency auditor (T-06) and
the blind arbiter (T-08), via the CLI.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from vericlaim.arbiter.citations import validate_citations
from vericlaim.cli import main
from vericlaim.orchestrator import ClaimOutcome

REPO_ROOT = Path(__file__).resolve().parents[2]
DATASET = REPO_ROOT / "data" / "synthetic-dataset"
EXPECTED = json.loads((DATASET / "expected-results.json").read_text(encoding="utf-8"))


def test_real_pipeline_reproduces_expected_results(tmp_path: Path) -> None:
    shutil.copytree(DATASET, tmp_path / "synthetic-dataset")
    shutil.copytree(DATASET.parent / "sample-claim", tmp_path / "sample-claim")
    out = tmp_path / "out"

    assert main(["run", str(tmp_path / "synthetic-dataset"), "--out", str(out)]) == 0

    for exp in EXPECTED:
        outcome = ClaimOutcome.model_validate_json(
            (out / f"{exp['claim_id']}.json").read_text(encoding="utf-8")
        )
        decision = outcome.decision
        assert decision.decision.value == exp["coverage_decision"], exp["claim_id"]
        assert decision.route.value == exp["route"], exp["claim_id"]
        assert outcome.fraud_risk == exp["fraud_risk"], exp["claim_id"]
        assert set(exp["required_citations"]) <= set(decision.citations), exp["claim_id"]
        if outcome.store is not None:
            assert validate_citations(decision.citations, outcome.store) == [], exp["claim_id"]
        # The document step is the real T-03 agent, not a stand-in.
        assert any(t.step == "specialist:document" for t in outcome.trace), exp["claim_id"]

    covered = ClaimOutcome.model_validate_json(
        (out / "CLM-SYN-001.json").read_text(encoding="utf-8")
    )
    assert covered.decision.eligible_amount_eur == 1550
    assert "1550 EUR" in covered.letter
