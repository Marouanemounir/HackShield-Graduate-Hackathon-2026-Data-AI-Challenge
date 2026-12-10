"""HTTP view models of the API (SPEC-11 §3.3).

These are API-local views, not shared contracts: nothing here is added to
``vericlaim.contracts``. They reuse the contracts and ``ClaimOutcome`` / ``StepTrace``.
"""

from __future__ import annotations

import math
from datetime import datetime
from pathlib import Path
from typing import Literal

from pydantic import Field, ValidationInfo, field_validator

from vericlaim.arbiter import FraudRisk
from vericlaim.config import (
    API_ALLOWED_EXTENSIONS,
    API_CONTRACT_PATH,
    API_MAX_ATTACHMENT_BYTES,
    API_MAX_ATTACHMENTS,
    API_MAX_FORM_BYTES,
    API_POLICIES_PATH,
    API_REVIEW_MAX_CITATIONS,
    API_REVIEW_RATIONALE_MAX,
    API_REVIEW_RATIONALE_MIN,
    API_REVIEWER_PATTERN,
    API_RUNS_DIR,
)
from vericlaim.contracts import (
    Citation,
    CoverageDecision,
    ErrorState,
    EvidenceStore,
    Route,
    SpecialistError,
)
from vericlaim.contracts._base import ContractModel
from vericlaim.orchestrator import ClaimOutcome, StepTrace


class ApiSettings(ContractModel):
    runs_dir: Path = API_RUNS_DIR
    policies_path: Path = API_POLICIES_PATH
    contract_path: Path = API_CONTRACT_PATH
    max_attachment_bytes: int = Field(default=API_MAX_ATTACHMENT_BYTES, gt=0)
    max_attachments: int = Field(default=API_MAX_ATTACHMENTS, gt=0)
    max_form_bytes: int = Field(default=API_MAX_FORM_BYTES, gt=0)
    allowed_extensions: frozenset[str] = API_ALLOWED_EXTENSIONS

    @field_validator("allowed_extensions")
    @classmethod
    def _dotted_lowercase(cls, value: frozenset[str]) -> frozenset[str]:
        bad = sorted(e for e in value if not e.startswith(".") or e != e.lower() or len(e) < 2)
        if bad:
            raise ValueError(f"extensions must be lowercase and start with '.': {bad}")
        return value


class Health(ContractModel):
    status: Literal["ok"]
    version: str


class HumanReviewRequest(ContractModel):
    reviewer: str = Field(pattern=API_REVIEWER_PATTERN)
    decision: CoverageDecision
    # validate_default: the decision/amount rule must also run when the amount is omitted.
    eligible_amount_eur: float | None = Field(default=None, ge=0.0, validate_default=True)
    rationale: str = Field(min_length=API_REVIEW_RATIONALE_MIN, max_length=API_REVIEW_RATIONALE_MAX)
    citations: list[Citation] = Field(min_length=1, max_length=API_REVIEW_MAX_CITATIONS)

    @field_validator("eligible_amount_eur")
    @classmethod
    def _amount_matches_decision(cls, amount: float | None, info: ValidationInfo) -> float | None:
        # A field validator (not a model one) so that the error is located on this field.
        decision = info.data.get("decision")
        if amount is not None and not math.isfinite(amount):
            raise ValueError("eligible_amount_eur must be finite")
        if decision is CoverageDecision.COVERED and amount is None:
            raise ValueError("a covered review must state eligible_amount_eur")
        if decision is not None and decision is not CoverageDecision.COVERED and amount is not None:
            raise ValueError("eligible_amount_eur is only allowed for a covered review")
        return amount

    @field_validator("rationale")
    @classmethod
    def _rationale_not_blank(cls, value: str) -> str:
        if len(value.strip()) < API_REVIEW_RATIONALE_MIN:
            raise ValueError(f"rationale needs at least {API_REVIEW_RATIONALE_MIN} visible chars")
        return value

    @field_validator("citations")
    @classmethod
    def _no_duplicate_citation(cls, value: list[str]) -> list[str]:
        if len(set(value)) != len(value):
            raise ValueError("duplicate citation")
        return value


class HumanReview(HumanReviewRequest):
    review_id: str = Field(pattern=r"^rev-\d{3,}$")
    claim_id: str
    reviewed_at: datetime


class ClaimSummary(ContractModel):
    claim_id: str
    submitted_at: datetime
    decision: CoverageDecision
    route: Route
    fraud_risk: FraudRisk
    rule: str
    needs_human_review: bool
    human_reviews: int = Field(ge=0)


class ClaimDetail(ContractModel):
    claim_id: str
    submitted_at: datetime
    attachments: list[str]
    outcome: ClaimOutcome
    human_reviews: list[HumanReview]


class EvidenceView(ContractModel):
    claim_id: str
    store: EvidenceStore | None


class TraceView(ContractModel):
    claim_id: str
    trace: list[StepTrace]
    specialist_errors: list[SpecialistError]


class LetterView(ContractModel):
    claim_id: str
    letter: str


class ReviewQueueItem(ContractModel):
    claim_id: str
    submitted_at: datetime
    route: Route
    rule: str
    error_states: list[ErrorState]
    fraud_signals: list[str]
    fraud_risk: FraudRisk

    @field_validator("route")
    @classmethod
    def _never_automatic(cls, value: Route) -> Route:
        if value is Route.AUTOMATIC:
            raise ValueError("an automatic claim is never in the review queue")
        return value


class ApiError(ContractModel):
    error: str
    message: str
    error_state: ErrorState | None = None
    fields: list[str] = Field(default_factory=list)


__all__ = [
    "ApiError",
    "ApiSettings",
    "ClaimDetail",
    "ClaimSummary",
    "EvidenceView",
    "Health",
    "HumanReview",
    "HumanReviewRequest",
    "LetterView",
    "ReviewQueueItem",
    "TraceView",
]
