"""Canonical claim and policy contracts (normalisation of raw formats happens in ingest, T-01)."""

from __future__ import annotations

from datetime import date, datetime
from pathlib import PurePosixPath
from typing import Any, Literal

from pydantic import Field, model_validator

from vericlaim.contracts._base import ContractModel

AttachmentKind = Literal["image", "pdf", "text", "audio", "unknown"]

_KIND_BY_SUFFIX: dict[str, AttachmentKind] = {
    ".svg": "image",
    ".png": "image",
    ".jpg": "image",
    ".jpeg": "image",
    ".webp": "image",
    ".pdf": "pdf",
    ".txt": "text",
    ".md": "text",
    ".wav": "audio",
    ".mp3": "audio",
    ".m4a": "audio",
}


def kind_from_path(path: str) -> AttachmentKind:
    """Infer the attachment kind from its file extension (case-insensitive)."""
    return _KIND_BY_SUFFIX.get(PurePosixPath(path).suffix.lower(), "unknown")


class Attachment(ContractModel):
    path: str = Field(min_length=1)
    kind: AttachmentKind

    @model_validator(mode="before")
    @classmethod
    def _from_plain_path(cls, value: Any) -> Any:
        if isinstance(value, str):
            return {"path": value, "kind": kind_from_path(value)}
        return value


class Incident(ContractModel):
    date: date
    type: str = Field(min_length=1)
    description: str
    location: str | None = None


class Claim(ContractModel):
    claim_id: str = Field(min_length=1)
    policy_id: str = Field(min_length=1)
    incident: Incident
    estimated_amount_eur: float = Field(ge=0.0)
    attachments: list[Attachment] = Field(default_factory=list)
    reported_by: str | None = None
    declared_at: datetime | None = None


class Policy(ContractModel):
    policy_id: str = Field(min_length=1)
    product: str
    effective_from: date
    effective_to: date
    coverage: list[str]
    deductible_eur: float = Field(ge=0.0)

    @model_validator(mode="after")
    def _period_is_ordered(self) -> Policy:
        if self.effective_to < self.effective_from:
            raise ValueError("effective_to must not precede effective_from")
        return self
