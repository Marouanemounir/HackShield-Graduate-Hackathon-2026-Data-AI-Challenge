"""Customer letter rendered from a deterministic template (SPEC-08).

The wording never presents a fraud signal as proof: a fraud review is announced as
"vérifications complémentaires".
"""

from __future__ import annotations

from vericlaim.arbiter import ArbiterResult, usable_amount
from vericlaim.arbiter.citations import clause_evidence_id
from vericlaim.config import EXPLANATION_FORBIDDEN_TERMS
from vericlaim.contracts import CoverageDecision, EvidenceStore, Route, SourceType


def _eur(amount: float) -> str:
    return repr(float(amount)).removesuffix(".0")


def _neutral_title(title: object) -> str | None:
    if not isinstance(title, str) or not title.strip():
        return None
    low = title.casefold()
    if any(term in low for term in (*EXPLANATION_FORBIDDEN_TERMS, "preuve")):
        return None  # fall back to the bare clause id
    return title.strip()


def _clause_lines(result: ArbiterResult, store: EvidenceStore) -> list[str]:
    lines = []
    for citation in result.decision.citations:
        if not citation.startswith("C-"):
            continue
        ev = store.get(clause_evidence_id(citation))
        title = _neutral_title(ev.attributes.get("title")) if ev is not None else None
        lines.append(f"- {citation} ({title})" if title else f"- {citation}")
    return lines


def _covered_amounts(result: ArbiterResult, store: EvidenceStore) -> tuple[float, float, float]:
    """(estimate, deductible, eligible) read from the evidences cited by R6, never rebuilt."""
    estimate = 0.0
    for citation in result.decision.citations:
        ev = store.get(citation)
        if ev is not None and ev.source_type is SourceType.PDF:
            amount = usable_amount(ev.attributes.get("amount_eur"))
            if amount is not None:
                estimate = amount
                break
    deductible_ev = store.get("ev-policy-deductible")
    deductible = (
        usable_amount(deductible_ev.attributes.get("deductible_eur")) if deductible_ev else None
    )
    return estimate, deductible or 0.0, result.decision.eligible_amount_eur or 0.0


def render_letter(result: ArbiterResult, store: EvidenceStore) -> str:
    decision = result.decision
    lines = [
        f"Objet : votre déclaration de sinistre {decision.claim_id}",
        "",
        "Madame, Monsieur,",
        "",
    ]
    if decision.route is Route.FRAUD_REVIEW:
        lines += [
            "Votre dossier fait l'objet de vérifications complémentaires avant toute décision.",
            "Un gestionnaire vous contactera si des informations supplémentaires sont nécessaires.",
            "",
            "Références contractuelles :",
            *_clause_lines(result, store),
        ]
    elif decision.route is Route.HUMAN_REVIEW:
        lines += [
            "Votre dossier est transmis à un gestionnaire pour examen.",
            "Il peut manquer une pièce ou une information : nous reviendrons vers vous rapidement.",
            "",
            "Références contractuelles :",
            *_clause_lines(result, store),
        ]
    elif decision.decision is CoverageDecision.COVERED:
        estimate, franchise, eligible = _covered_amounts(result, store)
        lines += [
            "Nous avons le plaisir de vous informer que votre sinistre est pris en charge.",
            f"Montant du devis retenu : {_eur(estimate)} EUR.",
            f"Franchise prévue au contrat : {_eur(franchise)} EUR.",
            f"Montant pris en charge : {_eur(eligible)} EUR.",
            "",
            "Clauses appliquées :",
            *_clause_lines(result, store),
        ]
    else:
        lines += [
            "Après examen, votre sinistre n'est pas couvert par les garanties de votre contrat.",
            decision.explanation,
            "",
            "Clauses appliquées :",
            *_clause_lines(result, store),
        ]
    lines += ["", "Nous restons à votre disposition.", "Le service sinistres"]
    return "\n".join(lines) + "\n"
