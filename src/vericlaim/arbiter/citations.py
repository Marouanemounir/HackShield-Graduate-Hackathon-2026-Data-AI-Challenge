"""Three-level citation validator (SPEC-08).

Level 1: format (``CITATION_PATTERN``). Level 2: an ``ev-*`` id exists in the store.
Level 3: a clause ``C-xx`` exists, i.e. the store holds its ``ev-contract-c-xx`` evidence.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Literal

from vericlaim.contracts import EvidenceStore
from vericlaim.contracts._base import ContractModel
from vericlaim.contracts.decision import CITATION_PATTERN


class CitationIssue(ContractModel):
    citation: str
    level: Literal[1, 2, 3]
    reason: str


def clause_evidence_id(clause_id: str) -> str:
    return f"ev-contract-{clause_id.lower()}"


def validate_citations(citations: Sequence[str], store: EvidenceStore) -> list[CitationIssue]:
    ids = store.ids()
    issues: list[CitationIssue] = []
    for citation in citations:
        if not isinstance(citation, str) or not re.fullmatch(CITATION_PATTERN, citation):
            issues.append(
                CitationIssue(citation=str(citation), level=1, reason="format de citation invalide")
            )
        elif citation.startswith("ev-") and citation not in ids:
            issues.append(
                CitationIssue(
                    citation=citation, level=2, reason="preuve absente de l'EvidenceStore"
                )
            )
        elif citation.startswith("C-") and clause_evidence_id(citation) not in ids:
            issues.append(
                CitationIssue(
                    citation=citation, level=3, reason="clause absente de l'EvidenceStore"
                )
            )
    return issues
