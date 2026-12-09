"""Three-level citation validator (SPEC-08)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal

from vericlaim.contracts import EvidenceStore
from vericlaim.contracts._base import ContractModel


class CitationIssue(ContractModel):
    citation: str
    level: Literal[1, 2, 3]
    reason: str


def validate_citations(citations: Sequence[str], store: EvidenceStore) -> list[CitationIssue]:
    raise NotImplementedError("T-08")
