"""Form and policy specialist (SPEC-02): turns the declaration and the policy into citable facts.

Deterministic, reads no file: only ``ctx.claim`` and ``ctx.policy``.
"""

from __future__ import annotations

import time
from datetime import UTC

from vericlaim.config import INCIDENT_COVERAGE, REPAIR_DOCUMENT_KINDS
from vericlaim.contracts import (
    ClaimContext,
    ErrorState,
    Evidence,
    SourceType,
    SpecialistError,
    SpecialistResult,
    SpecialistStatus,
)

_FORM = SourceType.FORM
_CONTRACT = SourceType.CONTRACT


class FormSpecialist:
    """Implements :class:`vericlaim.contracts.Specialist` for the form/policy modality."""

    name = "form"

    async def run(self, ctx: ClaimContext) -> SpecialistResult:
        started = time.perf_counter()
        evidences = _form_evidences(ctx)
        errors: list[SpecialistError] = []
        if ctx.policy is None:
            errors.append(
                SpecialistError(
                    state=ErrorState.INVALID_INPUT,
                    message=f"Police {ctx.claim.policy_id} introuvable ou incomplète : "
                    "aucun fait de couverture ne peut être établi.",
                    source_ref=f"policy:{ctx.claim.policy_id}",
                )
            )
        else:
            evidences.extend(_policy_evidences(ctx))
        return SpecialistResult(
            agent=self.name,
            status=SpecialistStatus.INVALID_INPUT if errors else SpecialistStatus.OK,
            evidences=evidences,
            errors=errors,
            duration_ms=(time.perf_counter() - started) * 1000,
        )


def _eur(amount: float) -> str:
    """Exact, shortest round-trip rendering of an amount (no rounding, no trailing ``.0``)."""
    text = repr(float(amount))
    return text.removesuffix(".0")


def _form_evidences(ctx: ClaimContext) -> list[Evidence]:
    claim = ctx.claim
    incident = claim.incident
    kinds = [a.kind for a in claim.attachments]
    n_image = kinds.count("image")
    n_document = sum(1 for k in kinds if k in REPAIR_DOCUMENT_KINDS)
    n_audio = kinds.count("audio")
    out = [
        Evidence(
            evidence_id="ev-form-incident-date",
            source_type=_FORM,
            source_ref="claim#/incident/date",
            claim=f"La date du sinistre déclarée est le {incident.date.isoformat()}.",
            confidence=1.0,
            attributes={"incident_date": incident.date.isoformat()},
        ),
        Evidence(
            evidence_id="ev-form-incident-type",
            source_type=_FORM,
            source_ref="claim#/incident/type",
            claim=f"Le type d'incident déclaré est {incident.type} : « {incident.description} »",
            confidence=1.0,
            attributes={"incident_type": incident.type, "description": incident.description},
        ),
        Evidence(
            evidence_id="ev-form-declared-amount",
            source_type=_FORM,
            source_ref="claim#/estimated_amount_eur",
            claim=f"Le montant déclaré par l'assuré est de {_eur(claim.estimated_amount_eur)} EUR.",
            confidence=1.0,
            attributes={"amount_eur": float(claim.estimated_amount_eur)},
        ),
        Evidence(
            evidence_id="ev-form-attachments",
            source_type=_FORM,
            source_ref="claim#/attachments",
            claim=(
                f"Le dossier contient {n_image} photo(s), {n_document} document(s) "
                f"et {n_audio} enregistrement(s) audio exploitables."
            ),
            confidence=1.0,
            attributes={
                "n_image": n_image,
                "n_document": n_document,
                "n_audio": n_audio,
                "has_damage_image": n_image > 0,
                "has_repair_document": n_document > 0,
            },
        ),
    ]
    if claim.declared_at is not None:
        # Naive timestamps are UTC (kit forms use the Z suffix) — SPEC-02 §3.
        declared_at = claim.declared_at
        if declared_at.tzinfo is None:
            declared_at = declared_at.replace(tzinfo=UTC)
        delay = (declared_at.date() - incident.date).days
        out.append(
            Evidence(
                evidence_id="ev-form-declared-at",
                source_type=_FORM,
                source_ref="claim#/declared_at",
                claim=(
                    f"Le sinistre a été déclaré le {declared_at.date().isoformat()}, "
                    f"soit {delay} jour(s) après l'incident."
                ),
                confidence=1.0,
                attributes={
                    "declared_at": declared_at.isoformat(),
                    "reporting_delay_days": delay,
                },
            )
        )
    return out


def _policy_evidences(ctx: ClaimContext) -> list[Evidence]:
    policy = ctx.policy
    assert policy is not None  # guarded by caller
    incident = ctx.claim.incident
    within = policy.effective_from <= incident.date <= policy.effective_to
    since_start = (incident.date - policy.effective_from).days
    required = INCIDENT_COVERAGE.get(incident.type)
    covered = required is not None and required in policy.coverage
    period_txt = "pendant" if within else "en dehors de"
    if covered:
        coverage_txt = (
            f"La police {policy.policy_id} contient la garantie {required}, "
            f"requise pour un incident de type {incident.type}."
        )
    elif required is None:
        coverage_txt = (
            f"La police {policy.policy_id} ne contient pas la garantie requise pour un "
            f"incident de type {incident.type} : aucune garantie ne correspond à ce type."
        )
    else:
        coverage_txt = (
            f"La police {policy.policy_id} ne contient pas la garantie {required} requise "
            f"pour un incident de type {incident.type}."
        )
    return [
        Evidence(
            evidence_id="ev-policy-period",
            source_type=_CONTRACT,
            source_ref=f"policy:{policy.policy_id}#effective_dates",
            claim=(
                f"L'incident du {incident.date.isoformat()} survient {period_txt} la période "
                f"de garantie de la police {policy.policy_id} "
                f"({policy.effective_from.isoformat()} au {policy.effective_to.isoformat()})."
            ),
            confidence=1.0,
            attributes={
                "effective_from": policy.effective_from.isoformat(),
                "effective_to": policy.effective_to.isoformat(),
                "incident_within_period": within,
                "days_since_policy_start": since_start,
            },
        ),
        Evidence(
            evidence_id="ev-policy-coverage",
            source_type=_CONTRACT,
            source_ref=f"policy:{policy.policy_id}#coverage",
            claim=coverage_txt,
            confidence=1.0,
            attributes={
                "coverage": list(policy.coverage),
                "required_coverage": required,
                "incident_type_covered": covered,
            },
        ),
        Evidence(
            evidence_id="ev-policy-deductible",
            source_type=_CONTRACT,
            source_ref=f"policy:{policy.policy_id}#deductible_eur",
            claim=(
                f"La franchise de la police {policy.policy_id} est de "
                f"{_eur(policy.deductible_eur)} EUR."
            ),
            confidence=1.0,
            attributes={"deductible_eur": float(policy.deductible_eur)},
        ),
    ]
