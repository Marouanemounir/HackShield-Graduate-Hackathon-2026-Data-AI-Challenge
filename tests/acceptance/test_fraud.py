"""SPEC-07 AC-1..AC-19: explainable fraud scorer (rule signals + tabular prior + SHAP)."""

from __future__ import annotations

import json
import math
import os
import re
import sys
import unicodedata
from collections.abc import Callable, Iterable, Mapping
from datetime import date, timedelta
from functools import cache
from itertools import pairwise, product
from pathlib import Path
from typing import Any, NamedTuple

import pytest

from tests.fixtures.stores import DATASET, estimate_evidences, expected, kit_store
from vericlaim.config import (
    FRAUD_ARTIFACT_FILES,
    FRAUD_MAX_ECE,
    FRAUD_MEDIUM_THRESHOLD,
    FRAUD_MIN_ROC_AUC,
    FRAUD_MODEL_DIR,
    FRAUD_MODEL_MAX_BYTES,
    FRAUD_PRIOR_FEATURES,
    FRAUD_SENSITIVE_COLUMNS,
    FRAUD_SIGNAL_FORBIDDEN_TERMS,
    FRAUD_SPLIT_FRACTIONS,
    FRAUD_SPLIT_PREVALENCE_TOLERANCE,
    FRAUD_SPLIT_SIZE_TOLERANCE,
    FRAUD_UNKNOWN_MODEL_VERSION,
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


def t_prior_probability(version: str, p_text: str) -> str:
    return f"A priori tabulaire {version} : probabilité calibrée {p_text}."


# --- helpers -----------------------------------------------------------------------------


class FakePrior:
    """Port stand-in: returns a fixed prediction (or raises) and records every call."""

    def __init__(
        self,
        p: float = 0.0,
        contributions: dict[str, float] | None = None,
        *,
        raises: Exception | None = None,
        version: Any = "fake-1",
    ) -> None:
        self.p = p
        self.contributions = contributions or {}
        self.raises = raises
        self.model_version = version
        self.calls: list[dict[str, Any]] = []

    def predict(self, features: Any) -> PriorPrediction:
        self.calls.append(dict(features))
        if self.raises is not None:
            raise self.raises
        # model_construct: lets a test hand back a probability or a version a validator refuses.
        return PriorPrediction.model_construct(
            probability=self.p,
            contributions=dict(self.contributions),
            model_version=self.model_version,
        )


def rules_only() -> ExplainableFraudScorer:
    return ExplainableFraudScorer(prior=None, loader=None)


def with_prior(p: float, contributions: dict[str, float] | None = None) -> ExplainableFraudScorer:
    return ExplainableFraudScorer(prior=FakePrior(p, contributions), loader=None)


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


class Ran(NamedTuple):
    """One real scorer output and the evidences it was computed from (AC-14 corpus unit)."""

    evidences: list[Evidence]
    assessment: FraudAssessment


def go(
    evs: list[Evidence],
    scorer: ExplainableFraudScorer | None = None,
    report: ConsistencyReport | None = None,
) -> Ran:
    scorer = scorer or rules_only()
    assessment = scorer.score(evs, report if report is not None else report_of(evs))
    return Ran(evs, assessment)


def codes(a: FraudAssessment) -> list[str]:
    return [d.code for d in a.details]


def detail(a: FraudAssessment, code: str) -> FraudSignal:
    matches = [d for d in a.details if d.code == code]
    assert len(matches) == 1, (code, codes(a))
    return matches[0]


def fold(text: str) -> str:
    """SPEC-07 §3.7 normalisation: NFKD, strip diacritics, casefold."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).casefold()


def noisy_or(weights: Iterable[float]) -> float:
    rest = 1.0
    for w in weights:
        rest *= 1.0 - w
    return 1.0 - rest


# --- AC-1 .. AC-4: kit cases ------------------------------------------------------------


def ac1_runs() -> dict[str, Ran]:
    evs = kit("CLM-SYN-001")
    return {
        "rules": go(evs),
        "prior": go(evs, with_prior(0.9, {})),
    }


def test_ac1_clean_kit_case_stays_low() -> None:
    runs = ac1_runs()

    a = runs["rules"].assessment
    assert a.score == 0.0
    assert a.signals == []
    assert codes(a) == ["prior_unavailable"]
    unavailable = a.details[0]
    assert unavailable.weight == 0.0
    assert unavailable.description == T_UNAVAILABLE
    assert unavailable.evidence_ids == []

    b = runs["prior"].assessment
    assert b.score == 0.35
    assert b.score < FRAUD_MEDIUM_THRESHOLD
    assert b.signals == []


def ac2_runs() -> dict[str, Ran]:
    return {"003": go(kit("CLM-SYN-003"))}


def test_ac2_two_material_contradictions_reach_fraud_review() -> None:
    a = ac2_runs()["003"].assessment

    assert a.score == 0.725
    first, second = a.details[:2]
    assert (first.code, first.description, first.weight) == ("estimate_before_incident", T_EBI, 0.5)
    assert (second.code, second.description, second.weight) == ("amount_mismatch", T_AM, 0.45)
    assert sorted(first.evidence_ids) == ["ev-form-incident-date", "ev-pdf-estimate-date"]
    assert sorted(second.evidence_ids) == ["ev-form-declared-amount", "ev-pdf-estimate-amount"]
    assert a.signals == [T_EBI, T_AM]


def ac3_runs() -> dict[str, Ran]:
    evs = kit("CLM-SYN-004")
    report = report_of(evs)
    covered = set_attrs(evs, "ev-policy-coverage", incident_type_covered=True)
    outside = set_attrs(covered, "ev-policy-period", incident_within_period=False)
    inside = set_attrs(outside, "ev-policy-period", incident_within_period=True)
    below_cap = set_attrs(kit("CLM-SYN-001"), "ev-policy-coverage", incident_type_covered=False)
    return {
        # Precondition: without the cap the same contradictions score 0.725.
        "uncapped-coverage": go(covered, report=report),
        "coverage-rules": go(evs, rules_only(), report),
        "coverage-prior": go(evs, with_prior(0.3), report),
        # Second cause: coverage holds but the incident is outside the policy period.
        "uncapped-period": go(inside),
        "period-rules": go(outside, rules_only(), report),
        "period-prior": go(outside, with_prior(0.3), report),
        # The cap is a min: a score already below it is left unchanged.
        "below-cap": go(below_cap, with_prior(0.05)),
    }


def test_ac3_no_exposure_caps_score() -> None:
    evs = kit("CLM-SYN-004")
    report = report_of(evs)
    assert {i.split(" ")[0] for i in report.issues} == {
        "amount_mismatch",
        "estimate_before_incident",
    }
    runs = ac3_runs()

    assert runs["uncapped-coverage"].assessment.score == 0.725
    assert runs["uncapped-period"].assessment.score == 0.725

    for prefix, cited in (("coverage", "ev-policy-coverage"), ("period", "ev-policy-period")):
        for mode in ("rules", "prior"):
            a = runs[f"{prefix}-{mode}"].assessment
            assert a.score == 0.2, (prefix, mode)
            last = a.details[-1]
            assert last.code == "no_exposure"
            assert last.weight == 0.0
            assert last.evidence_ids == [cited]
            assert last.description == T_NO_EXPOSURE
            assert T_EBI in a.signals
            assert T_AM in a.signals

    # A score already under the cap stays as it is: 0.05, not 0.2.
    low = runs["below-cap"].assessment
    assert low.score == 0.05
    assert low.signals == []
    no_exposure = detail(low, "no_exposure")
    assert no_exposure.weight == 0.0
    assert no_exposure.evidence_ids == ["ev-policy-coverage"]
    assert no_exposure.description == T_NO_EXPOSURE


def ac4_runs() -> dict[str, Ran]:
    evs = kit("CLM-SYN-002")
    return {"002": go(evs, report=report_of(evs))}


def test_ac4_missing_document_is_not_a_signal() -> None:
    assert report_of(kit("CLM-SYN-002")).status is ConsistencyStatus.CONSISTENT

    a = ac4_runs()["002"].assessment
    assert a.score == 0.0
    assert a.signals == []


# --- AC-5: pipeline ----------------------------------------------------------------------


async def ac5_outcomes() -> list[Any]:
    scorers = (
        ExplainableFraudScorer(prior=None, loader=None),
        ExplainableFraudScorer(
            prior=FakePrior(p=0.3, contributions={"deductible": 0.2}), loader=None
        ),
    )
    outcomes: list[Any] = []
    for scorer in scorers:
        pipeline = Pipeline(contract_index_for(DATASET), fraud_scorer=scorer)
        outcomes.append(await pipeline.process_dataset(DATASET))
    return outcomes


async def test_ac5_pipeline_kit_matches_expected_results() -> None:
    for outcomes in await ac5_outcomes():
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


def ac6_runs() -> dict[str, Ran]:
    base = kit("CLM-SYN-001")
    runs: dict[str, Ran] = {}
    for days in (0, 30, 31, -3):
        runs[f"policy:{days}"] = go(
            set_attrs(base, "ev-policy-period", days_since_policy_start=days)
        )
    for delay in (30, 31, -1):
        runs[f"delay:{delay}"] = go([*base, declared_at(delay)])
    runs["both"] = go(
        [*set_attrs(base, "ev-policy-period", days_since_policy_start=0), declared_at(31)]
    )
    return runs


def test_ac6_policy_age_and_reporting_delay_signals() -> None:
    runs = ac6_runs()

    for days in (0, 30, 31, -3):
        a = runs[f"policy:{days}"].assessment
        if days in (0, 30):
            d = detail(a, "recent_policy")
            assert d.description == t_recent(days)
            assert d.evidence_ids == ["ev-policy-period"]
            assert d.weight == 0.25
        else:
            assert "recent_policy" not in codes(a), days

    for delay in (30, 31, -1):
        a = runs[f"delay:{delay}"].assessment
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

    both = runs["both"].assessment
    assert {"recent_policy", "late_reporting"} <= set(codes(both))
    assert both.score == 0.4


def ac7_variants() -> dict[str, list[Evidence]]:
    base = kit("CLM-SYN-001")
    none_a = image("ev-image-a", "none", 0.7)
    return {
        "a": [*base, none_a],
        "b: a second photo shows damage": [*base, none_a, image("ev-image-b", "moderate", 0.9)],
        "c: only photo below the confidence floor": [*base, image("ev-image-a", "none", 0.5)],
        "d: mechanical failure": [
            *set_attrs(base, "ev-form-incident-type", incident_type="mechanical_failure"),
            none_a,
        ],
        "e: no image evidence": base,
        "f: no estimate amount": [*drop(base, "ev-pdf-estimate-amount"), none_a],
        # SPEC-07 §3.3: the floor is inclusive (confidence >= FRAUD_MIN_IMAGE_CONFIDENCE = 0.6).
        "floor: confidence exactly 0.6": [*base, image("ev-image-a", "none", 0.6)],
    }


def ac7_runs() -> dict[str, Ran]:
    return {label: go(evs) for label, evs in ac7_variants().items()}


def test_ac7_no_visible_damage_signal() -> None:
    runs = ac7_runs()

    d = detail(runs["a"].assessment, "no_visible_damage")
    assert d.weight == 0.3
    assert d.description == T_NVD
    assert sorted(d.evidence_ids) == [
        "ev-form-incident-type",
        "ev-image-a",
        "ev-pdf-estimate-amount",
    ]

    for label, ran in runs.items():
        if label in ("a", "floor: confidence exactly 0.6"):
            assert "no_visible_damage" in codes(ran.assessment), label
        else:
            assert "no_visible_damage" not in codes(ran.assessment), label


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


def active_of(mask: int) -> set[str]:
    return {code for bit, code in enumerate(SIX) if mask >> bit & 1}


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


def ac8_runs() -> dict[str, Ran]:
    mismatch_only = set_attrs(kit("CLM-SYN-001"), "ev-form-declared-amount", amount_eur=9800.0)
    runs = {
        "mismatch+prior": go(mismatch_only, with_prior(0.2)),
        "prior-only": go(kit("CLM-SYN-001"), with_prior(0.9)),
    }
    for mask in range(2**6):
        runs[f"mask:{mask}"] = go(evidences_with(active_of(mask)))
    return runs


def test_ac8_noisy_or_combination_is_bounded_and_monotone() -> None:
    runs = ac8_runs()
    assert runs["mismatch+prior"].assessment.score == 0.56
    assert runs["prior-only"].assessment.score == 0.35

    scores: dict[int, float] = {}
    for mask in range(2**6):
        active = active_of(mask)
        a = runs[f"mask:{mask}"].assessment
        assert set(codes(a)) - {"prior_unavailable"} == active, (mask, codes(a))
        assert 0.0 <= a.score <= 1.0
        assert a.score == round(noisy_or(WEIGHTS[c] for c in active), 4), mask
        scores[mask] = a.score

    for sub, sup in product(range(2**6), repeat=2):
        if sub != sup and sub & sup == sub:
            assert scores[sub] <= scores[sup], (sub, sup)


# --- AC-9, AC-10: prior ------------------------------------------------------------------


def ac9_runs() -> dict[str, Ran]:
    evs = kit("CLM-SYN-001")
    return {
        "factors": go(
            evs,
            with_prior(
                0.1,
                {
                    "days_policy_accident": 0.8,
                    "deductible": 0.3,
                    "base_policy": -0.5,
                    # Absent from the kit (no declared-at evidence): ignored despite its size.
                    "report_delay_weeks": 0.9,
                    "inconnue": 2.0,
                },
            ),
        ),
        # A positive contribution of a present variable under FRAUD_SHAP_MIN_CONTRIBUTION.
        "below-threshold": go(evs, with_prior(0.1, {"deductible": 0.04})),
    }


def test_ac9_shap_contributions_become_fixed_sentences() -> None:
    runs = ac9_runs()
    a = runs["factors"].assessment

    prior_codes = [c for c in codes(a) if c.startswith("prior_") and c != "prior_probability"]
    assert prior_codes == ["prior_days_policy_accident", "prior_deductible"]
    assert "prior_report_delay_weeks" not in codes(a)
    days = detail(a, "prior_days_policy_accident")
    assert days.description == (
        "Facteur de l'a priori : ancienneté de la police au sinistre (plus de 30 jours) "
        "relève le score."
    )
    assert days.evidence_ids == ["ev-policy-period"]
    # The absent variable (0.9) and the unknown one stay out of the denominator: 0.8+0.3+0.5.
    assert days.weight == round(0.8 / 1.6, 4)
    deductible = detail(a, "prior_deductible")
    assert deductible.description == "Facteur de l'a priori : franchise (300 EUR) relève le score."
    assert deductible.evidence_ids == ["ev-policy-deductible"]
    assert deductible.weight == round(0.3 / 1.6, 4)
    assert a.signals == [days.description, deductible.description]

    trace = detail(a, "prior_probability")
    assert trace.weight == 0.1
    assert trace.description == t_prior_probability("fake-1", "0,10")
    assert sorted(trace.evidence_ids) == [
        "ev-policy-coverage",
        "ev-policy-deductible",
        "ev-policy-period",
    ]
    assert codes(a)[0] == "prior_probability"
    assert a.score == 0.1

    small = runs["below-threshold"].assessment
    assert [c for c in codes(small) if c.startswith("prior_") and c != "prior_probability"] == []
    assert small.signals == []
    assert detail(small, "prior_probability").weight == 0.1


def ac10_runs() -> tuple[dict[str, Ran], FakePrior]:
    base = kit("CLM-SYN-001")
    prior = FakePrior(p=0.1)
    return {"base": go(base, ExplainableFraudScorer(prior=prior, loader=None))}, prior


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

    _, prior = ac10_runs()
    assert prior.calls == [dict(extract_features(base).values)]
    assert tuple(prior.calls[0]) == FEATURES


# --- AC-11, AC-12, AC-13: failures and calibration ---------------------------------------


def ac11_runs(tmp_path: Path) -> tuple[dict[str, Ran], list[int]]:
    evs = kit("CLM-SYN-003")
    report = report_of(evs)
    runs: dict[str, Ran] = {}
    failing = {
        "runtime-error": FakePrior(raises=RuntimeError("boom")),
        "unavailable-error": FakePrior(raises=ModelUnavailableError("gone")),
        "nan-probability": FakePrior(p=float("nan")),
        "probability-above-one": FakePrior(p=1.5),
    }
    for label, prior in failing.items():
        runs[label] = go(evs, ExplainableFraudScorer(prior=prior, loader=None), report)

    calls: list[int] = []

    def broken_loader() -> Any:
        calls.append(1)
        raise ModelUnavailableError("no artifact")

    scorer = ExplainableFraudScorer(prior=None, loader=broken_loader)
    assert calls == []  # the constructor never loads
    for n in range(3):
        runs[f"broken-loader:{n}"] = go(evs, scorer, report)

    empty_dir = tmp_path / "empty-model-dir"
    empty_dir.mkdir()
    runs["empty-artifact-dir"] = go(
        evs, ExplainableFraudScorer(loader=lambda: load_prior_model(empty_dir)), report
    )
    return runs, calls


def test_ac11_prior_failures_fall_back_to_rules(tmp_path: Path) -> None:
    runs, calls = ac11_runs(tmp_path)

    assert len(runs) == 8
    for label, ran in runs.items():
        a = ran.assessment
        assert a.score == 0.725, label
        assert "prior_unavailable" in codes(a), label
        assert "prior_probability" not in codes(a), label
    assert len(calls) == 1


# --- AC-12: loader refuses unusable artifacts ---------------------------------------------

CALIBRATOR = {"method": "isotonic", "x": [0.1, 0.5], "y": [0.02, 0.3]}
SCALAR_METRICS = (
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
ROWS = 15420
SIZES = {"train": 9252, "val": 3084, "test": 3084}
PREVALENCE = 0.0599


def conformant_card(calibration_method: str = "isotonic") -> dict[str, Any]:
    """A model card that satisfies every SPEC-07 §7 minimum (synthetic numbers)."""
    return {
        "model_version": "test-1",
        "features": list(FEATURES),
        "excluded_columns": [*FRAUD_SENSITIVE_COLUMNS, "PolicyNumber", "RepNumber", "Year"],
        "dataset": {
            "name": "synthetic-fixture",
            "licence": "CC0",
            "sha256": "0" * 64,
            "rows": ROWS,
            "prevalence": PREVALENCE,
        },
        "split": {
            "train": {"size": SIZES["train"], "fraction": 0.6, "prevalence": 0.0599},
            "val": {"size": SIZES["val"], "fraction": 0.2, "prevalence": 0.0600},
            "test": {"size": SIZES["test"], "fraction": 0.2, "prevalence": 0.0598},
            "seed": 7,
            "group_key": "PolicyNumber",
            "policy_number_unique": True,
        },
        "hyperparameters": {"num_leaves": 4},
        "calibration_method": calibration_method,
        "threshold": 0.12,
        "threshold_source": "val",
        "missing_mask_scope": "train,val,test",
        "metrics": {
            "test": {
                "precision": 0.12,
                "recall": 0.3,
                "f1": 0.17,
                "pr_auc": 0.12,
                "roc_auc": 0.62,
                "brier": 0.056,
                "ece": 0.01,
                "confusion_matrix": [[2850, 49], [130, 55]],
                "fpr_at_review_threshold": 0.0,
                "fpr_at_medium_threshold": 0.0,
            },
            "reference_test": {"pr_auc": 0.2, "roc_auc": 0.7},
        },
        "fairness": {"flagged": False},
    }


def _is_number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)


def _is_count(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def minima_violations(card: Mapping[str, Any]) -> list[str]:
    """Independent re-computation of the SPEC-07 §7 minima of a deliverable artifact."""
    bad: list[str] = []
    try:
        test = card["metrics"]["test"]
        split = card["split"]
        dataset = card["dataset"]
        for key in SCALAR_METRICS:
            value = test[key]
            if not _is_number(value) or not 0.0 <= value <= 1.0:
                bad.append(f"{key} is not a finite number in [0, 1]")

        matrix = test["confusion_matrix"]
        shaped = (
            isinstance(matrix, list)
            and len(matrix) == 2
            and all(isinstance(row, list) and len(row) == 2 for row in matrix)
        )
        if not shaped or not all(_is_count(v) for row in matrix for v in row):
            bad.append("confusion_matrix is not a 2x2 matrix of integers >= 0")
        elif sum(sum(row) for row in matrix) != split["test"]["size"]:
            bad.append("confusion_matrix does not sum to split.test.size")

        def num(key: str) -> float:
            value = test[key]
            return float(value) if _is_number(value) else math.nan

        if not num("pr_auc") > split["test"]["prevalence"]:
            bad.append("pr_auc is not above the test prevalence")
        if not num("roc_auc") >= FRAUD_MIN_ROC_AUC:
            bad.append("roc_auc below FRAUD_MIN_ROC_AUC")
        if not num("ece") <= FRAUD_MAX_ECE:
            bad.append("ece above FRAUD_MAX_ECE")
        if num("fpr_at_medium_threshold") != 0:
            bad.append("fpr_at_medium_threshold is not 0")
        if num("fpr_at_review_threshold") != 0:
            bad.append("fpr_at_review_threshold is not 0")

        total = 0
        for part, fraction in zip(("train", "val", "test"), FRAUD_SPLIT_FRACTIONS, strict=True):
            size = split[part]["size"]
            total += size
            if abs(size - round(dataset["rows"] * fraction)) > FRAUD_SPLIT_SIZE_TOLERANCE:
                bad.append(f"split.{part}.size is off round(rows x fraction)")
            gap = abs(split[part]["prevalence"] - dataset["prevalence"])
            if gap > FRAUD_SPLIT_PREVALENCE_TOLERANCE:
                bad.append(f"split.{part}.prevalence is off dataset.prevalence")
        if total != dataset["rows"]:
            bad.append("split sizes do not sum to dataset.rows")
    except (KeyError, TypeError) as exc:
        bad.append(f"malformed card: {type(exc).__name__} {exc}")
    return bad


def _set(*path: str | int, value: Any) -> Callable[[dict[str, Any]], None]:
    def apply(card: dict[str, Any]) -> None:
        node: Any = card
        for key in path[:-1]:
            node = node[key]
        node[path[-1]] = value

    return apply


def _one_to_one_to_one(card: dict[str, Any]) -> None:
    for part in ("train", "val", "test"):
        card["split"][part]["size"] = ROWS // 3
    card["metrics"]["test"]["confusion_matrix"] = [[4750, 82], [216, 92]]  # sums to 5140


def _train_two_rows_off(card: dict[str, Any]) -> None:
    card["split"]["train"]["size"] -= 2  # beyond FRAUD_SPLIT_SIZE_TOLERANCE
    card["split"]["val"]["size"] += 2


MINIMUM_VIOLATIONS: dict[str, Callable[[dict[str, Any]], None]] = {
    "i1 roc_auc 0.50": _set("metrics", "test", "roc_auc", value=0.50),
    "i2 ece 0.20": _set("metrics", "test", "ece", value=0.20),
    "i3 pr_auc == test prevalence": _set("metrics", "test", "pr_auc", value=0.0598),
    "i4 fpr_at_review 0.99": _set("metrics", "test", "fpr_at_review_threshold", value=0.99),
    "i5 fpr_at_medium 0.01": _set("metrics", "test", "fpr_at_medium_threshold", value=0.01),
    "i6 NaN metric": _set("metrics", "test", "brier", value=float("nan")),
    "i7 recall 1.5": _set("metrics", "test", "recall", value=1.5),
    "i8 split 1:1:1": _one_to_one_to_one,
    "i9 sizes sum != rows": _set("dataset", "rows", value=ROWS + 1),
    "i10 boolean metric": _set("metrics", "test", "f1", value=True),
    "i11 negative matrix count": _set(
        "metrics", "test", "confusion_matrix", value=[[2900, -1], [130, 55]]
    ),
    "i12 matrix sum != test size": _set(
        "metrics", "test", "confusion_matrix", value=[[2850, 49], [130, 56]]
    ),
    "i13 val prevalence off": _set("split", "val", "prevalence", value=0.07),
    "i14 size beyond tolerance": _train_two_rows_off,
}


@cache
def synthetic_model(names: tuple[str, ...]) -> bytes:
    """A real, tiny LightGBM text model (fixed seed) whose columns are named ``names``."""
    import lightgbm as lgb
    import numpy as np

    rng = np.random.default_rng(7)
    x = rng.integers(0, 5, size=(300, len(names))).astype(float)
    y = (x[:, 0] + rng.normal(size=300) > 3.0).astype(int)
    data = lgb.Dataset(x, label=y, feature_name=list(names), free_raw_data=False)
    params = {
        "objective": "binary",
        "num_leaves": 4,
        "min_data_in_leaf": 5,
        "verbose": -1,
        "seed": 7,
        "deterministic": True,
        "num_threads": 1,
    }
    booster = lgb.train(params, data, num_boost_round=5)
    return booster.model_to_string().encode("utf-8")


def write_artifact(
    directory: Path,
    *,
    card: dict[str, Any] | None = None,
    calibrator: dict[str, Any] | None = None,
    model_bytes: bytes | None = None,
) -> Path:
    """The three FRAUD_ARTIFACT_FILES; conformant and loadable unless a defect is injected."""
    directory.mkdir(parents=True, exist_ok=True)
    calibrator = calibrator or CALIBRATOR
    card = card if card is not None else conformant_card(calibrator["method"])
    model_name, calibrator_name, card_name = FRAUD_ARTIFACT_FILES
    (directory / model_name).write_bytes(
        model_bytes if model_bytes is not None else synthetic_model(FEATURES)
    )
    (directory / calibrator_name).write_text(json.dumps(calibrator), encoding="utf-8")
    (directory / card_name).write_text(json.dumps(card), encoding="utf-8")
    return directory


def test_ac12_loader_refuses_invalid_artifacts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The conformant card satisfies every minimum; each (i) case breaks at least one of them
    # (independent recomputation), so a refusal below can only come from the injected defect.
    assert minima_violations(conformant_card()) == []
    for label, mutate in MINIMUM_VIOLATIONS.items():
        broken = conformant_card()
        mutate(broken)
        assert minima_violations(broken), label

    empty = tmp_path / "a-empty"
    empty.mkdir()
    sensitive_card = conformant_card()
    sensitive_card["features"] = [*FEATURES[:4], "Sex"]
    sensitive = write_artifact(tmp_path / "b-sensitive", card=sensitive_card)
    four_card = conformant_card()
    four_card["features"] = list(FEATURES[:4])
    four = write_artifact(tmp_path / "c-four", card=four_card)
    oversized = write_artifact(
        tmp_path / "d-oversized", model_bytes=b"x" * (FRAUD_MODEL_MAX_BYTES + 1)
    )
    spline = write_artifact(tmp_path / "e-spline", calibrator={"method": "spline"})
    # Extra cases drawn from the §3.4 list: absent file, unreadable card, absent directory.
    no_model = write_artifact(tmp_path / "j-no-model")
    (no_model / FRAUD_ARTIFACT_FILES[0]).unlink()
    bad_card = write_artifact(tmp_path / "k-bad-card")
    (bad_card / FRAUD_ARTIFACT_FILES[2]).write_text("{not json", encoding="utf-8")
    missing_dir = tmp_path / "l-missing"

    for directory in (empty, sensitive, four, oversized, spline, no_model, bad_card, missing_dir):
        with pytest.raises(ModelUnavailableError):
            load_prior_model(directory)

    # (g) a real model whose second-to-last column is Age (in place of deductible), card and
    # calibrator conformant: the card alone cannot expose it, booster.feature_name() does.
    age_names = (*FEATURES[:3], "Age", FEATURES[4])
    age_model = write_artifact(tmp_path / "g-age", model_bytes=synthetic_model(age_names))
    with pytest.raises(ModelUnavailableError):
        load_prior_model(age_model)

    # (h) the five names of FRAUD_PRIOR_FEATURES in another order (positional inference).
    permutations = {
        "reversed": tuple(reversed(FEATURES)),
        "swap-two": (FEATURES[0], FEATURES[1], FEATURES[2], FEATURES[4], FEATURES[3]),
    }
    for label, names in permutations.items():
        assert sorted(names) == sorted(FRAUD_PRIOR_FEATURES) and names != FRAUD_PRIOR_FEATURES
        permuted = write_artifact(tmp_path / f"h-{label}", model_bytes=synthetic_model(names))
        with pytest.raises(ModelUnavailableError):
            load_prior_model(permuted)

    # (i) card otherwise conformant that breaks one minimum of §7, with a valid model.
    for label, mutate in MINIMUM_VIOLATIONS.items():
        card = conformant_card()
        mutate(card)
        slug = label.split(" ")[0]
        directory = write_artifact(tmp_path / f"i-{slug}", card=card)
        with pytest.raises(ModelUnavailableError):
            load_prior_model(directory)

    # (f) consistent artifact but lightgbm cannot be imported.
    consistent = write_artifact(tmp_path / "f-no-lightgbm")
    monkeypatch.setitem(sys.modules, "lightgbm", None)
    with pytest.raises(ModelUnavailableError):
        load_prior_model(consistent)


def test_ac12_control_conformant_synthetic_artifact_loads(tmp_path: Path) -> None:
    """The fixtures of AC-12 are loadable as built: only the injected defect makes them fail."""
    model = load_prior_model(write_artifact(tmp_path / "ok"))
    prediction = model.predict(
        {
            "days_policy_accident": 4.0,
            "days_policy_claim": None,
            "report_delay_weeks": None,
            "deductible": 300.0,
            "base_policy": 2.0,
        }
    )
    assert 0.0 <= prediction.probability <= 1.0
    assert list(prediction.contributions) == list(FRAUD_PRIOR_FEATURES)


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
UNKNOWN = FRAUD_UNKNOWN_MODEL_VERSION
VERSIONS: list[tuple[Any, str]] = [
    ("preuve", UNKNOWN),
    ("Preuve-1", UNKNOWN),
    ("fraud-v2", UNKNOWN),
    ("v 1", UNKNOWN),
    ("", UNKNOWN),
    (12, UNKNOWN),
    ("Fake-1", "fake-1"),
    ("lgbm5-20261210-0a1b2c3d", "lgbm5-20261210-0a1b2c3d"),
]


def ac14_injection_runs() -> dict[str, Ran]:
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
    usable = ConsistencyReport(
        status=ConsistencyStatus.INCONSISTENT,
        issues=[f"amount_mismatch [ev-form-declared-amount, ev-pdf-estimate-amount] {INJECTION}"],
    )
    return {"ghost": go(evs, report=ghost), "usable": go(evs, report=usable)}


def ac14_version_runs() -> dict[str, Ran]:
    evs = kit("CLM-SYN-001")
    return {
        f"version:{version!r}": go(
            evs,
            ExplainableFraudScorer(prior=FakePrior(p=0.1, version=version), loader=None),
        )
        for version, _ in VERSIONS
    }


async def all_scenario_runs(tmp_path: Path) -> list[tuple[str, Ran]]:
    """Every real output of the AC-1..AC-11 scenarios (fallbacks included), plus AC-16, AC-14."""
    out: list[tuple[str, Ran]] = []

    def add(prefix: str, runs: Mapping[str, Ran]) -> None:
        out.extend((f"{prefix}:{label}", ran) for label, ran in runs.items())

    add("ac1", ac1_runs())
    add("ac2", ac2_runs())
    add("ac3", ac3_runs())
    add("ac4", ac4_runs())
    for n, outcomes in enumerate(await ac5_outcomes()):
        for outcome in outcomes:
            assert outcome.store is not None
            out.append(
                (
                    f"ac5:{n}:{outcome.claim_id}",
                    Ran(list(outcome.store.evidences), outcome.store.fraud),
                )
            )
    add("ac6", ac6_runs())
    add("ac7", ac7_runs())
    add("ac8", ac8_runs())
    add("ac9", ac9_runs())
    add("ac10", ac10_runs()[0])
    add("ac11", ac11_runs(tmp_path)[0])
    add("ac16", ac16_runs()[0])
    add("ac14-injection", ac14_injection_runs())
    add("ac14-version", ac14_version_runs())
    return out


async def test_ac14_neutral_language_and_cited_ids_only(tmp_path: Path) -> None:
    injection = ac14_injection_runs()
    a = injection["ghost"].assessment
    unspecified = detail(a, "consistency_unspecified")
    assert unspecified.weight == 0.45
    assert unspecified.evidence_ids == []
    assert unspecified.description == T_UNSPEC_INCONSISTENT
    assert "amount_mismatch" not in codes(a)
    assert a.score == 0.45

    for label, ran in ac14_version_runs().items():
        published = next(v for raw, v in VERSIONS if f"version:{raw!r}" == label)
        trace = detail(ran.assessment, "prior_probability")
        assert trace.description == t_prior_probability(published, "0,10"), label

    corpus = await all_scenario_runs(tmp_path)
    assert len(corpus) > 100  # kit cases, thresholds, 64 subsets, fallbacks, versions...
    assert any(label.startswith("ac11:broken-loader") for label, _ in corpus)
    assert any(label.startswith("ac11:empty-artifact-dir") for label, _ in corpus)

    forbidden = {fold(t) for t in FRAUD_SIGNAL_FORBIDDEN_TERMS}
    assert {"preuve", "fraudeur", "menteur", "avere"} <= forbidden
    for label, (evidences, assessment) in corpus:
        dumped = assessment.model_dump_json().lower()
        assert SENTINEL.lower() not in dumped, label
        assert "ignore" not in dumped, label
        assert "ev-ghost" not in dumped, label
        texts = [d.description for d in assessment.details] + assessment.signals
        for text in texts:
            assert not any(term in fold(text) for term in forbidden), (label, text)
        known = {e.evidence_id for e in evidences}
        cited = {i for d in assessment.details for i in d.evidence_ids}
        assert cited <= known, (label, cited - known)


# --- AC-15, AC-16: determinism, I/O, degenerate inputs -------------------------------------

_HOOK: dict[str, Any] = {"installed": False, "mode": None, "forbidden": []}
_CODE_SUFFIXES = (".py", ".pyc", ".pyd", ".so", ".dll")
_DATA_ROOT = os.path.normcase(str((Path(__file__).resolve().parents[2] / "data").resolve()))
_MODEL_ROOT = os.path.normcase(str(FRAUD_MODEL_DIR.resolve()))
_MODEL_FILES = {
    os.path.normcase(str((FRAUD_MODEL_DIR / name).resolve())) for name in FRAUD_ARTIFACT_FILES
}


def _under(path: str, root: str) -> bool:
    return path == root or path.startswith(root + os.sep)


def _audit_hook(event: str, args: tuple[Any, ...]) -> None:
    mode = _HOOK["mode"]
    if event != "open" or mode is None:
        return
    target = args[0]
    if not isinstance(target, str | bytes | os.PathLike):  # file descriptor: not a path
        return
    path = os.fsdecode(target)
    if mode == "deny-all":
        if not path.endswith(_CODE_SUFFIXES):  # importing code is not reading a claim file
            _HOOK["forbidden"].append(path)
            raise OSError(f"open forbidden by the test: {path}")
        return
    # mode == "model-only": the artifact files and library files outside data/ may be opened.
    try:
        resolved = os.path.normcase(str(Path(path).resolve()))
    except (OSError, ValueError):
        return
    if resolved in _MODEL_FILES:
        return
    if _under(resolved, _DATA_ROOT) or _under(resolved, _MODEL_ROOT):
        _HOOK["forbidden"].append(path)
        raise OSError(f"open forbidden by the test: {path}")


def _install_hook() -> None:
    if not _HOOK["installed"]:
        sys.addaudithook(_audit_hook)  # audit hooks cannot be removed: the flag disables it
        _HOOK["installed"] = True


def test_ac15_deterministic_and_opens_no_claim_file() -> None:
    evs = kit("CLM-SYN-003")
    report = report_of(evs)
    scorers = [
        ExplainableFraudScorer(prior=FakePrior(p=0.2), loader=None),
        ExplainableFraudScorer(prior=None, loader=None),
    ]
    had_lightgbm = "lightgbm" in sys.modules
    _install_hook()

    _HOOK["forbidden"] = []
    _HOOK["mode"] = "deny-all"
    try:
        results = [(s.score(evs, report), s.score(evs, report)) for s in scorers]
        ExplainableFraudScorer()  # default construction: no file, no lightgbm
    finally:
        _HOOK["mode"] = None

    assert _HOOK["forbidden"] == []
    for first, second in results:
        assert first == second
    if not had_lightgbm:
        assert "lightgbm" not in sys.modules


def test_ac15_default_loader_first_inference_opens_only_model_files() -> None:
    evs = kit("CLM-SYN-003")
    report = report_of(evs)
    _install_hook()

    _HOOK["forbidden"] = []
    _HOOK["mode"] = "model-only"
    try:
        scorer = ExplainableFraudScorer()  # default loader: load_prior_model, lazily
        first = scorer.score(evs, report)  # first inference triggers the load
        second = scorer.score(evs, report)
    finally:
        _HOOK["mode"] = None

    # Any attempt under data/ or on another file of the model folder is recorded, even when the
    # scorer swallowed the resulting exception.
    assert _HOOK["forbidden"] == []
    assert first == second


def ac16_runs() -> tuple[dict[str, Ran], FakePrior]:
    consistent = ConsistencyReport(status=ConsistencyStatus.CONSISTENT)
    prior = FakePrior(p=0.9)
    free_text = ConsistencyReport(status=ConsistencyStatus.CONSISTENT, issues=["texte libre"])
    no_policy = drop(
        kit("CLM-SYN-003"), "ev-policy-period", "ev-policy-coverage", "ev-policy-deductible"
    )
    runs = {
        "empty": go([], rules_only(), consistent),
        "empty-with-prior": go([], ExplainableFraudScorer(prior=prior, loader=None), consistent),
        "free-text-issue": go(kit("CLM-SYN-001"), rules_only(), free_text),
        "no-policy-evidence": go(no_policy),
    }
    return runs, prior


def test_ac16_degenerate_inputs_never_raise() -> None:
    runs, prior = ac16_runs()

    assert runs["empty"].assessment.score == 0.0

    assert prior.calls == []
    b = runs["empty-with-prior"].assessment
    assert b.score == 0.0
    assert detail(b, "prior_unavailable").description == T_NO_FEATURES

    c = runs["free-text-issue"].assessment
    assert c.signals == []
    assert c.score == 0.0

    d = runs["no-policy-evidence"].assessment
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
    "FRAUD_ARTIFACT_FILES",
    "FRAUD_MODEL_VERSION_PATTERN",
    "FRAUD_UNKNOWN_MODEL_VERSION",
    "FRAUD_SPLIT_FRACTIONS",
    "FRAUD_SPLIT_SIZE_TOLERANCE",
    "FRAUD_SPLIT_PREVALENCE_TOLERANCE",
    "FRAUD_MIN_ROC_AUC",
    "FRAUD_MAX_ECE",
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

TEST_METRICS = (*SCALAR_METRICS, "confusion_matrix")
FAIRNESS_GROUP_KEYS = {"n", "negatives", "positives", "fpr", "recall"}


def test_ac18_model_card_documents_split_calibration_metrics(repo_root: Path) -> None:
    directory = repo_root / "training" / "artifacts"
    assert directory.resolve() == FRAUD_MODEL_DIR.resolve()
    for name in FRAUD_ARTIFACT_FILES:
        path = directory / name
        assert path.is_file(), f"missing artifact {name}"
        assert path.stat().st_size <= FRAUD_MODEL_MAX_BYTES, name
    present = sorted(p.name for p in directory.iterdir())
    assert present == sorted(FRAUD_ARTIFACT_FILES), "the folder holds exactly the artifact files"

    card = json.loads((directory / FRAUD_ARTIFACT_FILES[2]).read_text(encoding="utf-8"))

    assert card["features"] == list(FRAUD_PRIOR_FEATURES)
    assert set(FRAUD_SENSITIVE_COLUMNS) <= set(card["excluded_columns"])
    assert card["dataset"]["licence"] == "CC0"
    assert card["dataset"]["sha256"]
    assert card["threshold_source"] == "val"
    assert card["calibration_method"] in {"isotonic", "platt"}
    assert card["missing_mask_scope"] == "train,val,test"

    test = card["metrics"]["test"]
    for key in TEST_METRICS:
        assert key in test, key

    # Every minimum of a deliverable artifact (SPEC-07 §7): finiteness and bounds, confusion
    # matrix, PR-AUC > prevalence, ROC-AUC, ECE, capped FPR == 0 at both thresholds, split sizes
    # and prevalence.
    assert minima_violations(card) == []
    assert test["fpr_at_review_threshold"] == 0
    assert test["fpr_at_medium_threshold"] == 0
    assert (
        sum(card["split"][part]["size"] for part in ("train", "val", "test"))
        == card["dataset"]["rows"]
    )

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
    # One contribution per variable, even a null one: exactly the five features, in order.
    assert list(prediction.contributions) == list(FRAUD_PRIOR_FEATURES)
    assert all(math.isfinite(v) for v in prediction.contributions.values())

    scorer = ExplainableFraudScorer(prior=model, loader=None)
    first = go(evs, scorer).assessment
    second = go(evs, scorer).assessment
    assert first == second
    assert "prior_probability" in codes(first)
    assert 0.0 <= detail(first, "prior_probability").weight <= 1.0
    assert first.score < FRAUD_MEDIUM_THRESHOLD
