"""Document specialist (SPEC-03)."""

from __future__ import annotations

from vericlaim.contracts import ClaimContext, SpecialistResult


class DocumentSpecialist:
    name = "document"

    async def run(self, ctx: ClaimContext) -> SpecialistResult:
        raise NotImplementedError("T-03: document extraction is not implemented")
