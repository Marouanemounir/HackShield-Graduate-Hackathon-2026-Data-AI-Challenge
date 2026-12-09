"""Base class shared by every VeriClaim contract."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class ContractModel(BaseModel):
    """Immutable, strict-shape model: unknown fields are rejected, instances are frozen."""

    model_config = ConfigDict(extra="forbid", frozen=True)
