"""Ingestion and validation of a raw claim (SPEC-01). Stub: RED phase, behaviour in GREEN."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal

from vericlaim.contracts import (
    AttachmentKind,
    ClaimContext,
    Policy,
    SpecialistError,
)
from vericlaim.contracts._base import ContractModel

__all__ = [
    "AttachmentCheck",
    "IngestResult",
    "ingest_claim",
    "ingest_dataset",
    "load_policies",
]


class AttachmentCheck(ContractModel):
    path: str
    kind: AttachmentKind
    status: Literal["ok", "missing", "empty", "unsupported", "outside_root"]


class IngestResult(ContractModel):
    claim_id: str | None
    context: ClaimContext | None
    attachments: list[AttachmentCheck]
    missing_documents: list[Literal["damage_image", "repair_document"]]
    errors: list[SpecialistError]
    warnings: list[str]

    @property
    def usable(self) -> bool:
        return self.context is not None


def ingest_claim(
    raw: Mapping[str, Any],
    base_dir: Path,
    policies: Mapping[str, Policy] | None = None,
    allowed_root: Path | None = None,
) -> IngestResult:
    raise NotImplementedError("T-01")


def load_policies(path: Path) -> dict[str, Policy]:
    raise NotImplementedError("T-01")


def ingest_dataset(dataset_dir: Path) -> list[IngestResult]:
    raise NotImplementedError("T-01")
