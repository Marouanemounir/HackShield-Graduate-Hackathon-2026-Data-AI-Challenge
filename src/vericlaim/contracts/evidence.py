"""Evidence, fraud and consistency contracts that make up the EvidenceStore."""

from __future__ import annotations

import re
from collections import Counter
from enum import StrEnum
from typing import Any, Literal

from pydantic import Field, SerializerFunctionWrapHandler, model_serializer, model_validator

from vericlaim.contracts._base import ContractModel

EVIDENCE_ID_PATTERN = r"^ev-[a-z0-9-]+$"


class SourceType(StrEnum):
    FORM = "form"
    IMAGE = "image"
    PDF = "pdf"
    AUDIO = "audio"
    CONTRACT = "contract"


#: Allowed ``evidence_id`` prefixes for each source (SPEC-00 §3).
EVIDENCE_PREFIXES: dict[SourceType, tuple[str, ...]] = {
    SourceType.FORM: ("ev-form-",),
    SourceType.IMAGE: ("ev-image-",),
    SourceType.PDF: ("ev-pdf-",),
    SourceType.AUDIO: ("ev-audio-",),
    SourceType.CONTRACT: ("ev-contract-", "ev-policy-"),
}


class Evidence(ContractModel):
    """One structured finding written by a specialist; the only thing the arbiter may read."""

    evidence_id: str = Field(pattern=EVIDENCE_ID_PATTERN)
    source_type: SourceType
    source_ref: str | None = None
    claim: str = Field(min_length=1)
    confidence: float = Field(ge=0.0, le=1.0)
    attributes: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _prefix_matches_source(self) -> Evidence:
        prefixes = EVIDENCE_PREFIXES[self.source_type]
        if not self.evidence_id.startswith(prefixes):
            raise ValueError(
                f"evidence_id {self.evidence_id!r} must start with one of {prefixes} "
                f"for source_type {self.source_type.value!r}"
            )
        return self

    @model_serializer(mode="wrap")
    def _omit_missing_source_ref(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        # The kit JSON schema types source_ref as a string: omit it rather than emit null.
        data: dict[str, Any] = handler(self)
        if data.get("source_ref") is None:
            data.pop("source_ref", None)
        return data


class FraudSignal(ContractModel):
    """An explainable fraud indicator. A signal is never proof of fraud (clause C-04)."""

    code: str = Field(min_length=1)
    description: str = Field(min_length=1)
    weight: float = Field(ge=0.0, le=1.0)
    evidence_ids: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _evidence_ids_well_formed(self) -> FraudSignal:
        bad = [e for e in self.evidence_ids if not re.fullmatch(EVIDENCE_ID_PATTERN, e)]
        if bad:
            raise ValueError(f"malformed evidence ids in fraud signal: {bad}")
        return self


class FraudAssessment(ContractModel):
    score: float = Field(ge=0.0, le=1.0)
    signals: list[str] = Field(default_factory=list)
    details: list[FraudSignal] = Field(default_factory=list)


class ConsistencyStatus(StrEnum):
    CONSISTENT = "consistent"
    AMBIGUOUS = "ambiguous"
    INCONSISTENT = "inconsistent"


class ConsistencyReport(ContractModel):
    status: ConsistencyStatus
    issues: list[str] = Field(default_factory=list)


class EvidenceStore(ContractModel):
    """Typed boundary between specialists and the blind arbiter."""

    claim_id: str = Field(min_length=1)
    domain: Literal["auto"] = "auto"
    evidences: list[Evidence]
    fraud: FraudAssessment
    consistency: ConsistencyReport

    @model_validator(mode="after")
    def _unique_ids(self) -> EvidenceStore:
        counts = Counter(e.evidence_id for e in self.evidences)
        dupes = sorted(i for i, n in counts.items() if n > 1)
        if dupes:
            raise ValueError(f"duplicate evidence_id in store: {dupes}")
        return self

    def get(self, evidence_id: str) -> Evidence | None:
        return next((e for e in self.evidences if e.evidence_id == evidence_id), None)

    def has(self, evidence_id: str) -> bool:
        return self.get(evidence_id) is not None

    def ids(self) -> frozenset[str]:
        return frozenset(e.evidence_id for e in self.evidences)
