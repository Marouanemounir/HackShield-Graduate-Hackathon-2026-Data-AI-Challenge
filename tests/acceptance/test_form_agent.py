"""SPEC-02 acceptance tests: form and policy specialist (one test per AC)."""

from __future__ import annotations

import builtins
import io
import json
import os
import sys
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import jsonschema
import pytest

from vericlaim.agents.form import FormSpecialist
from vericlaim.contracts import (
    Claim,
    ClaimContext,
    ConsistencyReport,
    ErrorState,
    Evidence,
    EvidenceStore,
    FraudAssessment,
    Policy,
    Specialist,
    SpecialistResult,
    SpecialistStatus,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
DATASET = REPO_ROOT / "data" / "synthetic-dataset"
SCHEMA = REPO_ROOT / "contracts" / "evidence-store.schema.json"

FORM_IDS_BASE = {
    "ev-form-incident-date",
    "ev-form-incident-type",
    "ev-form-declared-amount",
    "ev-form-attachments",
}
POLICY_IDS = {"ev-policy-period", "ev-policy-coverage", "ev-policy-deductible"}


def _load(name: str) -> list[dict[str, Any]]:
    data: list[dict[str, Any]] = json.loads((DATASET / name).read_text(encoding="utf-8"))
    return data


def make_ctx(
    claim_id: str,
    *,
    incident_date: str | None = None,
    declared_at: datetime | None = None,
    with_policy: bool = True,
    base_dir: Path = DATASET,
) -> ClaimContext:
    raw = next(c for c in _load("claims.json") if c["claim_id"] == claim_id)
    claim = Claim.model_validate(raw)
    if incident_date is not None:
        claim = claim.model_copy(
            update={
                "incident": claim.incident.model_copy(
                    update={"date": date.fromisoformat(incident_date)}
                )
            }
        )
    if declared_at is not None:
        claim = claim.model_copy(update={"declared_at": declared_at})
    policy: Policy | None = None
    if with_policy:
        raw_pol = next(p for p in _load("policies.json") if p["policy_id"] == raw["policy_id"])
        policy = Policy.model_validate(raw_pol)
    return ClaimContext(claim=claim, policy=policy, base_dir=base_dir)


def by_id(result: SpecialistResult) -> dict[str, Evidence]:
    return {e.evidence_id: e for e in result.evidences}


async def run(ctx: ClaimContext) -> SpecialistResult:
    return await FormSpecialist().run(ctx)


async def test_ac1_clm001_produces_seven_form_and_policy_evidences() -> None:
    result = await run(make_ctx("CLM-SYN-001"))
    assert result.status is SpecialistStatus.OK
    ev = by_id(result)
    assert set(ev) == FORM_IDS_BASE | POLICY_IDS
    assert len(result.evidences) == 7
    assert "ev-form-declared-at" not in ev
    assert all(e.confidence == 1.0 for e in result.evidences)
    assert ev["ev-form-incident-date"].attributes["incident_date"] == "2026-11-17"
    assert ev["ev-form-incident-type"].attributes["incident_type"] == "collision"
    assert ev["ev-form-incident-type"].attributes["description"] == "Lateral impact while parking."
    assert ev["ev-form-declared-amount"].attributes["amount_eur"] == 1850.0
    att = ev["ev-form-attachments"].attributes
    assert set(att) == {
        "n_image",
        "n_document",
        "n_audio",
        "has_damage_image",
        "has_repair_document",
    }
    assert att["has_damage_image"] is True
    assert att["has_repair_document"] is True
    assert att["n_image"] == 1
    assert att["n_document"] == 1
    assert att["n_audio"] == 0


async def test_ac2_clm001_policy_period_coverage_deductible() -> None:
    ev = by_id(await run(make_ctx("CLM-SYN-001")))
    period = ev["ev-policy-period"].attributes
    assert period["effective_from"] == "2026-01-01"
    assert period["effective_to"] == "2026-12-31"
    assert period["incident_within_period"] is True
    cov = ev["ev-policy-coverage"].attributes
    assert cov["required_coverage"] == "collision_damage"
    assert cov["incident_type_covered"] is True
    assert cov["coverage"] == ["collision_damage", "theft", "glass"]
    assert ev["ev-policy-deductible"].attributes["deductible_eur"] == 300.0


async def test_ac3_clm004_mechanical_failure_not_covered() -> None:
    ev = by_id(await run(make_ctx("CLM-SYN-004")))
    cov = ev["ev-policy-coverage"]
    assert cov.attributes["required_coverage"] is None
    assert cov.attributes["incident_type_covered"] is False
    assert cov.claim == (
        "La police POL-SYN-AUTO-004 ne contient pas la garantie requise pour un incident "
        "de type mechanical_failure : aucune garantie ne correspond à ce type."
    )


async def test_ac4_clm003_days_since_policy_start_and_deductible() -> None:
    ev = by_id(await run(make_ctx("CLM-SYN-003")))
    assert ev["ev-policy-period"].attributes["days_since_policy_start"] == 177
    assert ev["ev-policy-deductible"].attributes["deductible_eur"] == 750.0


async def test_ac5_clm002_has_no_repair_document() -> None:
    att = by_id(await run(make_ctx("CLM-SYN-002")))["ev-form-attachments"].attributes
    assert att["has_repair_document"] is False
    assert att["n_image"] == 1


@pytest.mark.parametrize(
    ("incident_date", "expected"),
    [
        ("2025-12-31", False),
        ("2026-01-01", True),
        ("2026-12-31", True),
        ("2027-01-05", False),
    ],
)
async def test_ac6_period_boundary_is_inclusive(incident_date: str, expected: bool) -> None:
    ev = by_id(await run(make_ctx("CLM-SYN-001", incident_date=incident_date)))
    period = ev["ev-policy-period"]
    assert period.attributes["incident_within_period"] is expected
    where = "pendant la période" if expected else "en dehors de la période"
    assert period.claim == (
        f"L'incident du {incident_date} survient {where} de garantie de la police "
        "POL-SYN-AUTO-001 (2026-01-01 au 2026-12-31)."
    )


@pytest.mark.parametrize(
    ("declared_at", "n_form"),
    [(None, 4), (datetime(2026, 11, 20, 8, 0, tzinfo=UTC), 5)],
)
async def test_ac7_missing_policy_gives_invalid_input_with_policy_id(
    declared_at: datetime | None, n_form: int
) -> None:
    result = await run(make_ctx("CLM-SYN-001", with_policy=False, declared_at=declared_at))
    assert result.status is SpecialistStatus.INVALID_INPUT
    assert any(
        e.state is ErrorState.INVALID_INPUT and "POL-SYN-AUTO-001" in e.message
        for e in result.errors
    )
    ids = {e.evidence_id for e in result.evidences}
    assert not any(i.startswith("ev-policy-") for i in ids)
    expected = FORM_IDS_BASE | ({"ev-form-declared-at"} if declared_at is not None else set())
    assert ids == expected
    assert len(result.evidences) == n_form
    assert ("ev-form-declared-at" in ids) is (declared_at is not None)


async def test_ac8_reporting_delay_days() -> None:
    declared = datetime(2026, 11, 20, 8, 0, tzinfo=UTC)
    ev = by_id(await run(make_ctx("CLM-SYN-001", declared_at=declared)))
    assert "ev-form-declared-at" in ev
    item = ev["ev-form-declared-at"]
    assert item.source_ref == "claim#/declared_at"
    assert item.confidence == 1.0
    assert set(item.attributes) == {"declared_at", "reporting_delay_days"}
    assert item.attributes["reporting_delay_days"] == 3
    assert datetime.fromisoformat(item.attributes["declared_at"]) == declared


async def test_ac15_naive_declared_at_is_interpreted_as_utc() -> None:
    naive = datetime(2026, 11, 20, 8, 0, 0)
    ev = by_id(await run(make_ctx("CLM-SYN-001", declared_at=naive)))
    attrs = ev["ev-form-declared-at"].attributes
    assert attrs["declared_at"] == "2026-11-20T08:00:00+00:00"
    assert attrs["reporting_delay_days"] == 3


async def test_ac9_two_runs_are_equal_and_ordered() -> None:
    ctx = make_ctx("CLM-SYN-001")
    first = await run(ctx)
    second = await run(ctx)
    assert first.status is SpecialistStatus.OK
    assert first.evidences
    assert first.model_dump(exclude={"duration_ms"}) == second.model_dump(exclude={"duration_ms"})
    assert [e.evidence_id for e in first.evidences] == [e.evidence_id for e in second.evidences]


# Audit hooks cannot be removed: one process-wide hook, armed only around ``run`` (AC-10).
_AUDIT: dict[str, Any] = {"armed": False, "installed": False, "sink": []}


def _audit(event: str, args: tuple[Any, ...]) -> None:
    if _AUDIT["armed"] and event == "open":
        _AUDIT["sink"].append(str(args[0]))


def _install_audit_hook() -> None:
    if not _AUDIT["installed"]:
        sys.addaudithook(_audit)
        _AUDIT["installed"] = True


async def test_ac10_no_file_access_during_run(monkeypatch: pytest.MonkeyPatch) -> None:
    ghost = REPO_ROOT / "does" / "not" / "exist"
    assert not ghost.exists()
    # Build every context BEFORE neutralising file access.
    ctx_ref = make_ctx("CLM-SYN-001")
    ctx_ghost = make_ctx("CLM-SYN-001", base_dir=ghost)

    def forbidden(*_args: object, **_kwargs: object) -> Any:
        raise AssertionError("REQ-5: the form agent must not read any file")

    opened: list[str] = []
    _AUDIT["sink"] = opened
    _install_audit_hook()
    monkeypatch.setattr(builtins, "open", forbidden)
    monkeypatch.setattr(io, "open", forbidden)
    monkeypatch.setattr(os, "open", forbidden)
    monkeypatch.setattr(Path, "open", forbidden)
    monkeypatch.setattr(Path, "read_text", forbidden)
    monkeypatch.setattr(Path, "read_bytes", forbidden)
    _AUDIT["armed"] = True
    try:
        reference = await run(ctx_ref)
        result = await run(ctx_ghost)
    finally:
        _AUDIT["armed"] = False
        monkeypatch.undo()
    assert opened == [], f"REQ-5: files opened during run: {opened}"

    for res in (reference, result):
        assert res.status is SpecialistStatus.OK
        assert len(res.evidences) == 7
        ev = by_id(res)
        assert set(ev) == FORM_IDS_BASE | POLICY_IDS
        assert ev["ev-form-incident-date"].attributes["incident_date"] == "2026-11-17"
        assert ev["ev-form-declared-amount"].attributes["amount_eur"] == 1850.0
        assert ev["ev-policy-period"].attributes["incident_within_period"] is True
        assert ev["ev-policy-coverage"].attributes["incident_type_covered"] is True
        assert ev["ev-policy-deductible"].attributes["deductible_eur"] == 300.0
        assert ev["ev-form-attachments"].attributes["has_damage_image"] is True
        assert ev["ev-form-attachments"].attributes["has_repair_document"] is True
    assert result.evidences == reference.evidences


@pytest.mark.parametrize("claim_id", ["CLM-SYN-001", "CLM-SYN-002", "CLM-SYN-003", "CLM-SYN-004"])
async def test_ac11_evidences_build_a_schema_valid_store(claim_id: str) -> None:
    result = await run(make_ctx(claim_id))
    store = EvidenceStore(
        claim_id=claim_id,
        evidences=result.evidences,
        fraud=FraudAssessment(score=0.0),
        consistency=ConsistencyReport(status="consistent"),
    )
    assert len(store.evidences) == 7
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    jsonschema.validate(store.model_dump(mode="json"), schema)


async def test_ac13_collision_with_glass_only_policy_is_not_covered() -> None:
    ctx = make_ctx("CLM-SYN-001")
    assert ctx.policy is not None
    glass_only = ctx.policy.model_copy(update={"coverage": ["glass"]})
    ev = by_id(await run(ctx.model_copy(update={"policy": glass_only})))
    cov = ev["ev-policy-coverage"].attributes
    assert cov["required_coverage"] == "collision_damage"
    assert cov["coverage"] == ["glass"]
    assert cov["incident_type_covered"] is False


EXPECTED_REFS_AND_KEYS: dict[str, tuple[str, set[str]]] = {
    "ev-form-incident-date": ("claim#/incident/date", {"incident_date"}),
    "ev-form-incident-type": ("claim#/incident/type", {"incident_type", "description"}),
    "ev-form-declared-amount": ("claim#/estimated_amount_eur", {"amount_eur"}),
    "ev-form-attachments": (
        "claim#/attachments",
        {"n_image", "n_document", "n_audio", "has_damage_image", "has_repair_document"},
    ),
    "ev-policy-period": (
        "policy:POL-SYN-AUTO-001#effective_dates",
        {"effective_from", "effective_to", "incident_within_period", "days_since_policy_start"},
    ),
    "ev-policy-coverage": (
        "policy:POL-SYN-AUTO-001#coverage",
        {"coverage", "required_coverage", "incident_type_covered"},
    ),
    "ev-policy-deductible": ("policy:POL-SYN-AUTO-001#deductible_eur", {"deductible_eur"}),
}


async def test_ac14_source_refs_and_attribute_keys_are_exact() -> None:
    result = await run(make_ctx("CLM-SYN-001"))
    ev = by_id(result)
    assert set(ev) == set(EXPECTED_REFS_AND_KEYS)
    for evidence_id, (source_ref, keys) in EXPECTED_REFS_AND_KEYS.items():
        assert ev[evidence_id].source_ref == source_ref, evidence_id
        assert set(ev[evidence_id].attributes) == keys, evidence_id


def test_ac12_form_specialist_satisfies_specialist_protocol() -> None:
    obj = FormSpecialist()
    assert obj.name == "form"
    assert isinstance(obj, Specialist)
