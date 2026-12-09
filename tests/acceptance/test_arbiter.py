"""Acceptance tests for SPEC-08: blind arbiter, citation validator, letter."""

from __future__ import annotations

import os
import sys
from typing import Any

import pytest

from tests.fixtures.stores import (
    DATASET,
    estimate_evidences,
    expected,
    kit_store,
    with_consistency,
    with_fraud,
    without,
)
from vericlaim.arbiter import ArbiterResult, decide
from vericlaim.arbiter.citations import validate_citations
from vericlaim.contracts import (
    ConsistencyReport,
    ConsistencyStatus,
    CoverageDecision,
    Decision,
    ErrorState,
    EvidenceStore,
    Route,
)
from vericlaim.letter import render_letter

KIT = ["CLM-SYN-001", "CLM-SYN-002", "CLM-SYN-003", "CLM-SYN-004"]
POLICY_IDS = ("ev-policy-period", "ev-policy-coverage", "ev-policy-deductible")
QUOTE_AMOUNT = "ev-pdf-estimate-amount"
R4_TAIL = (
    "Ce signal justifie une revue approfondie ; il n'est pas, à lui seul, une preuve "
    "et aucune conclusion n'est tirée avant cette revue."
)
R4_KIT_003 = (
    "Les pièces présentent des contradictions (amount_mismatch, estimate_before_incident). "
    + R4_TAIL
)
R4_NO_FINDING = "Le contrôle de cohérence ou le score de risque a levé un signal. " + R4_TAIL
LETTER_FORBIDDEN = ("fraude", "preuve", "suspect", "tromperie")


def assert_citations_resolve(result: ArbiterResult, store: EvidenceStore) -> None:
    """REQ-3: every published citation exists in the store (levels 1-3)."""
    assert validate_citations(result.decision.citations, store) == []


def ac1_store() -> EvidenceStore:
    return kit_store("CLM-SYN-001")


# ---------------------------------------------------------------- AC-1 .. AC-4


def test_ac1_covered_case_applies_r6() -> None:
    res = decide(ac1_store())
    d = res.decision
    assert res.rule == "R6"
    assert d.decision is CoverageDecision.COVERED
    assert d.route is Route.AUTOMATIC
    assert d.eligible_amount_eur == 1550
    assert {
        "ev-form-incident-date",
        "ev-policy-deductible",
        QUOTE_AMOUNT,
        "C-01",
        "C-05",
    } <= set(d.citations)
    assert res.fraud_risk == "low"
    for text in ("1850 EUR", "300 EUR", "1550 EUR"):
        assert text in d.explanation


def test_ac2_missing_quote_applies_r3() -> None:
    res = decide(kit_store("CLM-SYN-002"))
    assert res.rule == "R3"
    assert res.decision.decision is CoverageDecision.UNDETERMINED
    assert res.decision.route is Route.HUMAN_REVIEW
    assert {"ev-form-attachments", "C-03"} <= set(res.decision.citations)
    assert res.fraud_risk == "unknown"


class Accusing:
    """Valid citations, accusatory text: must never be published on fraud_review."""

    def __init__(self, citations: list[str]) -> None:
        self.citations = citations
        self.calls = 0

    def explain(self, draft: Decision, store: EvidenceStore) -> tuple[str, list[str]]:
        self.calls += 1
        return "Le signal est une preuve de tromperie.", list(self.citations)


def test_ac3_inconsistent_case_applies_r4_with_neutral_language() -> None:
    store = kit_store("CLM-SYN-003")
    res = decide(store)
    d = res.decision
    assert res.rule == "R4"
    assert d.decision is CoverageDecision.UNDETERMINED
    assert d.route is Route.FRAUD_REVIEW
    assert {
        "C-01",
        "C-04",
        "ev-form-declared-amount",
        "ev-pdf-estimate-amount",
        "ev-form-incident-date",
        "ev-pdf-estimate-date",
    } <= set(d.citations)
    assert res.fraud_risk == "high"
    assert d.explanation == R4_KIT_003
    assert_citations_resolve(res, store)

    accusing = Accusing(list(d.citations))
    with_explainer = decide(store, explainer=accusing)
    assert accusing.calls == 0
    assert with_explainer.explainer_attempts == 0
    assert with_explainer.decision.explanation == R4_KIT_003
    assert with_explainer.decision == d


def test_ac4_uncovered_incident_applies_r2() -> None:
    res = decide(kit_store("CLM-SYN-004"))
    assert res.rule == "R2"
    assert res.decision.decision is CoverageDecision.NOT_COVERED
    assert res.decision.route is Route.AUTOMATIC
    assert {"ev-policy-coverage", "C-02"} <= set(res.decision.citations)
    assert res.fraud_risk == "low"


# ---------------------------------------------------------------- AC-5 .. AC-8


def test_ac5_missing_policy_evidence_applies_r1() -> None:
    res = decide(without(ac1_store(), *POLICY_IDS))
    assert res.rule == "R1"
    assert res.decision.decision is CoverageDecision.UNDETERMINED
    assert res.decision.route is Route.HUMAN_REVIEW
    assert res.fraud_risk == "unknown"


def test_ac6_upstream_error_then_ambiguity() -> None:
    a = decide(ac1_store(), upstream_errors=[ErrorState.EXTRACTION_FAILED])
    assert a.rule == "R3"
    assert a.decision.route is Route.HUMAN_REVIEW
    assert a.decision.error_states == [ErrorState.EXTRACTION_FAILED]

    report = ConsistencyReport(
        status=ConsistencyStatus.AMBIGUOUS,
        issues=["amount_gap [ev-form-declared-amount, ev-pdf-estimate-amount] Écart de 8 %."],
    )
    b = decide(with_consistency(ac1_store(), report))
    assert b.rule == "R5"
    assert b.decision.route is Route.HUMAN_REVIEW


def test_ac7_fraud_score_thresholds() -> None:
    high = decide(with_fraud(ac1_store(), 0.75))
    assert high.rule == "R4"
    assert high.decision.route is Route.FRAUD_REVIEW
    assert high.fraud_risk == "high"
    assert high.decision.explanation == R4_NO_FINDING

    medium = decide(with_fraud(ac1_store(), 0.5))
    assert medium.rule == "R6"
    assert medium.decision.decision is CoverageDecision.COVERED
    assert medium.fraud_risk == "medium"


def test_ac8_missing_required_clauses_degrade_to_human_review() -> None:
    store = without(ac1_store(), "ev-contract-c-05", "ev-contract-c-01")
    res = decide(store)
    assert res.decision.route is Route.HUMAN_REVIEW
    assert ErrorState.CITATION_INVALID in res.decision.error_states
    assert "C-01" not in res.decision.citations
    assert "C-05" not in res.decision.citations


# ---------------------------------------------------------------- AC-9


def test_ac9_validate_citations_levels() -> None:
    cits = ["ev-form-incident-date", "ev-nope", "C-05", "C-09", "bad id"]
    issues = validate_citations(cits, ac1_store())
    assert {(i.citation, i.level) for i in issues} == {
        ("ev-nope", 2),
        ("C-09", 3),
        ("bad id", 1),
    }
    assert len(issues) == 3


# ---------------------------------------------------------------- AC-10


class GhostThenValid:
    def __init__(self, valid: list[str]) -> None:
        self.valid = valid
        self.calls = 0

    def explain(self, draft: Decision, store: EvidenceStore) -> tuple[str, list[str]]:
        self.calls += 1
        if self.calls <= 2:
            return f"Tentative {self.calls}", [*self.valid, "ev-ghost"]
        return "Explication fournie par le tiers explicateur.", list(self.valid)


class AlwaysUnknownClause:
    def __init__(self, valid: list[str]) -> None:
        self.valid = valid
        self.calls = 0

    def explain(self, draft: Decision, store: EvidenceStore) -> tuple[str, list[str]]:
        self.calls += 1
        return "Proposition invalide.", [*self.valid, "C-09"]


class Raising:
    def explain(self, draft: Decision, store: EvidenceStore) -> tuple[str, list[str]]:
        raise RuntimeError("explainer down")


def _same_core(a: ArbiterResult, ref: ArbiterResult) -> None:
    assert a.decision.decision == ref.decision.decision
    assert a.decision.route == ref.decision.route
    assert a.decision.eligible_amount_eur == ref.decision.eligible_amount_eur


def test_ac10_explainer_validation_and_fallback() -> None:
    store = ac1_store()
    ref = decide(store)
    assert ref.explainer_attempts == 0
    rule_citations = list(ref.decision.citations)

    a = decide(store, explainer=GhostThenValid(rule_citations))
    assert_citations_resolve(a, store)
    assert set(rule_citations) <= set(a.decision.citations)
    assert a.explainer_attempts == 3
    assert len(a.rejected_citations) == 2
    assert a.decision.explanation == "Explication fournie par le tiers explicateur."
    _same_core(a, ref)

    unknown = AlwaysUnknownClause(rule_citations)
    b = decide(store, explainer=unknown)
    assert_citations_resolve(b, store)
    assert b.explainer_attempts == 3
    assert unknown.calls == 3
    assert b.decision.explanation == ref.decision.explanation
    assert set(b.decision.citations) == set(rule_citations)
    assert ErrorState.CITATION_INVALID in b.decision.error_states
    _same_core(b, ref)

    c = decide(store, explainer=Raising())
    assert_citations_resolve(c, store)
    assert set(c.decision.citations) == set(rule_citations)
    assert c.decision.explanation == ref.decision.explanation
    assert ErrorState.CITATION_INVALID not in c.decision.error_states
    _same_core(c, ref)


# ---------------------------------------------------------------- AC-11

_AUDIT: dict[str, Any] = {"armed": False, "installed": False, "sink": []}


def _audit(event: str, args: tuple[Any, ...]) -> None:
    if _AUDIT["armed"] and event == "open":
        _AUDIT["sink"].append(str(args[0]))


def _install_audit_hook() -> None:
    if not _AUDIT["installed"]:
        sys.addaudithook(_audit)
        _AUDIT["installed"] = True


def test_ac11_blind_to_files_and_deterministic() -> None:
    # Everything that may legitimately read files happens before the hook is armed.
    originals = {cid: kit_store(cid) for cid in KIT}
    dumps = {cid: s.model_dump_json() for cid, s in originals.items()}

    sample = DATASET.parent / "sample-claim"
    hidden = sample.with_name("sample-claim.t08-hidden")
    assert not hidden.exists()
    opened: list[str] = []
    _AUDIT["sink"] = opened
    _install_audit_hook()
    reference: dict[str, ArbiterResult] = {}
    results: dict[str, ArbiterResult] = {}
    _AUDIT["armed"] = True
    try:
        # Reference calls are watched too: a decide() that reads and caches the raw
        # files on its first call would be caught here.
        for cid, store in originals.items():
            reference[cid] = decide(store)
        os.rename(sample, hidden)
        try:
            for cid, dump in dumps.items():
                results[cid] = decide(EvidenceStore.model_validate_json(dump))
        finally:
            os.rename(hidden, sample)
    finally:
        _AUDIT["armed"] = False
    assert sample.exists()
    assert opened == [], f"REQ-2: files opened during decide: {opened}"
    for cid in KIT:
        assert results[cid].decision == reference[cid].decision
        assert results[cid].rule == reference[cid].rule


# ---------------------------------------------------------------- AC-12


def test_ac12_letter_content() -> None:
    letters = {}
    for cid in KIT:
        store = kit_store(cid)
        letters[cid] = render_letter(decide(store), store)
        assert cid in letters[cid]
    assert "1550 EUR" in letters["CLM-SYN-001"]
    assert "C-05" in letters["CLM-SYN-001"]
    assert "C-02" in letters["CLM-SYN-004"]
    low = letters["CLM-SYN-003"].lower()
    assert "vérifications complémentaires" in low
    for word in LETTER_FORBIDDEN:
        assert word not in low


# ---------------------------------------------------------------- AC-13


@pytest.mark.parametrize("claim_id", KIT)
def test_ac13_matches_expected_results(claim_id: str) -> None:
    exp = expected(claim_id)
    store = kit_store(claim_id)
    res = decide(store)
    assert_citations_resolve(res, store)
    assert res.decision.decision.value == exp["coverage_decision"]
    assert res.decision.route.value == exp["route"]
    assert res.fraud_risk == exp["fraud_risk"]
    assert set(exp["required_citations"]) <= set(res.decision.citations)


# ---------------------------------------------------------------- AC-14 .. AC-16


def test_ac14_quotes_found_by_source_and_key_not_by_id() -> None:
    base = ac1_store()
    others = [e for e in base.evidences if e.source_type.value != "pdf"]
    quotes = [
        *estimate_evidences("data/a.txt", 1, amount_eur=2400),
        *estimate_evidences("data/b.txt", 2),
    ]
    store = base.model_copy(update={"evidences": [*others, *quotes]})
    res = decide(store)
    assert res.rule == "R6"
    assert res.decision.eligible_amount_eur == 1550
    assert "ev-pdf-estimate-2-amount" in res.decision.citations
    assert "ev-pdf-estimate-amount" not in res.decision.citations
    assert_citations_resolve(res, store)


def test_ac15_unparseable_issue_is_ignored() -> None:
    report = ConsistencyReport(
        status=ConsistencyStatus.INCONSISTENT, issues=["texte sans format ev-ghost"]
    )
    store = with_consistency(ac1_store(), report)
    res = decide(store)
    assert res.rule == "R4"
    assert res.decision.explanation == R4_NO_FINDING
    assert "ev-ghost" not in res.decision.citations
    assert_citations_resolve(res, store)


def _with_quote_confidence(store: EvidenceStore, confidence: float) -> EvidenceStore:
    evidences = [
        e.model_copy(update={"confidence": confidence}) if e.evidence_id == QUOTE_AMOUNT else e
        for e in store.evidences
    ]
    return store.model_copy(update={"evidences": evidences})


def test_ac16_low_confidence_quote_triggers_r5() -> None:
    low = decide(_with_quote_confidence(ac1_store(), 0.59))
    assert low.rule == "R5"
    assert low.decision.route is Route.HUMAN_REVIEW
    assert {QUOTE_AMOUNT, "C-03"} <= set(low.decision.citations)
    assert low.decision.confidence == pytest.approx(0.59)

    edge = decide(_with_quote_confidence(ac1_store(), 0.60))
    assert edge.rule == "R6"


def test_ac17_neutrality_guard_applies_on_every_route() -> None:
    store = with_fraud(ac1_store(), 0.5)
    ref = decide(store)
    assert ref.rule == "R6"
    accusing = Accusing(list(ref.decision.citations))
    res = decide(store, explainer=accusing)
    assert res.rule == "R6"
    assert res.decision.decision is CoverageDecision.COVERED
    assert res.explainer_attempts == 3
    assert res.decision.explanation == ref.decision.explanation
    low = res.decision.explanation.lower()
    for term in ("fraud", "tromp", "preuve de"):
        assert term not in low
    assert ErrorState.CITATION_INVALID not in res.decision.error_states
