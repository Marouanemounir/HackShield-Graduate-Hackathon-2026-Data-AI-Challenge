"""Blind rule-based arbiter (SPEC-08).

The arbiter only sees a revalidated EvidenceStore snapshot and the upstream error states.
It never opens a file. Rules R1..R6 are applied in order; the first that matches decides.
"""

from __future__ import annotations

import math
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Literal, Protocol

from vericlaim.arbiter.citations import CitationIssue, validate_citations
from vericlaim.config import (
    DAMAGE_IMAGE_REQUIRED_FOR,
    EXPLAINER_MAX_ATTEMPTS,
    EXPLANATION_FORBIDDEN_TERMS,
    FRAUD_MEDIUM_THRESHOLD,
    FRAUD_REVIEW_THRESHOLD,
    MIN_DECISION_CONFIDENCE,
)
from vericlaim.consistency import Finding, parse_issue
from vericlaim.contracts import (
    ConsistencyStatus,
    CoverageDecision,
    Decision,
    ErrorState,
    Evidence,
    EvidenceStore,
    Route,
    SourceType,
)
from vericlaim.contracts._base import ContractModel

FraudRisk = Literal["low", "medium", "high", "unknown"]

_R4_TAIL = (
    "Ce signal justifie une revue approfondie ; il n'est pas, à lui seul, une preuve "
    "et aucune conclusion n'est tirée avant cette revue."
)
_POLICY_IDS = ("ev-policy-period", "ev-policy-coverage", "ev-policy-deductible")
_REVIEW_STATES = frozenset(
    {
        ErrorState.INVALID_INPUT,
        ErrorState.EXTRACTION_FAILED,
        ErrorState.LOW_QUALITY,
        ErrorState.NEEDS_HUMAN_REVIEW,
    }
)


class Explainer(Protocol):
    def explain(self, draft: Decision, store: EvidenceStore) -> tuple[str, list[str]]: ...


class ArbiterResult(ContractModel):
    decision: Decision
    fraud_risk: FraudRisk
    rule: str
    explainer_attempts: int
    rejected_citations: list[CitationIssue]


@dataclass
class _Draft:
    rule: str
    decision: CoverageDecision
    route: Route
    citations: list[str]
    explanation: str
    fraud_risk: FraudRisk
    eligible: float | None = None
    extra_states: list[ErrorState] = field(default_factory=list)


def _eur(amount: float) -> str:
    return repr(float(amount)).removesuffix(".0")


def _risk_from_score(score: float) -> FraudRisk:
    if score >= FRAUD_REVIEW_THRESHOLD:
        return "high"
    if score >= FRAUD_MEDIUM_THRESHOLD:
        return "medium"
    return "low"


def usable_amount(value: object) -> float | None:
    """A finite, non-negative EUR amount, or ``None`` if the attribute is unusable.

    Evidence attributes are free-form at contract level: booleans, strings, huge integers
    (``10**400``) or non-finite floats are rejected instead of raising (SPEC-08 §3).
    """
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    try:
        amount = float(value)
    except OverflowError:
        return None
    return amount if math.isfinite(amount) and amount >= 0 else None


class _Facts:
    """Read-only view of the store, by source type and attribute key."""

    def __init__(self, store: EvidenceStore) -> None:
        self.store = store

    def attr(self, evidence_id: str, key: str) -> object:
        ev = self.store.get(evidence_id)
        return None if ev is None else ev.attributes.get(key)

    def present(self, *ids: str) -> list[str]:
        """Candidate citations that pass the 3-level validator, in order, without duplicates.

        Validation happens *before* a rule is chosen: a clause that cannot be published
        (bad format, missing evidence) never counts as the rule's clause (SPEC-08 §3).
        """
        out: list[str] = []
        for cid in ids:
            if cid not in out and not validate_citations([cid], self.store):
                out.append(cid)
        return out

    def estimates(self) -> list[tuple[Evidence, float]]:
        found = []
        for ev in self.store.evidences:
            if ev.source_type is SourceType.PDF:
                amount = usable_amount(ev.attributes.get("amount_eur"))
                if amount is not None:
                    found.append((ev, amount))
        return found

    def deductible(self) -> float | None:
        return usable_amount(self.attr("ev-policy-deductible", "deductible_eur"))

    def exclusion_clauses(self) -> list[str]:
        return [
            str(ev.attributes["clause_id"])
            for ev in self.store.evidences
            if ev.source_type is SourceType.CONTRACT
            and ev.attributes.get("polarity") == "exclusion"
            and "clause_id" in ev.attributes
        ]

    def findings(self) -> list[Finding]:
        out = []
        for issue in self.store.consistency.issues:
            try:
                out.append(parse_issue(issue))
            except ValueError:
                continue
        return out


def _has_clause(citations: Sequence[str]) -> bool:
    return any(c.startswith("C-") for c in citations)


def _ambiguous(
    facts: _Facts,
    reason: str,
    findings: Sequence[Finding],
    score: float,
    weak_ids: Sequence[str] = (),
) -> _Draft:
    ids = [*(i for f in findings for i in f.evidence_ids), *weak_ids]
    clause = "C-03" if facts.present("C-03") else "C-01"
    return _Draft(
        rule="R5",
        decision=CoverageDecision.UNDETERMINED,
        route=Route.HUMAN_REVIEW,
        citations=facts.present(*ids, clause),
        explanation=f"{reason} Le dossier est transmis en revue humaine.",
        fraud_risk=_risk_from_score(score),
    )


def _clauseless(facts: _Facts, score: float) -> _Draft:
    """R2/R4/R6 without any citable clause: fall back to review (citation_invalid)."""
    fallback = _ambiguous(
        facts,
        "La clause contractuelle requise est introuvable dans les preuves.",
        facts.findings(),
        score,
    )
    fallback.extra_states.append(ErrorState.CITATION_INVALID)
    return fallback


def _rules(facts: _Facts, upstream: Sequence[ErrorState]) -> _Draft:
    store = facts.store
    score = store.fraud.score
    incident_type = str(facts.attr("ev-form-incident-type", "incident_type") or "inconnu")

    # R1 — policy evidence missing or unusable (deductible that is not a usable amount).
    if not all(store.has(i) for i in _POLICY_IDS) or facts.deductible() is None:
        return _Draft(
            rule="R1",
            decision=CoverageDecision.UNDETERMINED,
            route=Route.HUMAN_REVIEW,
            citations=facts.present(
                "ev-form-incident-date", "ev-form-incident-type", "ev-form-attachments", "C-03"
            ),
            explanation=(
                "Les informations de la police sont incomplètes ou inexploitables : la "
                "couverture ne peut pas "
                "être évaluée. Le dossier est transmis en revue humaine."
            ),
            fraud_risk="unknown",
        )

    # R2 — not covered (period or coverage).
    if facts.attr("ev-policy-period", "incident_within_period") is False:
        draft = _Draft(
            rule="R2",
            decision=CoverageDecision.NOT_COVERED,
            route=Route.AUTOMATIC,
            citations=facts.present("ev-policy-period", "ev-form-incident-date", "C-01"),
            explanation="Le sinistre est survenu en dehors de la période de garantie de la police.",
            fraud_risk=_risk_from_score(score),
        )
        return draft if _has_clause(draft.citations) else _clauseless(facts, score)
    if facts.attr("ev-policy-coverage", "incident_type_covered") is False:
        no_guarantee = facts.attr("ev-policy-coverage", "required_coverage") is None
        clauses = (facts.exclusion_clauses() if no_guarantee else []) or ["C-01"]
        draft = _Draft(
            rule="R2",
            decision=CoverageDecision.NOT_COVERED,
            route=Route.AUTOMATIC,
            citations=facts.present("ev-policy-coverage", "ev-form-incident-type", *clauses),
            explanation=(
                f"Un incident de type {incident_type} n'est pas couvert par les garanties de "
                "la police."
            ),
            fraud_risk=_risk_from_score(score),
        )
        if _has_clause(draft.citations):
            cited = ", ".join(c for c in draft.citations if c.startswith("C-"))
            draft.explanation += f" Clause(s) appliquée(s) : {cited}."
            return draft
        return _clauseless(facts, score)

    # R3 — missing or unusable documents.
    missing: list[str] = []
    if facts.attr("ev-form-attachments", "has_repair_document") is not True:
        missing.append("devis de réparation")
    elif not facts.estimates():
        missing.append("montant du devis non extrait")
    if (
        incident_type in DAMAGE_IMAGE_REQUIRED_FOR
        and facts.attr("ev-form-attachments", "has_damage_image") is not True
    ):
        missing.append("photo des dommages")
    blocking = [s.value for s in upstream if s in _REVIEW_STATES]
    if missing or blocking:
        reasons = missing + [f"état {s}" for s in dict.fromkeys(blocking)]
        return _Draft(
            rule="R3",
            decision=CoverageDecision.UNDETERMINED,
            route=Route.HUMAN_REVIEW,
            citations=facts.present("ev-form-attachments", "C-03"),
            explanation=(
                f"Une pièce importante manque ou n'a pas pu être exploitée ({', '.join(reasons)}). "
                "Une pièce manquante ne prouve pas une fraude : le dossier est transmis en revue "
                "humaine."
            ),
            fraud_risk="unknown",
        )

    # R4 — material contradictions or high fraud signal.
    findings = facts.findings()
    if (
        store.consistency.status is ConsistencyStatus.INCONSISTENT
        or score >= FRAUD_REVIEW_THRESHOLD
    ):
        material = [f for f in findings if f.severity == "material"]
        ids = [i for f in material for i in f.evidence_ids]
        codes = ", ".join(dict.fromkeys(f.code for f in material))
        opening = (
            f"Les pièces présentent des contradictions ({codes})."
            if codes
            else "Le contrôle de cohérence ou le score de risque a levé un signal."
        )
        draft = _Draft(
            rule="R4",
            decision=CoverageDecision.UNDETERMINED,
            route=Route.FRAUD_REVIEW,
            citations=facts.present(*ids, "ev-form-incident-date", "C-01", "C-04"),
            explanation=f"{opening} {_R4_TAIL}",
            fraud_risk="high",
        )
        return draft if _has_clause(draft.citations) else _clauseless(facts, score)

    # R5 — minor inconsistencies.
    if store.consistency.status is ConsistencyStatus.AMBIGUOUS:
        codes = ", ".join(dict.fromkeys(f.code for f in findings))
        return _ambiguous(
            facts, f"Les pièces présentent des écarts mineurs ({codes}).", findings, score
        )

    # R6 — covered.
    est_ev, est_amount = min(facts.estimates(), key=lambda item: item[1])
    deductible = facts.deductible() or 0.0  # usable: checked by R1
    eligible = max(0.0, est_amount - deductible)
    draft = _Draft(
        rule="R6",
        decision=CoverageDecision.COVERED,
        route=Route.AUTOMATIC,
        citations=facts.present(
            "ev-form-incident-date",
            "ev-policy-period",
            "ev-policy-coverage",
            est_ev.evidence_id,
            "ev-policy-deductible",
            "C-01",
            "C-05",
        ),
        explanation=(
            f"Sinistre de type {incident_type} couvert. Le montant éligible est le devis de "
            f"{_eur(est_amount)} EUR moins la franchise de {_eur(deductible)} EUR, soit "
            f"{_eur(eligible)} EUR."
        ),
        fraud_risk=_risk_from_score(score),
        eligible=eligible,
    )
    if not _has_clause(draft.citations):
        return _clauseless(facts, score)
    if _confidence(facts, draft.citations) < MIN_DECISION_CONFIDENCE:
        weak = [
            c
            for c in draft.citations
            if c.startswith("ev-")
            and (ev := store.get(c)) is not None
            and ev.confidence < MIN_DECISION_CONFIDENCE
        ]
        return _ambiguous(
            facts, "La confiance dans certaines preuves est insuffisante.", [], score, weak
        )
    return draft


def _proposal(raw: object) -> tuple[str, list[str]] | None:
    """Structural check of an explainer answer: ``(text, [citation, ...])`` or ``None``."""
    if not isinstance(raw, tuple | list) or len(raw) != 2:
        return None
    text, citations = raw
    if not isinstance(text, str) or not isinstance(citations, list | tuple):
        return None
    if not all(isinstance(c, str) for c in citations):
        return None
    return text, list(citations)


def is_neutral(text: str, extra_terms: Sequence[str] = ()) -> bool:
    """Non-empty and free of accusatory wording, case- and accent-insensitive (REQ-5).

    Shared by the explainer guard and the letter's clause titles.
    """
    folded = unicodedata.normalize("NFKD", text.casefold())
    plain = "".join(ch for ch in folded if not unicodedata.combining(ch))
    terms = (*EXPLANATION_FORBIDDEN_TERMS, *extra_terms)
    return bool(plain.strip()) and not any(term in plain for term in terms)


def _confidence(facts: _Facts, citations: Sequence[str]) -> float:
    values = [
        ev.confidence
        for c in citations
        if c.startswith("ev-") and (ev := facts.store.get(c)) is not None
    ]
    return min(values, default=1.0)


def _decision(
    store: EvidenceStore, draft: _Draft, states: list[ErrorState], explanation: str
) -> Decision:
    return Decision(
        claim_id=store.claim_id,
        decision=draft.decision,
        route=draft.route,
        fraud_score=store.fraud.score,
        fraud_signals=list(store.fraud.signals),
        eligible_amount_eur=draft.eligible,
        citations=draft.citations,
        confidence=_confidence(_Facts(store), draft.citations),
        needs_human_review=draft.route is not Route.AUTOMATIC,
        explanation=explanation,
        error_states=states,
    )


def decide(
    store: EvidenceStore,
    upstream_errors: Sequence[ErrorState] = (),
    explainer: Explainer | None = None,
) -> ArbiterResult:
    facts = _Facts(store)
    draft = _rules(facts, upstream_errors)
    # Defence in depth: rule citations come from the store, but are still validated.
    bad = {i.citation for i in validate_citations(draft.citations, store)}
    draft.citations = [c for c in draft.citations if c not in bad]
    states = list(dict.fromkeys([*upstream_errors, *draft.extra_states]))
    decision = _decision(store, draft, states, draft.explanation)

    attempts = 0
    rejected: list[CitationIssue] = []
    # fraud_review always publishes the fixed R4 template (SPEC-08, REQ-5).
    if explainer is not None and draft.route is not Route.FRAUD_REVIEW:
        # Free text is only publishable when the store carries no fraud signal at all
        # (zero score, no signal, no detail): a score can never become a conclusion.
        fraud = store.fraud
        free_text_allowed = (
            draft.fraud_risk == "low"
            and fraud.score == 0
            and not fraud.signals
            and not fraud.details
        )
        accepted: str | None = None
        while attempts < EXPLAINER_MAX_ATTEMPTS and accepted is None:
            attempts += 1
            try:
                answer = _proposal(explainer.explain(decision, store))
            except Exception:
                break
            if answer is None:
                continue  # malformed answer: retry, no citation_invalid
            text, proposed = answer
            issues = validate_citations(proposed, store)
            if issues:
                rejected.extend(issues)
                continue
            if free_text_allowed and is_neutral(text) and set(draft.citations) <= set(proposed):
                accepted = text.strip()
                draft.citations = list(dict.fromkeys([*draft.citations, *proposed]))
        if accepted is not None:
            decision = _decision(store, draft, states, accepted)
        elif rejected and ErrorState.CITATION_INVALID not in states:
            states.append(ErrorState.CITATION_INVALID)
            decision = _decision(store, draft, states, draft.explanation)

    return ArbiterResult(
        decision=decision,
        fraud_risk=draft.fraud_risk,
        rule=draft.rule,
        explainer_attempts=attempts,
        rejected_citations=rejected,
    )


__all__ = [
    "ArbiterResult",
    "CitationIssue",
    "Explainer",
    "FraudRisk",
    "decide",
    "is_neutral",
    "usable_amount",
    "validate_citations",
]
