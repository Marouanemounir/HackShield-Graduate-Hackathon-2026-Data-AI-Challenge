"""Cross-modal consistency auditor (SPEC-06)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal

from vericlaim.contracts import ConsistencyReport, Evidence
from vericlaim.contracts._base import ContractModel

FindingSeverity = Literal["material", "minor"]


class Finding(ContractModel):
    code: str
    severity: FindingSeverity
    evidence_ids: list[str]
    message: str


def audit(evidences: Sequence[Evidence]) -> tuple[ConsistencyReport, list[Finding]]:
    raise NotImplementedError("T-06")


def format_issue(finding: Finding) -> str:
    raise NotImplementedError("T-06")


def parse_issue(issue: str) -> Finding:
    raise NotImplementedError("T-06")
