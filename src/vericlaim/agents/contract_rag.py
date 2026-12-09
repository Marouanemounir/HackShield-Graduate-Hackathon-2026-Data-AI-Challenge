"""SPEC-05 contract RAG: RED stub. Every body raises NotImplementedError until GREEN."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Literal, Protocol

from vericlaim.contracts._base import ContractModel
from vericlaim.contracts.specialist import ClaimContext, SpecialistResult


class Clause(ContractModel):
    clause_id: str
    title: str
    text: str
    polarity: Literal["inclusion", "exclusion", "procedure"]


class ScoredClause(ContractModel):
    clause: Clause
    score: float
    rank: int


class Encoder(Protocol):
    def encode(self, texts: Sequence[str]) -> list[list[float]]: ...


class ContractIndex:
    clauses: tuple[Clause, ...]
    retrieval_mode: Literal["hybrid", "bm25"]

    def __init__(
        self,
        clauses: Sequence[Clause] = (),
        encoder: Encoder | None = None,
        source_name: str = "",
    ) -> None:
        raise NotImplementedError("T-05")

    @classmethod
    def from_markdown(cls, path: Path, encoder: Encoder | None = None) -> ContractIndex:
        raise NotImplementedError("T-05")

    def get(self, clause_id: str) -> Clause | None:
        raise NotImplementedError("T-05")

    def search(
        self, query: str, k: int = 3, seek_exclusions: bool | None = None
    ) -> list[ScoredClause]:
        raise NotImplementedError("T-05")


class ContractSpecialist:
    name = "contract"

    def __init__(self, index: ContractIndex, k: int = 2) -> None:
        raise NotImplementedError("T-05")

    async def run(self, ctx: ClaimContext) -> SpecialistResult:
        raise NotImplementedError("T-05")
