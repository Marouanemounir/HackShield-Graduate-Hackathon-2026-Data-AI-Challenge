"""Arbiter output contract (shape required by RESULTS_EXPECTATIONS.md)."""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated

from pydantic import Field, StringConstraints, model_validator

from vericlaim.contracts._base import ContractModel

CITATION_PATTERN = r"^(ev-[a-z0-9-]+|C-\d{2})$"

#: A citation is either an evidence id of the EvidenceStore or a contract clause id.
Citation = Annotated[str, StringConstraints(pattern=CITATION_PATTERN)]


class ErrorState(StrEnum):
    """The five explicit error states of ARCHITECTURE.md."""

    INVALID_INPUT = "invalid_input"
    LOW_QUALITY = "low_quality"
    EXTRACTION_FAILED = "extraction_failed"
    CITATION_INVALID = "citation_invalid"
    NEEDS_HUMAN_REVIEW = "needs_human_review"


class CoverageDecision(StrEnum):
    COVERED = "covered"
    NOT_COVERED = "not_covered"
    UNDETERMINED = "undetermined"


class Route(StrEnum):
    AUTOMATIC = "automatic"
    HUMAN_REVIEW = "human_review"
    FRAUD_REVIEW = "fraud_review"


class Decision(ContractModel):
    """Final, citable decision. Existence of each citation is checked by the arbiter (T-08)."""

    claim_id: str = Field(min_length=1)
    decision: CoverageDecision
    route: Route
    fraud_score: float = Field(ge=0.0, le=1.0)
    fraud_signals: list[str] = Field(default_factory=list)
    eligible_amount_eur: float | None = Field(ge=0.0)
    citations: list[Citation]
    confidence: float = Field(ge=0.0, le=1.0)
    needs_human_review: bool
    explanation: str = Field(min_length=1)
    error_states: list[ErrorState] = Field(default_factory=list)

    @model_validator(mode="after")
    def _invariants(self) -> Decision:
        if self.needs_human_review != (self.route is not Route.AUTOMATIC):
            raise ValueError("needs_human_review must be true exactly when route is not automatic")
        if self.decision is CoverageDecision.COVERED and self.eligible_amount_eur is None:
            raise ValueError("a covered decision must state eligible_amount_eur")
        return self
