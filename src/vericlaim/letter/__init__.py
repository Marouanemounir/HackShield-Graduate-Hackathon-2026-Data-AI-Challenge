"""Customer letter rendered from a deterministic template (SPEC-08).

The wording never presents a fraud signal as proof: a fraud review is announced as
"vérifications complémentaires".
"""

from __future__ import annotations

from vericlaim.arbiter import ArbiterResult
from vericlaim.arbiter.citations import clause_evidence_id
from vericlaim.contracts import CoverageDecision, EvidenceStore, Route


def _eur(amount: float) -> str:
    return repr(float(amount)).removesuffix(".0")


def _clause_lines(result: ArbiterResult, store: EvidenceStore, with_titles: bool) -> list[str]:
    lines = []
    for citation in result.decision.citations:
        if not citation.startswith("C-"):
            continue
        ev = store.get(clause_evidence_id(citation))
        title = ev.attributes.get("title") if ev is not None else None
        lines.append(f"- {citation} ({title})" if with_titles and title else f"- {citation}")
    return lines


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
            *_clause_lines(result, store, with_titles=False),
        ]
    elif decision.route is Route.HUMAN_REVIEW:
        lines += [
            "Votre dossier est transmis à un gestionnaire pour examen.",
            "Il peut manquer une pièce ou une information : nous reviendrons vers vous rapidement.",
            "",
            "Références contractuelles :",
            *_clause_lines(result, store, with_titles=True),
        ]
    elif decision.decision is CoverageDecision.COVERED:
        deductible = store.get("ev-policy-deductible")
        franchise = deductible.attributes.get("deductible_eur") if deductible else None
        eligible = decision.eligible_amount_eur or 0.0
        estimate = eligible + float(franchise or 0.0)
        lines += [
            "Nous avons le plaisir de vous informer que votre sinistre est pris en charge.",
            f"Montant du devis retenu : {_eur(estimate)} EUR.",
            f"Franchise prévue au contrat : {_eur(float(franchise or 0.0))} EUR.",
            f"Montant pris en charge : {_eur(eligible)} EUR.",
            "",
            "Clauses appliquées :",
            *_clause_lines(result, store, with_titles=True),
        ]
    else:
        lines += [
            "Après examen, votre sinistre n'est pas couvert par les garanties de votre contrat.",
            decision.explanation,
            "",
            "Clauses appliquées :",
            *_clause_lines(result, store, with_titles=True),
        ]
    lines += ["", "Nous restons à votre disposition.", "Le service sinistres"]
    return "\n".join(lines) + "\n"
