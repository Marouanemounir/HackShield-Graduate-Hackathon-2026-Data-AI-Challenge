"""Blind rule-based arbiter (SPEC-08)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal, Protocol

from vericlaim.arbiter.citations import CitationIssue, validate_citations
from vericlaim.contracts import Decision, ErrorState, EvidenceStore
from vericlaim.contracts._base import ContractModel

FraudRisk = Literal["low", "medium", "high", "unknown"]


class Explainer(Protocol):
    def explain(self, draft: Decision, store: EvidenceStore) -> tuple[str, list[str]]: ...


class ArbiterResult(ContractModel):
    decision: Decision
    fraud_risk: FraudRisk
    rule: str
    explainer_attempts: int
    rejected_citations: list[CitationIssue]


def decide(
    store: EvidenceStore,
    upstream_errors: Sequence[ErrorState] = (),
    explainer: Explainer | None = None,
) -> ArbiterResult:
    raise NotImplementedError("T-08")


__all__ = [
    "ArbiterResult",
    "CitationIssue",
    "Explainer",
    "FraudRisk",
    "decide",
    "validate_citations",
]
