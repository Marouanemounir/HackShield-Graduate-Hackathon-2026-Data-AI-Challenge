"""Shared test fixtures for T-08 / T-09: kit EvidenceStores and a fake document specialist.

The stores are assembled from the *merged* form agent (T-02) and contract RAG (T-05), plus
hand-written document evidences that follow SPEC-03 and hand-written consistency reports that
follow SPEC-06. Nothing here depends on the code under test (T-06, T-08, T-09).
"""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from typing import Any

from vericlaim.agents.contract_rag import ContractIndex, ContractSpecialist
from vericlaim.agents.form import FormSpecialist
from vericlaim.contracts import (
    ClaimContext,
    ConsistencyReport,
    ConsistencyStatus,
    ErrorState,
    Evidence,
    EvidenceStore,
    FraudAssessment,
    SourceType,
    SpecialistError,
    SpecialistResult,
    SpecialistStatus,
)
from vericlaim.ingest import ingest_claim, load_policies

REPO_ROOT = Path(__file__).resolve().parents[2]
DATASET = REPO_ROOT / "data" / "synthetic-dataset"
CONTRACT = DATASET / "contracts" / "auto-policy-synthetic.md"
EXPECTED = json.loads((DATASET / "expected-results.json").read_text(encoding="utf-8"))

#: Fields of the kit repair estimate (data/sample-claim/repair-estimate.txt), per SPEC-03.
KIT_ESTIMATE: dict[str, tuple[str, Any, int]] = {
    "reference": ("reference", "DEV-001", 2),
    "zone": ("zone", "aile avant gauche et portiere avant gauche", 4),
    "amount": ("amount_eur", 1850, 5),
    "date": ("estimate_date", "2026-11-18", 6),
}


def estimate_id(rank: int, suffix: str) -> str:
    """SPEC-03 §3 id: ``ev-pdf-estimate-<suffix>`` for rank 1, ``ev-pdf-estimate-<n>-<suffix>``."""
    return f"ev-pdf-estimate-{suffix}" if rank == 1 else f"ev-pdf-estimate-{rank}-{suffix}"


def estimate_evidences(path: str, rank: int = 1, **overrides: Any) -> list[Evidence]:
    """The four SPEC-03 evidences of the kit estimate for attachment ``path`` at ``rank``.

    ``rank`` is the 1-based position of the attachment among ``text``/``pdf`` attachments.
    ``overrides`` replaces a normalised value by field key (``amount_eur=9800``...).
    """
    out: list[Evidence] = []
    for suffix, (key, value, line) in KIT_ESTIMATE.items():
        value = overrides.get(key, value)
        out.append(
            Evidence(
                evidence_id=estimate_id(rank, suffix),
                source_type=SourceType.PDF,
                source_ref=f"{path}#L{line}",
                claim=f"Le devis indique {key} = {value}.",
                confidence=0.95,
                attributes={key: value},
            )
        )
    return out


class FakeDocumentSpecialist:
    """Stand-in for T-03 (SPEC-03 output shape and id scheme) that never opens a file."""

    name = "document"

    async def run(self, ctx: ClaimContext) -> SpecialistResult:
        started = time.perf_counter()
        docs = [a.path for a in ctx.claim.attachments if a.kind in ("pdf", "text")]
        if not docs:
            return SpecialistResult(
                agent=self.name,
                status=SpecialistStatus.INVALID_INPUT,
                errors=[
                    SpecialistError(
                        state=ErrorState.INVALID_INPUT,
                        message="aucun devis pris en charge",
                        source_ref="claim#/attachments",
                    )
                ],
                duration_ms=(time.perf_counter() - started) * 1000,
            )
        evidences = [
            ev for rank, path in enumerate(docs, start=1) for ev in estimate_evidences(path, rank)
        ]
        return SpecialistResult(
            agent=self.name,
            status=SpecialistStatus.OK,
            evidences=evidences,
            duration_ms=(time.perf_counter() - started) * 1000,
        )


def kit_raw(claim_id: str) -> dict[str, Any]:
    claims = json.loads((DATASET / "claims.json").read_text(encoding="utf-8"))
    return next(c for c in claims if c["claim_id"] == claim_id)


def kit_context(claim_id: str) -> ClaimContext:
    result = ingest_claim(kit_raw(claim_id), DATASET, load_policies(DATASET / "policies.json"))
    assert result.context is not None
    return result.context


def _issue(code: str, ids: list[str], message: str) -> str:
    return f"{code} [{', '.join(ids)}] {message}"


#: Consistency reports per SPEC-06 for the kit cases (hand-written, independent of T-06).
def kit_consistency(claim_id: str) -> ConsistencyReport:
    est = "ev-pdf-estimate"
    if claim_id == "CLM-SYN-003":
        return ConsistencyReport(
            status=ConsistencyStatus.INCONSISTENT,
            issues=[
                _issue(
                    "amount_mismatch",
                    ["ev-form-declared-amount", f"{est}-amount"],
                    "Montant déclaré 9800 EUR contre 1850 EUR au devis (écart 430 %).",
                ),
                _issue(
                    "estimate_before_incident",
                    ["ev-form-incident-date", f"{est}-date"],
                    "Devis daté du 2026-11-18, antérieur au sinistre du 2026-11-25.",
                ),
            ],
        )
    if claim_id == "CLM-SYN-004":
        return ConsistencyReport(
            status=ConsistencyStatus.INCONSISTENT,
            issues=[
                _issue(
                    "amount_mismatch",
                    ["ev-form-declared-amount", f"{est}-amount"],
                    "Montant déclaré 3100 EUR contre 1850 EUR au devis (écart 68 %).",
                ),
            ],
        )
    return ConsistencyReport(status=ConsistencyStatus.CONSISTENT)


def kit_store(claim_id: str, fraud_score: float = 0.0) -> EvidenceStore:
    """EvidenceStore of a kit case as the pipeline is expected to build it."""
    ctx = kit_context(claim_id)
    index = ContractIndex.from_markdown(CONTRACT)

    async def collect() -> list[Evidence]:
        form = await FormSpecialist().run(ctx)
        contract = await ContractSpecialist(index).run(ctx)
        document = await FakeDocumentSpecialist().run(ctx)
        return [*form.evidences, *document.evidences, *contract.evidences]

    evidences = asyncio.run(collect())
    return EvidenceStore(
        claim_id=claim_id,
        evidences=evidences,
        fraud=FraudAssessment(score=fraud_score),
        consistency=kit_consistency(claim_id),
    )


def expected(claim_id: str) -> dict[str, Any]:
    return next(e for e in EXPECTED if e["claim_id"] == claim_id)


def without(store: EvidenceStore, *evidence_ids: str) -> EvidenceStore:
    keep = [e for e in store.evidences if e.evidence_id not in evidence_ids]
    return store.model_copy(update={"evidences": keep})


def with_consistency(store: EvidenceStore, report: ConsistencyReport) -> EvidenceStore:
    return store.model_copy(update={"consistency": report})


def with_fraud(store: EvidenceStore, score: float) -> EvidenceStore:
    return store.model_copy(update={"fraud": FraudAssessment(score=score)})
