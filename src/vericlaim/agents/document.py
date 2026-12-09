"""Extract and cite repair-estimate fields from text and PDF attachments (SPEC-03)."""

from __future__ import annotations

import asyncio
import json
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from math import isfinite
from pathlib import Path
from time import perf_counter
from unicodedata import category, normalize

from pypdf import PdfReader

from vericlaim.config import (
    DOCUMENT_FIELD_CONFIDENCE,
    INJECTION_PATTERNS,
    REPAIR_DOCUMENT_KINDS,
)
from vericlaim.contracts import (
    Attachment,
    ClaimContext,
    ErrorState,
    Evidence,
    SourceType,
    SpecialistError,
    SpecialistResult,
    SpecialistStatus,
)

_LOGGER = logging.getLogger(__name__)
_INJECTION = tuple(re.compile(pattern) for pattern in INJECTION_PATTERNS)
_LINE_BREAK = re.compile(r"\r\n|\r|\n")
_AMOUNT = re.compile(
    r"(?P<value>\+?(?:[0-9]{1,3}(?: [0-9]{3})+|[0-9]+)(?:[.,][0-9]{1,2})?) *(?:EUR|€)",
    re.IGNORECASE,
)

type _Value = str | Decimal
type _LocatedLine = tuple[str, str]


class DocumentSpecialist:
    name = "document"

    async def run(self, ctx: ClaimContext) -> SpecialistResult:
        started = perf_counter()
        documents = [
            piece for piece in ctx.claim.attachments if piece.kind in REPAIR_DOCUMENT_KINDS
        ]
        if not documents:
            evidences: list[Evidence] = []
            errors = [
                SpecialistError(
                    state=ErrorState.INVALID_INPUT,
                    source_ref="claim#/attachments",
                    message="Aucune pièce de devis texte ou PDF.",
                )
            ]
            status = SpecialistStatus.INVALID_INPUT
        else:
            evidences, errors = await asyncio.to_thread(_extract_documents, ctx.base_dir, documents)
            status = SpecialistStatus.EXTRACTION_FAILED if errors else SpecialistStatus.OK

        result = SpecialistResult(
            agent=self.name,
            status=status,
            evidences=evidences,
            errors=errors,
            duration_ms=(perf_counter() - started) * 1000,
        )
        _LOGGER.info(
            "%s",
            json.dumps(
                {
                    "claim_id": ctx.claim.claim_id,
                    "step": self.name,
                    "duration_ms": result.duration_ms,
                    "status": result.status,
                }
            ),
        )
        return result


def _parse_amount(text: str) -> Decimal | None:
    match = _AMOUNT.fullmatch(" ".join(text.split()))
    if match is None:
        return None
    value = Decimal(match["value"].replace(" ", "").replace(",", "."))
    return value if isfinite(float(value)) else None


def _parse_date(text: str) -> str | None:
    try:
        if "/" in text:
            return datetime.strptime(text, "%d/%m/%Y").date().isoformat()
        return date.fromisoformat(text).isoformat()
    except ValueError:
        return None


def _parse_text(text: str) -> str | None:
    return text or None


@dataclass(frozen=True)
class _Field:
    key: str
    suffix: str
    labels: tuple[str, ...]
    parse: Callable[[str], _Value | None]
    claim_template: str


_FIELDS = (
    _Field(
        "amount_eur",
        "amount",
        ("montant total ttc", "montant ttc", "total ttc"),
        _parse_amount,
        "Le devis indique un montant total TTC de {value:f} EUR.",
    ),
    _Field(
        "estimate_date",
        "date",
        ("date du devis",),
        _parse_date,
        "Le devis est daté du {value}.",
    ),
    _Field(
        "zone",
        "zone",
        ("zone", "zone réparée", "zone de réparation"),
        _parse_text,
        "La zone réparée indiquée dans le devis est « {value} ».",
    ),
    _Field(
        "reference",
        "reference",
        ("référence", "reference", "référence du devis", "reference du devis"),
        _parse_text,
        "La référence du devis est « {value} ».",
    ),
)
_FIELDS_BY_LABEL = {label: field for field in _FIELDS for label in field.labels}


def _read_lines(base_dir: Path, attachment: Attachment) -> list[_LocatedLine]:
    path = base_dir / attachment.path
    if attachment.kind == "text":
        with path.open(encoding="utf-8-sig", newline="") as handle:
            lines = _LINE_BREAK.split(handle.read())
        return [
            (f"{attachment.path}#L{number}", line) for number, line in enumerate(lines, start=1)
        ]
    with path.open("rb") as handle:
        return [
            (f"{attachment.path}#page={number}", line)
            for number, page in enumerate(PdfReader(handle, strict=True).pages, start=1)
            for line in _LINE_BREAK.split(page.extract_text())
        ]


def _extract_documents(
    base_dir: Path, documents: list[Attachment]
) -> tuple[list[Evidence], list[SpecialistError]]:
    evidences: list[Evidence] = []
    errors: list[SpecialistError] = []
    for rank, attachment in enumerate(documents, start=1):
        try:
            lines = _read_lines(base_dir, attachment)
        except Exception:
            # Isolate failures from file reads and the PDF parser without echoing raw content.
            errors.append(_extraction_error(attachment.path, "Impossible de lire ce devis."))
            continue
        if not any(line.strip() for _, line in lines):
            errors.append(
                _extraction_error(attachment.path, "Aucun texte exploitable dans ce devis.")
            )
            continue

        prefix = "ev-pdf-estimate" if rank == 1 else f"ev-pdf-estimate-{rank}"
        found, reported = _extract_fields(lines, attachment.path, prefix)
        evidences.extend(found)
        errors.extend(reported)
    return evidences, errors


def _extract_fields(
    lines: list[_LocatedLine], path: str, prefix: str
) -> tuple[list[Evidence], list[SpecialistError]]:
    # Retain the first citation for equal values. None marks an invalid or conflicting field.
    candidates: dict[str, tuple[_Value, str] | None] = {}
    errors: list[SpecialistError] = []
    for source_ref, line in lines:
        # Normalize only the copy used for detection, keeping cited field values intact.
        detection_line = "".join(char for char in normalize("NFKC", line) if category(char) != "Cf")
        if any(pattern.search(detection_line) for pattern in _INJECTION):
            errors.append(
                SpecialistError(
                    state=ErrorState.NEEDS_HUMAN_REVIEW,
                    source_ref=source_ref,
                    message="prompt_injection: instruction détectée dans le devis.",
                )
            )
            continue

        label, separator, raw = line.partition(":")
        field = _FIELDS_BY_LABEL.get(" ".join(label.casefold().split()))
        if field is not None and separator:
            value = field.parse(raw.strip())
            candidate = (value, source_ref) if value is not None else None
            first = candidates.setdefault(field.key, candidate)
            if first is not None and first[0] != value:
                candidates[field.key] = None

    evidences: list[Evidence] = []
    unresolved: list[str] = []
    for field in _FIELDS:
        candidate = candidates.get(field.key)
        if candidate is None:
            unresolved.append(field.key)
            continue
        value, source_ref = candidate
        evidences.append(
            Evidence(
                evidence_id=f"{prefix}-{field.suffix}",
                source_type=SourceType.PDF,
                source_ref=source_ref,
                claim=field.claim_template.format(value=value),
                confidence=DOCUMENT_FIELD_CONFIDENCE,
                attributes={field.key: float(value) if isinstance(value, Decimal) else value},
            )
        )
    if unresolved:
        errors.append(
            _extraction_error(
                path, f"Champs du devis absents, invalides ou ambigus : {', '.join(unresolved)}."
            )
        )
    return evidences, errors


def _extraction_error(path: str, message: str) -> SpecialistError:
    return SpecialistError(state=ErrorState.EXTRACTION_FAILED, source_ref=path, message=message)
