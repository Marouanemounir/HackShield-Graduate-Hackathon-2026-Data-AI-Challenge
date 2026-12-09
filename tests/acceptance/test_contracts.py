"""SPEC-00 : critères d'acceptation AC-1..AC-13 (AC-14 dans test_cli.py)."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from pydantic import ValidationError

from vericlaim.contracts import (
    Claim,
    ClaimContext,
    ConsistencyReport,
    Decision,
    ErrorState,
    Evidence,
    EvidenceStore,
    FraudAssessment,
    Policy,
    Specialist,
    SpecialistResult,
)

# Exemple de RESULTS_EXPECTATIONS.md (copie littérale).
DECISION_EXAMPLE: dict[str, Any] = {
    "claim_id": "CLM-SYN-001",
    "decision": "covered",
    "route": "automatic",
    "fraud_score": 0.12,
    "fraud_signals": [],
    "eligible_amount_eur": 1550,
    "citations": ["ev-form-incident-date", "ev-pdf-estimate-amount", "C-01", "C-05"],
    "confidence": 0.91,
    "needs_human_review": False,
    "explanation": (
        "Collision couverte. Le montant eligible est le devis de 1850 EUR "
        "moins la franchise de 300 EUR."
    ),
}


def _ev(**over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "evidence_id": "ev-form-incident-date",
        "source_type": "form",
        "claim": "La date du sinistre declaree est le 2026-11-17.",
        "confidence": 1.0,
    }
    base.update(over)
    return base


def _store_kwargs(evidences: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "claim_id": "CLM-X",
        "domain": "auto",
        "evidences": [Evidence(**e) for e in evidences],
        "fraud": FraudAssessment(score=0.1, signals=[]),
        "consistency": ConsistencyReport(status="consistent", issues=[]),
    }


def _store() -> EvidenceStore:
    return EvidenceStore(**_store_kwargs([_ev()]))


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def test_ac1_package_exposes_version() -> None:
    import vericlaim

    assert vericlaim.__version__ == "0.1.0"


@pytest.mark.parametrize(
    "overrides",
    [
        pytest.param({"evidence_id": "EV-Form"}, id="id_hors_motif"),
        pytest.param({"evidence_id": "ev-image-x", "source_type": "form"}, id="prefixe_incoherent"),
        pytest.param({"confidence": 1.2}, id="confiance_sup_1"),
        pytest.param({"confidence": -0.1}, id="confiance_neg"),
        pytest.param({"claim": ""}, id="claim_vide"),
        pytest.param({"foo": "bar"}, id="champ_inconnu"),
    ],
)
def test_ac2_evidence_rejects_invalid(overrides: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        Evidence(**_ev(**overrides))


@pytest.mark.parametrize(
    "evidence_id",
    ["ev-policy-collision-coverage", "ev-contract-c-01"],
)
def test_ac3_contract_evidence_prefixes_accepted(evidence_id: str) -> None:
    ev = Evidence(**_ev(evidence_id=evidence_id, source_type="contract"))
    assert ev.evidence_id == evidence_id


def test_ac4_store_rejects_duplicate_evidence_ids() -> None:
    with pytest.raises(ValidationError):
        EvidenceStore(**_store_kwargs([_ev(), _ev(claim="Autre texte.")]))


def test_ac5_store_lookup_get_has_ids() -> None:
    store = _store()
    got = store.get("ev-form-incident-date")
    assert got is not None
    assert got.evidence_id == "ev-form-incident-date"
    assert store.has("ev-form-incident-date") is True
    assert store.ids() == frozenset({"ev-form-incident-date"})
    assert store.get("ev-absent") is None
    assert store.has("ev-absent") is False


def test_ac6_sample_store_roundtrips_and_validates_schema(repo_root: Path) -> None:
    schema = _load(repo_root / "contracts" / "evidence-store.schema.json")
    original = _load(repo_root / "data" / "sample-claim" / "expected-evidence-store.json")
    store = EvidenceStore.model_validate(original)
    dumped = store.model_dump(mode="json")
    jsonschema.validate(dumped, schema)
    # « Sans perte » (revue G1 Codex) : chaque champ et chaque valeur de l'original se
    # retrouvent à l'identique ; seuls des champs par défaut peuvent être ajoutés.
    _assert_contained(original, dumped)
    assert EvidenceStore.model_validate(dumped) == store


def _assert_contained(expected: Any, actual: Any, path: str = "$") -> None:
    if isinstance(expected, dict):
        assert isinstance(actual, dict), path
        for key, value in expected.items():
            assert key in actual, f"{path}.{key} perdu"
            _assert_contained(value, actual[key], f"{path}.{key}")
    elif isinstance(expected, list):
        assert isinstance(actual, list) and len(actual) == len(expected), path
        for i, (e, a) in enumerate(zip(expected, actual, strict=True)):
            _assert_contained(e, a, f"{path}[{i}]")
    else:
        assert actual == expected, f"{path}: {actual!r} != {expected!r}"


def test_ac7_decision_accepts_results_expectations_example() -> None:
    d = Decision(**DECISION_EXAMPLE)
    assert d.claim_id == "CLM-SYN-001"
    assert d.citations == DECISION_EXAMPLE["citations"]


@pytest.mark.parametrize(
    "overrides",
    [
        pytest.param({"citations": ["evidence-1"]}, id="citation_hors_motif"),
        pytest.param(
            {"route": "human_review", "needs_human_review": False}, id="human_review_sans_flag"
        ),
        pytest.param(
            {"route": "automatic", "needs_human_review": True}, id="automatic_avec_flag"
        ),
        pytest.param(
            {"decision": "covered", "eligible_amount_eur": None}, id="covered_sans_montant"
        ),
        pytest.param({"eligible_amount_eur": -1}, id="montant_negatif"),
        pytest.param({"fraud_score": 1.5}, id="fraud_score_sup_1"),
        pytest.param({"confidence": -0.2}, id="confiance_neg"),
    ],
)
def test_ac8_decision_rejects_invalid(overrides: dict[str, Any]) -> None:
    payload = copy.deepcopy(DECISION_EXAMPLE)
    payload.update(overrides)
    with pytest.raises(ValidationError):
        Decision(**payload)


def test_ac9_synthetic_claims_and_policies_load(data_dir: Path) -> None:
    raw_claims = _load(data_dir / "synthetic-dataset" / "claims.json")
    raw_policies = _load(data_dir / "synthetic-dataset" / "policies.json")
    claims = [Claim.model_validate(c) for c in raw_claims]
    policies = [Policy.model_validate(p) for p in raw_policies]
    assert len(claims) == 4
    assert len(policies) == 4
    by_id = {c.claim_id: c for c in claims}
    assert [a.kind for a in by_id["CLM-SYN-001"].attachments] == ["image", "text"]
    assert by_id["CLM-SYN-004"].incident.type == "mechanical_failure"


def test_ac10_specialist_result_status_errors_consistency() -> None:
    err = {"state": "low_quality", "message": "image floue"}
    with pytest.raises(ValidationError):
        SpecialistResult(agent="image", status="ok", errors=[err])
    with pytest.raises(ValidationError):
        SpecialistResult(agent="image", status="low_quality", errors=[])
    res = SpecialistResult(agent="image", status="low_quality", errors=[err])
    assert res.status == "low_quality"
    assert len(res.errors) == 1


def test_ac11_contracts_are_immutable() -> None:
    ev = Evidence(**_ev())
    store = _store()
    decision = Decision(**DECISION_EXAMPLE)
    with pytest.raises(ValidationError):
        ev.confidence = 0.5  # type: ignore[misc]
    with pytest.raises(ValidationError):
        store.claim_id = "CLM-Y"  # type: ignore[misc]
    with pytest.raises(ValidationError):
        decision.confidence = 0.1  # type: ignore[misc]


def test_ac12_error_state_has_exactly_five_values() -> None:
    assert {e.value for e in ErrorState} == {
        "invalid_input",
        "low_quality",
        "extraction_failed",
        "citation_invalid",
        "needs_human_review",
    }


async def test_ac13_specialist_protocol_runtime_check(repo_root: Path) -> None:
    claim = Claim.model_validate(
        {
            "claim_id": "CLM-X",
            "policy_id": "POL-X",
            "incident": {"date": "2026-11-17", "type": "collision", "description": "d"},
            "estimated_amount_eur": 100,
            "attachments": [],
        }
    )
    ctx = ClaimContext(claim=claim, policy=None, base_dir=repo_root)

    class Dummy:
        name = "dummy"

        async def run(self, ctx: ClaimContext) -> SpecialistResult:
            return SpecialistResult(agent="dummy", status="ok")

    obj = Dummy()
    assert isinstance(obj, Specialist)
    result = await obj.run(ctx)
    assert isinstance(result, SpecialistResult)
