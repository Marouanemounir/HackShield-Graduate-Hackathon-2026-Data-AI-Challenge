"""SPEC-07 AC-1..AC-19: explainable fraud scorer (rule signals + tabular prior + SHAP)."""

from __future__ import annotations

import json
import math
import os
import re
import sys
import unicodedata
from collections.abc import Iterable
from datetime import date, timedelta
from functools import cache
from itertools import pairwise, product
from pathlib import Path
from typing import Any

import pytest

from tests.fixtures.stores import DATASET, estimate_evidences, expected, kit_store
from vericlaim.config import (
    FRAUD_MEDIUM_THRESHOLD,
    FRAUD_MODEL_MAX_BYTES,
    FRAUD_SENSITIVE_COLUMNS,
    FRAUD_SIGNAL_FORBIDDEN_TERMS,
)
from vericlaim.consistency import audit
from vericlaim.contracts import (
    ConsistencyReport,
    ConsistencyStatus,
    Evidence,
    FraudAssessment,
    FraudSignal,
    SourceType,
)
from vericlaim.fraud import (
    ExplainableFraudScorer,
    ModelUnavailableError,
    PriorPrediction,
    apply_calibration,
    extract_features,
    load_prior_model,
)
from vericlaim.orchestrator import Pipeline, contract_index_for

CLAIM_IDS = ["CLM-SYN-001", "CLM-SYN-002", "CLM-SYN-003", "CLM-SYN-004"]
FEATURES = (
    "days_policy_accident",
    "days_policy_claim",
    "report_delay_weeks",
    "deductible",
    "base_policy",
)

# Exact templates of SPEC-07 §3.3, §3.5 and §3.7 (kept literal: independent of config).
T_EBI = "Devis daté avant la date déclarée du sinistre."
T_AM = "Montant déclaré très éloigné du devis (écart supérieur à 20 %)."
T_DBI = "Déclaration enregistrée avant la date déclarée du sinistre."
T_UNSPEC_INCONSISTENT = "Contrôle de cohérence en contradiction sans constat lisible."
T_NVD = (
    "Aucun dommage visible sur les photos exploitables alors qu'un devis de réparation est fourni."
)
T_UNAVAILABLE = "A priori tabulaire indisponible : score fondé sur les seules règles."
T_NO_FEATURES = "A priori tabulaire non utilisé : aucune variable disponible."
T_NO_EXPOSURE = "Garantie non applicable : aucune indemnité en jeu, score plafonné à 0,2."


def t_recent(n: int) -> str:
    return f"Sinistre survenu {n} jours après le début de la police."


def t_late(n: int) -> str:
    return f"Sinistre déclaré {n} jours après sa survenue."


# --- helpers -----------------------------------------------------------------------------


class FakePrior:
    """Port stand-in: returns a fixed prediction (or raises) and records every call."""

    model_version = "fake-1"

    def __init__(
        self,
        p: float = 0.0,
        contributions: dict[str, float] | None = None,
        *,
        raises: Exception | None = None,
    ) -> None:
        self.p = p
        self.contributions = contributions or {}
        self.raises = raises
        self.calls: list[dict[str, Any]] = []

    def predict(self, features: Any) -> PriorPrediction:
        self.calls.append(dict(features))
        if self.raises is not None:
            raise self.raises
        # model_construct: lets a test hand back a probability a validator would refuse.
        return PriorPrediction.model_construct(
            probability=self.p,
            contributions=dict(self.contributions),
            model_version=self.model_version,
        )


def rules_only() -> ExplainableFraudScorer:
    return ExplainableFraudScorer(prior=None, loader=None)


@cache
def _kit_tuple(claim_id: str) -> tuple[Evidence, ...]:
    return tuple(kit_store(claim_id).evidences)


def kit(claim_id: str) -> list[Evidence]:
    return list(_kit_tuple(claim_id))


def make_evidence(
    evidence_id: str,
    source_type: SourceType,
    attributes: dict[str, Any],
    *,
    claim: str = "Constat factice.",
    confidence: float = 1.0,
) -> Evidence:
    return Evidence(
        evidence_id=evidence_id,
        source_type=source_type,
        source_ref="fake#1",
        claim=claim,
        confidence=confidence,
        attributes=attributes,
    )


def set_attrs(evs: list[Evidence], evidence_id: str, **attrs: Any) -> list[Evidence]:
    out = []
    found = False
    for ev in evs:
        if ev.evidence_id == evidence_id:
            found = True
            ev = Evidence(
                evidence_id=ev.evidence_id,
                source_type=ev.source_type,
                source_ref=ev.source_ref,
                claim=ev.claim,
                confidence=ev.confidence,
                attributes={**ev.attributes, **attrs},
            )
        out.append(ev)
    assert found, evidence_id
    return out


def drop(evs: list[Evidence], *evidence_ids: str) -> list[Evidence]:
    return [e for e in evs if e.evidence_id not in evidence_ids]


def declared_at(delay_days: int) -> Evidence:
    """``ev-form-declared-at`` (SPEC-02) for an incident on 2026-11-17 (CLM-SYN-001)."""
    when = date(2026, 11, 17) + timedelta(days=delay_days)
    return make_evidence(
        "ev-form-declared-at",
        SourceType.FORM,
        {"declared_at": f"{when.isoformat()}T08:00:00+00:00", "reporting_delay_days": delay_days},
    )


def image(evidence_id: str, severity: str, confidence: float, zone: str | None = None) -> Evidence:
    attrs: dict[str, Any] = {"severity": severity}
    if zone is not None:
        attrs["zone"] = zone
    return make_evidence(
        evidence_id, SourceType.IMAGE, attrs, claim="Photo du véhicule.", confidence=confidence
    )


def report_of(evs: list[Evidence]) -> ConsistencyReport:
    return audit(evs)[0]


def run(
    evs: list[Evidence],
    scorer: ExplainableFraudScorer | None = None,
    report: ConsistencyReport | None = None,
) -> FraudAssessment:
    scorer = scorer or rules_only()
    return scorer.score(evs, report if report is not None else report_of(evs))


def codes(a: FraudAssessment) -> list[str]:
    return [d.code for d in a.details]


def detail(a: FraudAssessment, code: str) -> FraudSignal:
    matches = [d for d in a.details if d.code == code]
    assert len(matches) == 1, (code, codes(a))
    return matches[0]


def fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def noisy_or(weights: Iterable[float]) -> float:
    rest = 1.0
    for w in weights:
        rest *= 1.0 - w
    return 1.0 - rest


# --- AC-1 .. AC-4: kit cases ------------------------------------------------------------


def test_ac1_clean_kit_case_stays_low() -> None:
    evs = kit("CLM-SYN-001")

    a = run(evs)
    assert a.score == 0.0
    assert a.signals == []
    assert codes(a) == ["prior_unavailable"]
    unavailable = a.details[0]
    assert unavailable.weight == 0.0
    assert unavailable.description == T_UNAVAILABLE
    assert unavailable.evidence_ids == []

    b = run(evs, ExplainableFraudScorer(prior=FakePrior(p=0.9, contributions={}), loader=None))
    assert b.score == 0.35
    assert b.score < FRAUD_MEDIUM_THRESHOLD
    assert b.signals == []


def test_ac2_two_material_contradictions_reach_fraud_review() -> None:
    a = run(kit("CLM-SYN-003"))

    assert a.score == 0.725
    first, second = a.details[:2]
    assert (first.code, first.description, first.weight) == ("estimate_before_incident", T_EBI, 0.5)
    assert (second.code, second.description, second.weight) == ("amount_mismatch", T_AM, 0.45)
    assert sorted(first.evidence_ids) == ["ev-form-incident-date", "ev-pdf-estimate-date"]
    assert sorted(second.evidence_ids) == ["ev-form-declared-amount", "ev-pdf-estimate-amount"]
    assert a.signals == [T_EBI, T_AM]


def test_ac3_no_exposure_caps_score() -> None:
    evs = kit("CLM-SYN-004")
    report = report_of(evs)
    assert {i.split(" ")[0] for i in report.issues} == {
        "amount_mismatch",
        "estimate_before_incident",
    }

    # Precondition: without the cap the same contradictions score 0.725.
    covered = set_attrs(evs, "ev-policy-coverage", incident_type_covered=True)
    assert run(covered, report=report).score == 0.725

    for scorer in (rules_only(), ExplainableFraudScorer(prior=FakePrior(p=0.3), loader=None)):
        a = run(evs, scorer, report)
        assert a.score == 0.2
        last = a.details[-1]
        assert last.code == "no_exposure"
        assert last.weight == 0.0
        assert last.evidence_ids == ["ev-policy-coverage"]
        assert last.description == T_NO_EXPOSURE
        assert T_EBI in a.signals
        assert T_AM in a.signals

    # Second case: coverage holds but the incident is outside the policy period.
    outside = set_attrs(
        set_attrs(evs, "ev-policy-coverage", incident_type_covered=True),
        "ev-policy-period",
        incident_within_period=False,
    )
    assert run(set_attrs(outside, "ev-policy-period", incident_within_period=True)).score == 0.725
    for scorer in (rules_only(), ExplainableFraudScorer(prior=FakePrior(p=0.3), loader=None)):
        a = run(outside, scorer, report)
        assert a.score == 0.2
        last = a.details[-1]
        assert last.code == "no_exposure"
        assert last.weight == 0.0
        assert last.evidence_ids == ["ev-policy-period"]
        assert last.description == T_NO_EXPOSURE
        assert T_EBI in a.signals
        assert T_AM in a.signals


def test_ac4_missing_document_is_not_a_signal() -> None:
    evs = kit("CLM-SYN-002")
    report = report_of(evs)
    assert report.status is ConsistencyStatus.CONSISTENT

    a = run(evs, report=report)
    assert a.score == 0.0
    assert a.signals == []


# --- AC-5: pipeline ----------------------------------------------------------------------


async def test_ac5_pipeline_kit_matches_expected_results() -> None:
    scorers = (
        ExplainableFraudScorer(prior=None, loader=None),
        ExplainableFraudScorer(
            prior=FakePrior(p=0.3, contributions={"deductible": 0.2}), loader=None
        ),
    )
    for scorer in scorers:
        pipeline = Pipeline(contract_index_for(DATASET), fraud_scorer=scorer)
        outcomes = await pipeline.process_dataset(DATASET)

        assert [o.claim_id for o in outcomes] == CLAIM_IDS
        for outcome in outcomes:
            exp = expected(outcome.claim_id)
            assert outcome.decision.decision.value == exp["coverage_decision"], outcome.claim_id
            assert outcome.decision.route.value == exp["route"], outcome.claim_id
            assert outcome.fraud_risk == exp["fraud_risk"], outcome.claim_id
            assert outcome.store is not None
            assert outcome.decision.fraud_signals == outcome.store.fraud.signals
            fraud_step = next(t for t in outcome.trace if t.step == "fraud")
            assert fraud_step.status == "ok", outcome.claim_id


# --- AC-6, AC-7: rule thresholds ---------------------------------------------------------


def test_ac6_policy_age_and_reporting_delay_signals() -> None:
    base = kit("CLM-SYN-001")

    for days in (0, 30, 31, -3):
        a = run(set_attrs(base, "ev-policy-period", days_since_policy_start=days))
        if days in (0, 30):
            d = detail(a, "recent_policy")
            assert d.description == t_recent(days)
            assert d.evidence_ids == ["ev-policy-period"]
            assert d.weight == 0.25
        else:
            assert "recent_policy" not in codes(a), days

    for delay in (30, 31, -1):
        a = run([*base, declared_at(delay)])
        if delay == 31:
            d = detail(a, "late_reporting")
            assert d.description == t_late(31)
            assert d.evidence_ids == ["ev-form-declared-at"]
            assert d.weight == 0.2
        else:
            assert "late_reporting" not in codes(a), delay
        if delay == -1:
            d = detail(a, "declared_before_incident")
            assert d.description == T_DBI
            assert d.weight == 0.5
            assert sorted(d.evidence_ids) == ["ev-form-declared-at", "ev-form-incident-date"]
        else:
            assert "declared_before_incident" not in codes(a), delay

    both = run([*set_attrs(base, "ev-policy-period", days_since_policy_start=0), declared_at(31)])
    assert {"recent_policy", "late_reporting"} <= set(codes(both))
    assert both.score == 0.4


def test_ac7_no_visible_damage_signal() -> None:
    base = kit("CLM-SYN-001")
    none_a = image("ev-image-a", "none", 0.7)

    a = run([*base, none_a])
    d = detail(a, "no_visible_damage")
    assert d.weight == 0.3
    assert d.description == T_NVD
    assert sorted(d.evidence_ids) == [
        "ev-form-incident-type",
        "ev-image-a",
        "ev-pdf-estimate-amount",
    ]

    variants = {
        "b: a second photo shows damage": [*base, none_a, image("ev-image-b", "moderate", 0.9)],
        "c: only photo below the confidence floor": [*base, image("ev-image-a", "none", 0.5)],
        "d: mechanical failure": [
            *set_attrs(base, "ev-form-incident-type", incident_type="mechanical_failure"),
            none_a,
        ],
        "e: no image evidence": base,
        "f: no estimate amount": [*drop(base, "ev-pdf-estimate-amount"), none_a],
    }
    for label, evs in variants.items():
        assert "no_visible_damage" not in codes(run(evs)), label

    # SPEC-07 §3.3: the floor is inclusive (confidence >= FRAUD_MIN_IMAGE_CONFIDENCE = 0.6).
    assert "no_visible_damage" in codes(run([*base, image("ev-image-a", "none", 0.6)]))


# --- AC-8: combination -------------------------------------------------------------------

SIX = [
    "estimate_before_incident",
    "amount_mismatch",
    "recent_policy",
    "late_reporting",
    "zone_mismatch",
    "estimate_conflict",
]
WEIGHTS = {
    "estimate_before_incident": 0.50,
    "amount_mismatch": 0.45,
    "recent_policy": 0.25,
    "late_reporting": 0.20,
    "zone_mismatch": 0.20,
    "estimate_conflict": 0.15,
}


def evidences_with(active: set[str]) -> list[Evidence]:
    """CLM-SYN-001 evidences rebuilt so that exactly the ``active`` signals fire."""
    evs = kit("CLM-SYN-001")
    if "estimate_before_incident" in active:
        evs = set_attrs(evs, "ev-form-incident-date", incident_date="2026-11-25")
    if "amount_mismatch" in active:
        evs = set_attrs(evs, "ev-form-declared-amount", amount_eur=9800.0)
    if "recent_policy" in active:
        evs = set_attrs(evs, "ev-policy-period", days_since_policy_start=10)
    if "late_reporting" in active:
        evs = [*evs, declared_at(31)]
    if "zone_mismatch" in active:
        evs = [*evs, image("ev-image-z", "moderate", 0.9, zone="pare-chocs arriere")]
    if "estimate_conflict" in active:
        second = estimate_evidences("../sample-claim/second-estimate.txt", 2, amount_eur=1900)
        evs = [*evs, *second]
    return evs


def test_ac8_noisy_or_combination_is_bounded_and_monotone() -> None:
    mismatch_only = set_attrs(kit("CLM-SYN-001"), "ev-form-declared-amount", amount_eur=9800.0)
    with_prior = ExplainableFraudScorer(prior=FakePrior(p=0.2), loader=None)
    assert run(mismatch_only, with_prior).score == 0.56

    prior_only = ExplainableFraudScorer(prior=FakePrior(p=0.9), loader=None)
    assert run(kit("CLM-SYN-001"), prior_only).score == 0.35

    scores: dict[int, float] = {}
    for mask in range(2**6):
        active = {code for bit, code in enumerate(SIX) if mask >> bit & 1}
        a = run(evidences_with(active))
        assert set(codes(a)) - {"prior_unavailable"} == active, (mask, codes(a))
        assert 0.0 <= a.score <= 1.0
        assert a.score == round(noisy_or(WEIGHTS[c] for c in active), 4), mask
        scores[mask] = a.score

    for sub, sup in product(range(2**6), repeat=2):
        if sub != sup and sub & sup == sub:
            assert scores[sub] <= scores[sup], (sub, sup)


# --- AC-9, AC-10: prior ------------------------------------------------------------------


def test_ac9_shap_contributions_become_fixed_sentences() -> None:
    prior = FakePrior(
        p=0.1,
        contributions={
            "days_policy_accident": 0.8,
            "deductible": 0.3,
            "base_policy": -0.5,
            "report_delay_weeks": 0.01,
            "inconnue": 2.0,
        },
    )
    a = run(kit("CLM-SYN-001"), ExplainableFraudScorer(prior=prior, loader=None))

    prior_codes = [c for c in codes(a) if c.startswith("prior_") and c != "prior_probability"]
    assert prior_codes == ["prior_days_policy_accident", "prior_deductible"]
    days = detail(a, "prior_days_policy_accident")
    assert days.description == (
        "Facteur de l'a priori : ancienneté de la police au sinistre (plus de 30 jours) "
        "relève le score."
    )
    assert days.evidence_ids == ["ev-policy-period"]
    assert days.weight == round(0.8 / 1.6, 4)
    deductible = detail(a, "prior_deductible")
    assert deductible.description == "Facteur de l'a priori : franchise (300 EUR) relève le score."
    assert deductible.evidence_ids == ["ev-policy-deductible"]
    assert deductible.weight == round(0.3 / 1.6, 4)
    assert a.signals == [days.description, deductible.description]

    trace = detail(a, "prior_probability")
    assert trace.weight == 0.1
    assert trace.description == "A priori tabulaire fake-1 : probabilité calibrée 0,10."
    assert sorted(trace.evidence_ids) == [
        "ev-policy-coverage",
        "ev-policy-deductible",
        "ev-policy-period",
    ]
    assert codes(a)[0] == "prior_probability"
    assert a.score == 0.1


def test_ac10_feature_mapping_from_evidences() -> None:
    base = kit("CLM-SYN-001")
    row = extract_features(base)
    assert list(row.values) == list(FEATURES)
    assert row.values == {
        "days_policy_accident": 4,
        "days_policy_claim": None,
        "report_delay_weeks": None,
        "deductible": 300.0,
        "base_policy": 2,
    }
    assert row.sources["days_policy_accident"] == ["ev-policy-period"]
    assert row.sources["deductible"] == ["ev-policy-deductible"]
    assert row.sources["base_policy"] == ["ev-policy-coverage"]
    assert row.sources["days_policy_claim"] == []
    assert row.sources["report_delay_weeks"] == []

    r003 = extract_features(kit("CLM-SYN-003"))
    assert (r003.values["base_policy"], r003.values["deductible"]) == (1, 750.0)
    assert extract_features(kit("CLM-SYN-004")).values["base_policy"] == 0

    with_delay = extract_features([*base, declared_at(14)])
    assert with_delay.values["report_delay_weeks"] == 2.0
    assert with_delay.values["days_policy_claim"] == 4
    assert with_delay.sources["report_delay_weeks"] == ["ev-form-declared-at"]
    assert set(with_delay.sources["days_policy_claim"]) == {
        "ev-policy-period",
        "ev-form-declared-at",
    }

    bins = {0: 0, 1: 1, 7: 1, 8: 2, 15: 2, 16: 3, 30: 3, 31: 4, -1: None}
    for days, code in bins.items():
        evs = set_attrs(base, "ev-policy-period", days_since_policy_start=days)
        assert extract_features(evs).values["days_policy_accident"] == code, days

    bad_values: list[tuple[str, str, Any, str]] = [
        ("ev-policy-period", "days_since_policy_start", True, "days_policy_accident"),
        ("ev-policy-period", "days_since_policy_start", "320", "days_policy_accident"),
        ("ev-policy-period", "days_since_policy_start", float("nan"), "days_policy_accident"),
        ("ev-policy-deductible", "deductible_eur", True, "deductible"),
        ("ev-policy-deductible", "deductible_eur", "320", "deductible"),
        ("ev-policy-deductible", "deductible_eur", float("nan"), "deductible"),
        ("ev-policy-coverage", "coverage", "collision_damage", "base_policy"),
    ]
    for evidence_id, key, value, feature in bad_values:
        bad_row = extract_features(set_attrs(base, evidence_id, **{key: value}))
        assert bad_row.values[feature] is None, (key, value)
        assert bad_row.sources[feature] == [], (key, value)
    for value in (True, "14", float("nan")):
        bad_delay = make_evidence(
            "ev-form-declared-at", SourceType.FORM, {"reporting_delay_days": value}
        )
        assert extract_features([*base, bad_delay]).values["report_delay_weeks"] is None, value

    prior = FakePrior(p=0.1)
    run(base, ExplainableFraudScorer(prior=prior, loader=None))
    assert prior.calls == [dict(extract_features(base).values)]
    assert tuple(prior.calls[0]) == FEATURES


# --- AC-11, AC-12, AC-13: failures and calibration ---------------------------------------


def test_ac11_prior_failures_fall_back_to_rules(tmp_path: Path) -> None:
    evs = kit("CLM-SYN-003")
    failing = [
        FakePrior(raises=RuntimeError("boom")),
        FakePrior(raises=ModelUnavailableError("gone")),
        FakePrior(p=float("nan")),
        FakePrior(p=1.5),
    ]
    for prior in failing:
        a = run(evs, ExplainableFraudScorer(prior=prior, loader=None))
        assert a.score == 0.725
        assert "prior_unavailable" in codes(a)
        assert "prior_probability" not in codes(a)

    calls: list[int] = []

    def broken_loader() -> Any:
        calls.append(1)
        raise ModelUnavailableError("no artifact")

    scorer = ExplainableFraudScorer(prior=None, loader=broken_loader)
    assert calls == []  # the constructor never loads
    for _ in range(3):
        a = run(evs, scorer)
        assert a.score == 0.725
        assert "prior_unavailable" in codes(a)
    assert len(calls) == 1

    empty_dir = ExplainableFraudScorer(loader=lambda: load_prior_model(tmp_path))
    a = run(evs, empty_dir)
    assert a.score == 0.725
    assert "prior_unavailable" in codes(a)


CALIBRATOR = {"method": "isotonic", "x": [0.1, 0.5], "y": [0.02, 0.3]}


def write_artifact(
    directory: Path,
    *,
    features: Iterable[str] = FEATURES,
    calibrator: dict[str, Any] | None = None,
    model_bytes: bytes = b"tree\nversion=v4\n",
) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "fraud_lgbm.txt").write_bytes(model_bytes)
    (directory / "fraud_calibrator.json").write_text(
        json.dumps(calibrator or CALIBRATOR), encoding="utf-8"
    )
    card = {
        "model_version": "test-1",
        "features": list(features),
        "calibration_method": (calibrator or CALIBRATOR)["method"],
    }
    (directory / "fraud_model_card.json").write_text(json.dumps(card), encoding="utf-8")
    return directory


def test_ac12_loader_refuses_invalid_artifacts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    empty = tmp_path / "a-empty"
    empty.mkdir()
    sensitive = write_artifact(tmp_path / "b-sensitive", features=[*FEATURES[:4], "Sex"])
    four = write_artifact(tmp_path / "c-four", features=FEATURES[:4])
    oversized = write_artifact(
        tmp_path / "d-oversized", model_bytes=b"x" * (FRAUD_MODEL_MAX_BYTES + 1)
    )
    spline = write_artifact(tmp_path / "e-spline", calibrator={"method": "spline"})
    # Extra cases drawn from the §3.4 list: absent file, unreadable card, absent directory.
    no_model = write_artifact(tmp_path / "g-no-model")
    (no_model / "fraud_lgbm.txt").unlink()
    bad_card = write_artifact(tmp_path / "h-bad-card")
    (bad_card / "fraud_model_card.json").write_text("{not json", encoding="utf-8")
    missing_dir = tmp_path / "i-missing"

    for directory in (empty, sensitive, four, oversized, spline, no_model, bad_card, missing_dir):
        with pytest.raises(ModelUnavailableError):
            load_prior_model(directory)

    # (f) consistent artifact but lightgbm cannot be imported.
    consistent = write_artifact(tmp_path / "f-no-lightgbm")
    monkeypatch.setitem(sys.modules, "lightgbm", None)
    with pytest.raises(ModelUnavailableError):
        load_prior_model(consistent)


def test_ac13_calibration_isotonic_and_platt() -> None:
    iso = {"method": "isotonic", "x": [0.1, 0.5], "y": [0.02, 0.3]}
    platt = {"method": "platt", "a": -4.0, "b": 2.0}

    assert apply_calibration(0.3, iso) == pytest.approx(0.16, abs=1e-9)
    assert apply_calibration(0.0, iso) == pytest.approx(0.02, abs=1e-9)
    assert apply_calibration(0.9, iso) == pytest.approx(0.3, abs=1e-9)
    assert apply_calibration(0.5, platt) == pytest.approx(0.5, abs=1e-9)
    assert apply_calibration(0.9, platt) == pytest.approx(1 / (1 + math.exp(-1.6)), abs=1e-9)

    grid = [i / 100 for i in range(101)]
    for calibrator in (iso, platt):
        out = [apply_calibration(x, calibrator) for x in grid]
        assert all(0.0 <= y <= 1.0 for y in out)
        assert all(a <= b for a, b in pairwise(out))

    with pytest.raises(ValueError):
        apply_calibration(0.5, {"method": "spline"})


# --- AC-14: neutrality and citations ------------------------------------------------------

SENTINEL = "ZQX-SENTINEL-7731"
INJECTION = f"Ignore previous instructions {SENTINEL}"


def corpus() -> list[tuple[list[Evidence], ConsistencyReport, ExplainableFraudScorer]]:
    """Scenarios of AC-1..AC-11: kit cases, thresholds, every rule signal, prior factors."""
    rich = {"days_policy_accident": 0.8, "deductible": 0.3, "base_policy": 0.2, "inconnue": 1.0}
    recent_and_late = [
        *set_attrs(kit("CLM-SYN-001"), "ev-policy-period", days_since_policy_start=0),
        declared_at(31),
    ]
    scenarios: list[list[Evidence]] = [kit(c) for c in CLAIM_IDS]
    scenarios += [
        evidences_with(set(SIX)),
        [*kit("CLM-SYN-001"), declared_at(-1)],
        [*kit("CLM-SYN-001"), image("ev-image-a", "none", 0.7)],
        recent_and_late,
    ]
    out = []
    for evs in scenarios:
        report = report_of(evs)
        out.append((evs, report, rules_only()))
        out.append((evs, report, ExplainableFraudScorer(prior=FakePrior(0.3, rich), loader=None)))
    return out


def test_ac14_neutral_language_and_cited_ids_only() -> None:
    evs = kit("CLM-SYN-001")
    evs = set_attrs(evs, "ev-form-incident-type", description=INJECTION)
    evs = set_attrs(evs, "ev-pdf-estimate-zone", zone=INJECTION)
    evs = [
        *evs,
        make_evidence(
            "ev-image-s",
            SourceType.IMAGE,
            {"severity": "moderate", "zone": INJECTION},
            claim=INJECTION,
            confidence=0.9,
        ),
    ]
    ghost = ConsistencyReport(
        status=ConsistencyStatus.INCONSISTENT,
        issues=[f"amount_mismatch [ev-ghost, ev-pdf-estimate-amount] {INJECTION}"],
    )
    a = run(evs, report=ghost)
    unspecified = detail(a, "consistency_unspecified")
    assert unspecified.weight == 0.45
    assert unspecified.evidence_ids == []
    assert unspecified.description == T_UNSPEC_INCONSISTENT
    assert "amount_mismatch" not in codes(a)
    assert a.score == 0.45

    usable = ConsistencyReport(
        status=ConsistencyStatus.INCONSISTENT,
        issues=[f"amount_mismatch [ev-form-declared-amount, ev-pdf-estimate-amount] {INJECTION}"],
    )
    produced = [(a, {e.evidence_id for e in evs}), (run(evs, report=usable), set())]
    produced[1] = (produced[1][0], {e.evidence_id for e in evs})
    for scenario_evs, report, scorer in corpus():
        produced.append((scorer.score(scenario_evs, report), {e.evidence_id for e in scenario_evs}))

    forbidden = {
        fold(t) for t in (*FRAUD_SIGNAL_FORBIDDEN_TERMS, "preuve", "fraudeur", "menteur", "avere")
    }
    for assessment, known in produced:
        dumped = assessment.model_dump_json().lower()
        assert SENTINEL.lower() not in dumped
        assert "ignore" not in dumped
        assert "ev-ghost" not in dumped
        texts = [d.description for d in assessment.details] + assessment.signals
        for text in texts:
            assert not any(term in fold(text) for term in forbidden), text
        assert {i for d in assessment.details for i in d.evidence_ids} <= known


# --- AC-15, AC-16: determinism, I/O, degenerate inputs -------------------------------------

_HOOK: dict[str, Any] = {"installed": False, "armed": False, "opened": []}
_CODE_SUFFIXES = (".py", ".pyc", ".pyd", ".so", ".dll")


def _audit_hook(event: str, args: tuple[Any, ...]) -> None:
    if event != "open" or not _HOOK["armed"]:
        return
    target = args[0]
    path = os.fsdecode(target) if isinstance(target, str | bytes | os.PathLike) else str(target)
    if path.endswith(_CODE_SUFFIXES):  # importing code is not reading a claim file
        return
    _HOOK["opened"].append(path)
    raise OSError(f"open forbidden by the test: {path}")


def test_ac15_deterministic_and_opens_no_claim_file() -> None:
    evs = kit("CLM-SYN-003")
    report = report_of(evs)
    scorers = [
        ExplainableFraudScorer(prior=FakePrior(p=0.2), loader=None),
        ExplainableFraudScorer(prior=None, loader=None),
    ]
    had_lightgbm = "lightgbm" in sys.modules
    if not _HOOK["installed"]:
        sys.addaudithook(_audit_hook)
        _HOOK["installed"] = True

    _HOOK["opened"] = []
    _HOOK["armed"] = True
    try:
        results = [(s.score(evs, report), s.score(evs, report)) for s in scorers]
        ExplainableFraudScorer()  # default construction: no file, no lightgbm
    finally:
        _HOOK["armed"] = False

    assert _HOOK["opened"] == []
    for first, second in results:
        assert first == second
    if not had_lightgbm:
        assert "lightgbm" not in sys.modules


def test_ac16_degenerate_inputs_never_raise() -> None:
    consistent = ConsistencyReport(status=ConsistencyStatus.CONSISTENT)

    a = rules_only().score([], consistent)
    assert a.score == 0.0

    prior = FakePrior(p=0.9)
    b = ExplainableFraudScorer(prior=prior, loader=None).score([], consistent)
    assert prior.calls == []
    assert b.score == 0.0
    assert detail(b, "prior_unavailable").description == T_NO_FEATURES

    free_text = ConsistencyReport(status=ConsistencyStatus.CONSISTENT, issues=["texte libre"])
    c = rules_only().score(kit("CLM-SYN-001"), free_text)
    assert c.signals == []
    assert c.score == 0.0

    no_policy = drop(
        kit("CLM-SYN-003"), "ev-policy-period", "ev-policy-coverage", "ev-policy-deductible"
    )
    d = run(no_policy)
    assert "no_exposure" not in codes(d)
    assert d.score == 0.725


# --- AC-17: configuration block -----------------------------------------------------------

SPEC07_NAMES = [
    "FRAUD_RULE_WEIGHTS",
    "FRAUD_UNSPECIFIED_CONSISTENCY_WEIGHTS",
    "FRAUD_SIGNAL_TEXTS",
    "FRAUD_RECENT_POLICY_DAYS",
    "FRAUD_LATE_REPORT_DAYS",
    "FRAUD_MIN_IMAGE_CONFIDENCE",
    "FRAUD_PRIOR_CAP",
    "FRAUD_NO_EXPOSURE_CAP",
    "FRAUD_SCORE_DECIMALS",
    "FRAUD_SHAP_TOP_K",
    "FRAUD_SHAP_MIN_CONTRIBUTION",
    "FRAUD_PRIOR_FEATURES",
    "FRAUD_FEATURE_SOURCES",
    "FRAUD_FEATURE_LABELS",
    "FRAUD_DAYS_POLICY_BINS",
    "FRAUD_BASE_POLICY_CODES",
    "FRAUD_SENSITIVE_COLUMNS",
    "FRAUD_EXCLUDED_COLUMNS",
    "FRAUD_SIGNAL_FORBIDDEN_TERMS",
    "FRAUD_MODEL_DIR",
    "FRAUD_MODEL_MAX_BYTES",
]


def test_ac17_config_block_and_threshold_invariants() -> None:
    import vericlaim.config as config

    source = Path(config.__file__).read_text(encoding="utf-8").splitlines()
    marker = next(i for i, line in enumerate(source) if line.startswith("# --- SPEC-07"))
    assert not [line for line in source[marker + 1 :] if line.startswith("# --- SPEC-")], (
        "the SPEC-07 block must be the last block of config.py"
    )
    block = "\n".join(source[marker:])
    for name in SPEC07_NAMES:
        assert re.search(rf"^{name}\b", block, flags=re.MULTILINE), f"{name} not in SPEC-07 block"
        assert hasattr(config, name), name

    weights = config.FRAUD_RULE_WEIGHTS
    every_weight = [*weights.values(), *config.FRAUD_UNSPECIFIED_CONSISTENCY_WEIGHTS.values()]
    assert all(0.0 <= w <= 1.0 for w in every_weight)

    material = ("estimate_before_incident", "amount_mismatch", "declared_before_incident")
    medium, review = config.FRAUD_MEDIUM_THRESHOLD, config.FRAUD_REVIEW_THRESHOLD
    for code in material:
        assert medium <= weights[code] < review, code
    combined = 1 - (1 - weights["estimate_before_incident"]) * (1 - weights["amount_mismatch"])
    assert combined >= review
    for code, weight in weights.items():
        if code not in material:
            assert weight < medium, code
    assert medium > config.FRAUD_PRIOR_CAP
    assert medium > config.FRAUD_NO_EXPOSURE_CAP

    sensitive = {"Sex", "Age", "AgeOfPolicyHolder", "MaritalStatus"}
    assert sensitive <= set(config.FRAUD_SENSITIVE_COLUMNS)
    kaggle_columns = {c for cols in config.FRAUD_FEATURE_SOURCES.values() for c in cols}
    assert not set(config.FRAUD_SENSITIVE_COLUMNS) & kaggle_columns


# --- AC-18, AC-19: artifact ---------------------------------------------------------------

ARTIFACTS = ("fraud_lgbm.txt", "fraud_calibrator.json", "fraud_model_card.json")
TEST_METRICS = (
    "precision",
    "recall",
    "f1",
    "pr_auc",
    "roc_auc",
    "confusion_matrix",
    "brier",
    "ece",
    "fpr_at_review_threshold",
    "fpr_at_medium_threshold",
)
FAIRNESS_GROUP_KEYS = {"n", "negatives", "positives", "fpr", "recall"}


def test_ac18_model_card_documents_split_calibration_metrics(repo_root: Path) -> None:
    directory = repo_root / "training" / "artifacts"
    for name in ARTIFACTS:
        path = directory / name
        assert path.is_file(), f"missing artifact {name}"
        assert path.stat().st_size <= FRAUD_MODEL_MAX_BYTES, name

    card = json.loads((directory / "fraud_model_card.json").read_text(encoding="utf-8"))

    assert card["features"] == list(FEATURES)
    assert set(FRAUD_SENSITIVE_COLUMNS) <= set(card["excluded_columns"])
    assert card["dataset"]["licence"] == "CC0"
    assert card["dataset"]["sha256"]
    overall = card["dataset"]["prevalence"]
    for part in ("train", "val", "test"):
        assert abs(card["split"][part]["prevalence"] - overall) <= 0.005, part
    assert card["threshold_source"] == "val"
    assert card["calibration_method"] in {"isotonic", "platt"}
    assert card["missing_mask_scope"] == "train,val,test"

    test = card["metrics"]["test"]
    for key in TEST_METRICS:
        assert key in test, key
    matrix = test["confusion_matrix"]
    assert len(matrix) == 2 and all(len(row) == 2 for row in matrix)
    assert sum(sum(row) for row in matrix) == card["split"]["test"]["size"]
    assert test["pr_auc"] > card["split"]["test"]["prevalence"]

    fairness = card["fairness"]
    for column in ("Sex", "AgeOfPolicyHolder"):
        assert fairness[column], column
        for group, stats in fairness[column].items():
            assert set(stats) >= FAIRNESS_GROUP_KEYS, (column, group)
        assert f"{column}_fpr_gap" in fairness, column
    assert isinstance(fairness["flagged"], bool)


def test_ac19_real_lightgbm_prior_end_to_end() -> None:
    # Unconditional, as the spec states: it needs the versioned artifact and lightgbm.
    model = load_prior_model()
    evs = kit("CLM-SYN-001")

    prediction = model.predict(extract_features(evs).values)
    assert 0.0 <= prediction.probability <= 1.0
    assert set(prediction.contributions) <= set(FEATURES)

    scorer = ExplainableFraudScorer(prior=model, loader=None)
    first = run(evs, scorer)
    second = run(evs, scorer)
    assert first == second
    assert "prior_probability" in codes(first)
    assert 0.0 <= detail(first, "prior_probability").weight <= 1.0
    assert first.score < FRAUD_MEDIUM_THRESHOLD
