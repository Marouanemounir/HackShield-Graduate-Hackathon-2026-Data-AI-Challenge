"""Deterministic claim pipeline (SPEC-09)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Protocol

from vericlaim.agents.contract_rag import ContractIndex
from vericlaim.arbiter import Explainer, FraudRisk, decide
from vericlaim.config import SPECIALIST_RETRIES, SPECIALIST_TIMEOUT_S
from vericlaim.contracts import (
    ConsistencyReport,
    Decision,
    Evidence,
    EvidenceStore,
    FraudAssessment,
    Policy,
    Specialist,
    SpecialistError,
)
from vericlaim.contracts._base import ContractModel


class FraudScorer(Protocol):
    def score(
        self, evidences: Sequence[Evidence], consistency: ConsistencyReport
    ) -> FraudAssessment: ...


class NoFraudModel:
    """Default scorer until T-07 ships: no signal, score 0."""

    def score(
        self, evidences: Sequence[Evidence], consistency: ConsistencyReport
    ) -> FraudAssessment:
        return FraudAssessment(score=0.0)


class StepTrace(ContractModel):
    step: str
    status: str
    duration_ms: float
    attempts: int = 1
    detail: str = ""


class ClaimOutcome(ContractModel):
    claim_id: str
    decision: Decision
    fraud_risk: FraudRisk
    rule: str
    store: EvidenceStore | None
    letter: str
    trace: list[StepTrace]
    specialist_errors: list[SpecialistError]


class Pipeline:
    def __init__(
        self,
        contract_index: ContractIndex,
        specialists: Sequence[Specialist] | None = None,
        fraud_scorer: FraudScorer | None = None,
        explainer: Explainer | None = None,
        timeout_s: float = SPECIALIST_TIMEOUT_S,
        retries: int = SPECIALIST_RETRIES,
    ) -> None:
        raise NotImplementedError("T-09")

    async def process(
        self, raw: Mapping[str, Any], base_dir: Path, policies: Mapping[str, Policy]
    ) -> ClaimOutcome:
        raise NotImplementedError("T-09")

    async def process_dataset(self, dataset_dir: Path) -> list[ClaimOutcome]:
        raise NotImplementedError("T-09")


__all__ = [
    "ClaimOutcome",
    "FraudScorer",
    "NoFraudModel",
    "Pipeline",
    "StepTrace",
    "decide",
]
