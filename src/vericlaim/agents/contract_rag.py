"""Contract reasoner (SPEC-05): clause-aware hybrid retrieval with exact-text citations.

BM25 is always available; a dense encoder is optional and fused with Reciprocal Rank
Fusion. Clause text is data, never instructions: it is copied verbatim into evidences.
"""

from __future__ import annotations

import logging
import math
import re
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Literal, Protocol

from pydantic import Field
from rank_bm25 import BM25Okapi

from vericlaim.config import (
    CONTRACT_SEARCH_K,
    CONTRACT_TOP_K_PER_QUERY,
    INCIDENT_COVERAGE,
    NEGATION_TERMS,
    RRF_K,
    STOP_WORDS,
)
from vericlaim.contracts import (
    ClaimContext,
    ErrorState,
    Evidence,
    SourceType,
    SpecialistError,
    SpecialistResult,
    SpecialistStatus,
)
from vericlaim.contracts._base import ContractModel

logger = logging.getLogger(__name__)

Polarity = Literal["inclusion", "exclusion", "procedure"]
RetrievalMode = Literal["hybrid", "bm25"]

# Matched against one line (without its line ending) at a time.
_CLAUSE_HEADER = re.compile(r"## Clause (C-\d{2})[ \t]*-[ \t]*(.+?)[ \t]*")
_FENCE_OPEN = re.compile(r" {0,3}(`{3,}|~{3,})")
_FENCE_CLOSE = re.compile(r" {0,3}(`{3,}|~{3,})[ \t]*")  # CommonMark: nothing after it
# One source line: content then LF, CRLF or a lone CR (CommonMark line endings).
_LINE = re.compile(r"([^\r\n]*)(\r\n|\r|\n|$)")
_TOKEN = re.compile(r"[a-z0-9]+")

#: Fixed queries issued for every claim, after the incident query (SPEC-05 §3).
STANDARD_QUERIES: tuple[str, ...] = (
    "deductible subtracted from eligible repair amount",
    "missing evidence description damage human review",
    "contradictions date estimate fraud review",
)


class Clause(ContractModel):
    clause_id: str = Field(pattern=r"^C-\d{2}$")
    title: str = Field(min_length=1)
    text: str = Field(min_length=1)
    polarity: Polarity


class ScoredClause(ContractModel):
    clause: Clause
    score: float
    rank: int = Field(ge=1)


class Encoder(Protocol):
    def encode(self, texts: Sequence[str]) -> list[list[float]]: ...


def classify_polarity(text: str) -> Polarity:
    low = text.lower()
    if "excluded" in low or "not covered" in low:
        return "exclusion"
    if "is covered" in low or "are covered" in low:
        return "inclusion"
    return "procedure"


def tokenize(text: str) -> list[str]:
    return [t for t in _TOKEN.findall(text.lower()) if t not in STOP_WORDS]


def _clause_headers(markdown: str) -> list[tuple[int, int, str, str]]:
    """(line start, body start, clause id, title) of each heading outside code blocks."""
    headers: list[tuple[int, int, str, str]] = []
    fence: str | None = None  # opening marker of the current fenced block
    for line in _LINE.finditer(markdown):
        if line.start() == len(markdown) and not line.group(0):
            break
        content = line.group(1)
        if fence is not None:
            close = _FENCE_CLOSE.fullmatch(content)
            if close and close.group(1)[0] == fence[0] and len(close.group(1)) >= len(fence):
                fence = None
            continue
        opening = _FENCE_OPEN.match(content)
        if opening:
            fence = opening.group(1)
            continue
        header = _CLAUSE_HEADER.fullmatch(content)
        if header:
            headers.append((line.start(), line.end(), header.group(1), header.group(2)))
    return headers


def parse_clauses(markdown: str) -> tuple[Clause, ...]:
    """Split on ``## Clause C-xx - title`` headings, ignoring look-alikes in code blocks.

    Line endings (LF, CRLF, CR) are kept as in the source; only the leading and trailing
    whitespace of each clause body is stripped.
    """
    headers = _clause_headers(markdown)
    clauses: list[Clause] = []
    for i, (_, body_start, clause_id, title) in enumerate(headers):
        end = headers[i + 1][0] if i + 1 < len(headers) else len(markdown)
        text = markdown[body_start:end].strip()
        clauses.append(
            Clause(
                clause_id=clause_id,
                title=title,
                text=text,
                polarity=classify_polarity(text),
            )
        )
    return tuple(clauses)


def _cosine(a: Sequence[float], b: Sequence[float]) -> float:
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(x * x for x in b))
    if na == 0 or nb == 0:
        return 0.0
    return sum(x * y for x, y in zip(a, b, strict=True)) / (na * nb)


class ContractIndex:
    """Clause index with BM25 + optional dense retrieval fused by RRF."""

    def __init__(
        self,
        clauses: Sequence[Clause] = (),
        encoder: Encoder | None = None,
        source_name: str = "contract.md",
    ) -> None:
        self.clauses: tuple[Clause, ...] = tuple(clauses)
        ids = [c.clause_id for c in self.clauses]
        if len(ids) != len(set(ids)):
            dup = sorted({i for i in ids if ids.count(i) > 1})
            raise ValueError(f"ambiguous contract: repeated clause id(s) {dup}")
        self.source_name = source_name
        self._docs = [tokenize(f"{c.title} {c.text}") for c in self.clauses]
        self._bm25 = BM25Okapi(self._docs) if self._docs else None
        self._encoder: Encoder | None = None
        self._clause_vectors: list[list[float]] = []
        self.retrieval_mode: RetrievalMode = "bm25"
        if encoder is not None and self.clauses:
            try:
                self._clause_vectors = encoder.encode([f"{c.title} {c.text}" for c in self.clauses])
                self._encoder = encoder
                self.retrieval_mode = "hybrid"
            except Exception:
                logger.warning("dense encoder unavailable, falling back to BM25", exc_info=True)

    @classmethod
    def from_markdown(cls, path: Path, encoder: Encoder | None = None) -> ContractIndex:
        if not path.is_file():
            raise ValueError(f"contract file not found: {path}")
        # Decode bytes ourselves: read_text() would normalise CRLF and alter cited text.
        clauses = parse_clauses(path.read_bytes().decode("utf-8"))
        if not clauses:
            raise ValueError(f"no '## Clause C-xx' section found in {path}")
        return cls(clauses, encoder=encoder, source_name=path.name)

    def get(self, clause_id: str) -> Clause | None:
        return next((c for c in self.clauses if c.clause_id == clause_id), None)

    def _ranking(self, scores: Sequence[float], demote: bool) -> list[int]:
        order = sorted(range(len(self.clauses)), key=lambda i: (-scores[i], i))
        if demote:
            order = [i for i in order if self.clauses[i].polarity != "exclusion"] + [
                i for i in order if self.clauses[i].polarity == "exclusion"
            ]
        return order

    def search(
        self, query: str, k: int = CONTRACT_SEARCH_K, seek_exclusions: bool | None = None
    ) -> list[ScoredClause]:
        """Rank every clause and return the top ``k``.

        Exclusion clauses are demoted unless the search targets exclusions: explicitly via
        ``seek_exclusions`` or, when it is ``None``, implicitly by a negation term.
        """
        if not self.clauses or self._bm25 is None:
            return []
        if seek_exclusions is None:
            seek_exclusions = bool(set(_TOKEN.findall(query.lower())) & NEGATION_TERMS)
        demote = not seek_exclusions
        rankings = [self._ranking(list(self._bm25.get_scores(tokenize(query))), demote)]
        if self._encoder is not None:
            try:
                qv = self._encoder.encode([query])[0]
                dense = [_cosine(qv, v) for v in self._clause_vectors]
                rankings.append(self._ranking(dense, demote))
            except Exception:
                # SPEC-05 §6: a failing query encoder disables dense retrieval for good.
                logger.warning("dense query encoding failed, switching to BM25", exc_info=True)
                self._encoder = None
                self._clause_vectors = []
                self.retrieval_mode = "bm25"
        fused = [0.0] * len(self.clauses)
        for ranking in rankings:
            for pos, idx in enumerate(ranking, start=1):
                fused[idx] += 1.0 / (RRF_K + pos)
        order = sorted(range(len(self.clauses)), key=lambda i: (-fused[i], i))[:k]
        return [
            ScoredClause(clause=self.clauses[i], score=fused[i], rank=r)
            for r, i in enumerate(order, start=1)
        ]


class ContractSpecialist:
    """Implements :class:`vericlaim.contracts.Specialist` for the contract modality."""

    name = "contract"

    def __init__(self, index: ContractIndex, k: int = CONTRACT_TOP_K_PER_QUERY) -> None:
        self.index = index
        self.k = k

    def queries(self, ctx: ClaimContext) -> tuple[str, ...]:
        incident = ctx.claim.incident
        return (f"{incident.type} {incident.description}", *STANDARD_QUERIES)

    def _retrieve(self, ctx: ClaimContext) -> dict[str, tuple[int, list[int]]]:
        """Best rank and query indices of every clause retrieved for ``ctx``."""
        # q1 targets exclusions when the incident type has no matching coverage (SPEC-05 §3).
        uncovered_type = INCIDENT_COVERAGE.get(ctx.claim.incident.type) is None
        best: dict[str, tuple[int, list[int]]] = {}
        for qi, query in enumerate(self.queries(ctx)):
            seek = True if (qi == 0 and uncovered_type) else None
            for hit in self.index.search(query, k=self.k, seek_exclusions=seek):
                cid = hit.clause.clause_id
                rank, qs = best.get(cid, (hit.rank, []))
                best[cid] = (min(rank, hit.rank), [*qs, qi])
        return best

    async def run(self, ctx: ClaimContext) -> SpecialistResult:
        started = time.perf_counter()
        if not self.index.clauses:
            return SpecialistResult(
                agent=self.name,
                status=SpecialistStatus.EXTRACTION_FAILED,
                errors=[
                    SpecialistError(
                        state=ErrorState.EXTRACTION_FAILED,
                        message="Aucune clause contractuelle indexée : contrat absent ou vide.",
                        source_ref=self.index.source_name,
                    )
                ],
                duration_ms=(time.perf_counter() - started) * 1000,
            )
        mode_before = self.index.retrieval_mode
        best = self._retrieve(ctx)
        if self.index.retrieval_mode != mode_before:
            # The encoder failed mid-claim: redo every query in BM25 so that the ranks and
            # the declared retrieval_mode describe one and the same computation.
            best = self._retrieve(ctx)
        evidences = []
        for cid in sorted(best):
            clause = self.index.get(cid)
            assert clause is not None
            rank, qs = best[cid]
            evidences.append(
                Evidence(
                    evidence_id=f"ev-contract-{cid.lower()}",
                    source_type=SourceType.CONTRACT,
                    source_ref=f"{self.index.source_name}#{cid}",
                    claim=f"Clause {cid} ({clause.title}) : {clause.text}",
                    confidence=1.0,
                    attributes={
                        "clause_id": cid,
                        "title": clause.title,
                        "text": clause.text,
                        "polarity": clause.polarity,
                        "best_rank": rank,
                        "queries": sorted(set(qs)),
                        "retrieval_mode": self.index.retrieval_mode,
                    },
                )
            )
        return SpecialistResult(
            agent=self.name,
            status=SpecialistStatus.OK,
            evidences=evidences,
            duration_ms=(time.perf_counter() - started) * 1000,
        )
