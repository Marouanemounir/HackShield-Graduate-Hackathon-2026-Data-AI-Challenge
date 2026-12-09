"""Claim ingestion and validation (SPEC-01).

Normalises both kit formats into a canonical :class:`Claim`, resolves the policy and
checks attachments (presence, size, type, location) without ever reading their content.
"""

from __future__ import annotations

import json
import unicodedata
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal

from pydantic import ValidationError

from vericlaim.config import (
    AUTO_INCIDENT_TYPES,
    DAMAGE_IMAGE_REQUIRED_FOR,
    INCIDENT_TYPE_KEYWORDS,
    REPAIR_DOCUMENT_KINDS,
)
from vericlaim.contracts import (
    AttachmentKind,
    Claim,
    ClaimContext,
    ErrorState,
    Policy,
    SpecialistError,
    kind_from_path,
)
from vericlaim.contracts._base import ContractModel

AttachmentStatus = Literal["ok", "missing", "empty", "unsupported", "outside_root"]
MissingDocument = Literal["damage_image", "repair_document"]

_STATUS_MESSAGES: dict[str, str] = {
    "missing": "pièce jointe introuvable",
    "empty": "pièce jointe vide (0 octet)",
    "unsupported": "type de pièce jointe non supporté",
    "outside_root": "chemin de pièce jointe hors du dossier autorisé",
}


class AttachmentCheck(ContractModel):
    path: str
    kind: AttachmentKind
    status: AttachmentStatus


class IngestResult(ContractModel):
    claim_id: str | None
    context: ClaimContext | None
    attachments: list[AttachmentCheck]
    missing_documents: list[MissingDocument]
    errors: list[SpecialistError]
    warnings: list[str]

    @property
    def usable(self) -> bool:
        return self.context is not None


def _error(state: ErrorState, message: str, source_ref: str | None = None) -> SpecialistError:
    return SpecialistError(state=state, message=message, source_ref=source_ref)


UNKNOWN_INCIDENT_TYPE = "unknown"


def classify_incident(description: str) -> str:
    """Deterministic keyword classifier (REQ-10); ``unknown`` when nothing matches."""
    folded = unicodedata.normalize("NFKD", description.lower())
    text = "".join(ch for ch in folded if not unicodedata.combining(ch))
    for incident_type, keywords in INCIDENT_TYPE_KEYWORDS.items():
        if any(k in text for k in keywords):
            return incident_type
    return UNKNOWN_INCIDENT_TYPE


def _normalise(raw: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Return (canonical claim dict, embedded policy dict or None) for format A or B."""
    data = dict(raw)
    embedded: dict[str, Any] | None = None
    if isinstance(data.get("policy"), Mapping):  # format B (data/sample-claim)
        embedded = dict(data.pop("policy"))
        data.setdefault("policy_id", embedded.get("policy_id"))
        incident = data.get("incident")
        if isinstance(incident, Mapping):
            incident = dict(incident)
            if "estimated_amount_eur" not in data and "estimated_amount_eur" in incident:
                data["estimated_amount_eur"] = incident.pop("estimated_amount_eur")
            data["incident"] = incident
    data.pop("domain", None)
    attachments = data.get("attachments", [])
    if isinstance(attachments, list):  # format B entries are {type, path}; keep bad ones as-is
        data["attachments"] = [
            a["path"] if isinstance(a, Mapping) and isinstance(a.get("path"), str) else a
            for a in attachments
        ]
    return data, embedded


def _rejected(
    claim_id: str | None,
    errors: list[SpecialistError],
    warnings: list[str],
    checks: list[AttachmentCheck] | None = None,
) -> IngestResult:
    return IngestResult(
        claim_id=claim_id,
        context=None,
        attachments=checks or [],
        missing_documents=[],
        errors=errors,
        warnings=warnings,
    )


def _check_attachment(path: str, base_dir: Path, root: Path) -> AttachmentCheck:
    kind = kind_from_path(path)
    resolved = (base_dir / path).resolve()
    status: AttachmentStatus
    if not resolved.is_relative_to(root):
        status = "outside_root"
    elif not resolved.is_file():
        status = "missing"
    elif resolved.stat().st_size == 0:
        status = "empty"
    elif kind == "unknown":
        status = "unsupported"
    else:
        status = "ok"
    return AttachmentCheck(path=path, kind=kind, status=status)


def ingest_claim(
    raw: Mapping[str, Any],
    base_dir: Path,
    policies: Mapping[str, Policy] | None = None,
    allowed_root: Path | None = None,
) -> IngestResult:
    root = (allowed_root or base_dir.parent).resolve()
    errors: list[SpecialistError] = []
    warnings: list[str] = []
    claim_id = raw.get("claim_id") if isinstance(raw.get("claim_id"), str) else None

    data, embedded = _normalise(raw)
    incident_raw = data.get("incident")
    if isinstance(incident_raw, Mapping) and not incident_raw.get("type"):
        inferred = classify_incident(str(incident_raw.get("description", "")))
        data["incident"] = {**incident_raw, "type": inferred}
        warnings.append(f"type d'incident déduit : {inferred}")
    out_of_domain = "domain" in raw and raw.get("domain") != "auto"

    # Attachments are checked before building the Claim so that rejected ones are excluded.
    declared = data.get("attachments", [])
    if declared is None:
        declared = []
    if not isinstance(declared, list):
        errors.append(
            _error(
                ErrorState.INVALID_INPUT,
                f"dossier non normalisable : attachments doit être une liste "
                f"(reçu {type(declared).__name__})",
                source_ref="claim#/attachments",
            )
        )
        return _rejected(claim_id, errors, warnings)
    checks: list[AttachmentCheck] = []
    for i, entry in enumerate(declared):
        if not isinstance(entry, str) or not entry:
            errors.append(
                _error(
                    ErrorState.INVALID_INPUT,
                    f"pièce jointe n°{i} sans chemin exploitable : {entry!r}",
                    source_ref=f"claim#/attachments/{i}",
                )
            )
            continue
        checks.append(_check_attachment(entry, base_dir, root))
    for check in checks:
        if check.status != "ok":
            errors.append(
                _error(
                    ErrorState.INVALID_INPUT,
                    f"{_STATUS_MESSAGES[check.status]} : {check.path}",
                    source_ref=check.path,
                )
            )
    data["attachments"] = [c.path for c in checks if c.status == "ok"]

    try:
        claim = Claim.model_validate(data)
    except ValidationError as exc:
        fields = sorted({".".join(str(p) for p in e["loc"]) or "<racine>" for e in exc.errors()})
        errors.append(
            _error(
                ErrorState.INVALID_INPUT, f"dossier non normalisable, champs invalides : {fields}"
            )
        )
        return _rejected(claim_id, errors, warnings, checks)

    policy = (policies or {}).get(claim.policy_id)
    embedded_id = embedded.get("policy_id") if embedded is not None else None
    if embedded is not None and embedded_id != claim.policy_id:
        # Never attach another policy's coverage or deductible to this claim.
        errors.append(
            _error(
                ErrorState.INVALID_INPUT,
                f"identifiants de police contradictoires : policy_id={claim.policy_id!r}, "
                f"police jointe={embedded_id!r}",
                source_ref="claim#/policy/policy_id",
            )
        )
        embedded = None
    if policy is None and embedded is not None:
        try:
            policy = Policy.model_validate(embedded)
        except ValidationError:
            policy = None
    if policy is None:
        errors.append(
            _error(
                ErrorState.INVALID_INPUT,
                f"police {claim.policy_id} introuvable ou incomplète",
                source_ref=f"policy:{claim.policy_id}",
            )
        )

    kinds = {a.kind for a in claim.attachments}
    missing: list[MissingDocument] = []
    if claim.incident.type in DAMAGE_IMAGE_REQUIRED_FOR and "image" not in kinds:
        missing.append("damage_image")
    if not kinds & REPAIR_DOCUMENT_KINDS:
        missing.append("repair_document")
    if missing:
        errors.append(
            _error(
                ErrorState.NEEDS_HUMAN_REVIEW,
                f"pièce(s) requise(s) manquante(s) : {missing} — une pièce manquante ne "
                "prouve pas une fraude (clause C-03)",
            )
        )

    if out_of_domain or claim.incident.type not in AUTO_INCIDENT_TYPES:
        errors.append(
            _error(
                ErrorState.NEEDS_HUMAN_REVIEW,
                f"dossier hors domaine auto (domain={raw.get('domain', 'auto')!r}, "
                f"incident.type={claim.incident.type!r})",
            )
        )

    return IngestResult(
        claim_id=claim.claim_id,
        context=ClaimContext(claim=claim, policy=policy, base_dir=base_dir),
        attachments=checks,
        missing_documents=missing,
        errors=errors,
        warnings=warnings,
    )


def load_policies(path: Path) -> dict[str, Policy]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    policies = [Policy.model_validate(p) for p in raw]
    return {p.policy_id: p for p in policies}


def ingest_dataset(dataset_dir: Path) -> list[IngestResult]:
    policies = load_policies(dataset_dir / "policies.json")
    raw_claims = json.loads((dataset_dir / "claims.json").read_text(encoding="utf-8"))
    results: list[IngestResult] = []
    for raw in raw_claims:
        if not isinstance(raw, Mapping):
            results.append(
                IngestResult(
                    claim_id=None,
                    context=None,
                    attachments=[],
                    missing_documents=[],
                    errors=[_error(ErrorState.INVALID_INPUT, "entrée de dossier non objet JSON")],
                    warnings=[],
                )
            )
            continue
        results.append(ingest_claim(raw, base_dir=dataset_dir, policies=policies))
    return results
