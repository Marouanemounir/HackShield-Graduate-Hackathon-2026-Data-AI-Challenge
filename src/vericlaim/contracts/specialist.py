"""Specialist interface shared by every agent writing into the EvidenceStore."""

from __future__ import annotations

from enum import StrEnum
from pathlib import Path
from typing import Protocol, runtime_checkable

from pydantic import Field, model_validator

from vericlaim.contracts._base import ContractModel
from vericlaim.contracts.claim import Claim, Policy
from vericlaim.contracts.decision import ErrorState
from vericlaim.contracts.evidence import Evidence


class SpecialistStatus(StrEnum):
    OK = "ok"
    LOW_QUALITY = "low_quality"
    EXTRACTION_FAILED = "extraction_failed"
    INVALID_INPUT = "invalid_input"


class SpecialistError(ContractModel):
    state: ErrorState
    message: str = Field(min_length=1)
    source_ref: str | None = None


class SpecialistResult(ContractModel):
    agent: str = Field(min_length=1)
    status: SpecialistStatus
    evidences: list[Evidence] = Field(default_factory=list)
    errors: list[SpecialistError] = Field(default_factory=list)
    duration_ms: float = Field(default=0.0, ge=0.0)

    @model_validator(mode="after")
    def _status_matches_errors(self) -> SpecialistResult:
        if self.status is SpecialistStatus.OK and self.errors:
            raise ValueError("an ok result must not carry errors")
        if self.status is not SpecialistStatus.OK and not self.errors:
            raise ValueError(f"status {self.status.value!r} requires at least one error")
        return self


class ClaimContext(ContractModel):
    """What a specialist receives: the canonical claim, its policy and where raw files live."""

    claim: Claim
    policy: Policy | None
    base_dir: Path


@runtime_checkable
class Specialist(Protocol):
    name: str

    async def run(self, ctx: ClaimContext) -> SpecialistResult: ...
