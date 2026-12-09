"""Shared VeriClaim contracts (SPEC-00). Any change requires an accepted ADR."""

from vericlaim.contracts.claim import (
    Attachment,
    AttachmentKind,
    Claim,
    Incident,
    Policy,
    kind_from_path,
)
from vericlaim.contracts.decision import (
    CITATION_PATTERN,
    Citation,
    CoverageDecision,
    Decision,
    ErrorState,
    Route,
)
from vericlaim.contracts.evidence import (
    EVIDENCE_ID_PATTERN,
    EVIDENCE_PREFIXES,
    ConsistencyReport,
    ConsistencyStatus,
    Evidence,
    EvidenceStore,
    FraudAssessment,
    FraudSignal,
    SourceType,
)
from vericlaim.contracts.specialist import (
    ClaimContext,
    Specialist,
    SpecialistError,
    SpecialistResult,
    SpecialistStatus,
)

__all__ = [
    "CITATION_PATTERN",
    "EVIDENCE_ID_PATTERN",
    "EVIDENCE_PREFIXES",
    "Attachment",
    "AttachmentKind",
    "Citation",
    "Claim",
    "ClaimContext",
    "ConsistencyReport",
    "ConsistencyStatus",
    "CoverageDecision",
    "Decision",
    "ErrorState",
    "Evidence",
    "EvidenceStore",
    "FraudAssessment",
    "FraudSignal",
    "Incident",
    "Policy",
    "Route",
    "SourceType",
    "Specialist",
    "SpecialistError",
    "SpecialistResult",
    "SpecialistStatus",
    "kind_from_path",
]
