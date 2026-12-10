"""On-disk storage of submitted claims and attachment-name sanitising (SPEC-11 §3.6, §3.7)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from vericlaim.config import API_MAX_FILENAME_LENGTH
from vericlaim.contracts._base import ContractModel


class RunMeta(ContractModel):
    """``meta.json``: written last, it marks a complete submission."""

    claim_id: str
    submitted_at: datetime
    attachments: list[str]


def sanitize_filename(raw: str, max_length: int = API_MAX_FILENAME_LENGTH) -> str | None:
    """Safe stored name for an uploaded file, or ``None`` when nothing usable is left."""
    raise NotImplementedError("T-11: attachment name sanitising is not implemented")


def unique_names(names: Sequence[str], max_length: int = API_MAX_FILENAME_LENGTH) -> list[str]:
    """Suffix case-insensitive duplicates with ``-2``, ``-3``… before the extension."""
    raise NotImplementedError("T-11: attachment name de-duplication is not implemented")


__all__ = ["RunMeta", "sanitize_filename", "unique_names"]
