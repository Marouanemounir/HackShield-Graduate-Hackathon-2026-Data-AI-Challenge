"""Customer letter rendered from a template (SPEC-08)."""

from __future__ import annotations

from vericlaim.arbiter import ArbiterResult
from vericlaim.contracts import EvidenceStore


def render_letter(result: ArbiterResult, store: EvidenceStore) -> str:
    raise NotImplementedError("T-08")
