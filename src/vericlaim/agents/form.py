"""Form and policy specialist (SPEC-02). Stub: implemented in GREEN."""

from __future__ import annotations

from vericlaim.contracts import ClaimContext, SpecialistResult


class FormSpecialist:
    name = "form"

    async def run(self, ctx: ClaimContext) -> SpecialistResult:
        raise NotImplementedError("T-02")
