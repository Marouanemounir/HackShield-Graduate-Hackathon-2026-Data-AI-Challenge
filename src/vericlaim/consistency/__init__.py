"""Cross-modal consistency auditor (SPEC-06).

A pure function over published evidences: it never opens a file. Findings are *signals*
that route a claim to review (clause C-04); they are never presented as proof of fraud.
"""

from __future__ import annotations

import math
import re
import unicodedata
from collections.abc import Iterator, Sequence
from datetime import date
from decimal import MAX_EMAX, MAX_PREC, MIN_EMIN, Context, Decimal
from fractions import Fraction
from typing import Literal, cast

from vericlaim.config import (
    AMOUNT_MATERIAL_GAP,
    AMOUNT_MINOR_GAP,
    CONSISTENCY_SEVERITY,
    IMAGE_DAMAGE_SEVERITIES,
    ZONE_MIN_WORD_LENGTH,
)
from vericlaim.contracts import ConsistencyReport, ConsistencyStatus, Evidence, SourceType
from vericlaim.contracts._base import ContractModel

FindingSeverity = Literal["material", "minor"]

_ISSUE = re.compile(r"^([a-z_]+) \[(ev-[a-z0-9-]+(?:, ev-[a-z0-9-]+)*)\] (.+)$", re.DOTALL)


class Finding(ContractModel):
    code: str
    severity: FindingSeverity
    evidence_ids: list[str]
    message: str


def _finding(code: str, evidence_ids: list[str], message: str) -> Finding:
    severity = cast(FindingSeverity, CONSISTENCY_SEVERITY[code])
    return Finding(code=code, severity=severity, evidence_ids=evidence_ids, message=message)


def format_issue(finding: Finding) -> str:
    return f"{finding.code} [{', '.join(finding.evidence_ids)}] {finding.message}"


def parse_issue(issue: str) -> Finding:
    match = _ISSUE.fullmatch(issue)
    if match is None or match.group(1) not in CONSISTENCY_SEVERITY:
        raise ValueError(f"not a consistency issue: {issue!r}")
    return _finding(match.group(1), match.group(2).split(", "), match.group(3))


# --- field lookup (by source type and attribute key, never by exact id) -------------------


def _values(
    evidences: Sequence[Evidence], source: SourceType, key: str
) -> Iterator[tuple[Evidence, object]]:
    for ev in evidences:
        if ev.source_type is source and key in ev.attributes:
            yield ev, ev.attributes[key]


def _as_date(value: object) -> date | None:
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


#: Display context, independent of the caller's ambient decimal context: never rounds.
_DISPLAY = Context(prec=MAX_PREC, Emax=MAX_EMAX, Emin=MIN_EMIN)
#: Gaps are exact rationals: thresholds compare by exact cross-multiplication.
_MATERIAL_GAP = Fraction(str(AMOUNT_MATERIAL_GAP))
_MINOR_GAP = Fraction(str(AMOUNT_MINOR_GAP))
#: Displayed percentages above this bound are written "> <bound>" (SPEC-06 §3).
_PERCENT_CAP = 1_000_000


def _as_amount(value: object) -> Decimal | None:
    """Exact decimal amount; floats go through their shortest repr (``2.4`` -> ``2.4``).

    Exact arithmetic keeps the strict thresholds exact (an 20 % gap is ``amount_gap``)
    and huge integers (``10**400``) never overflow. Non-finite floats are ignored.
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, float) and math.isfinite(value):
        return Decimal(repr(value))
    return None


def _eur(amount: Decimal) -> str:
    text = format(amount.normalize(context=_DISPLAY), "f")
    return text.removesuffix(".0")


def _words(zone: str) -> set[str]:
    folded = unicodedata.normalize("NFKD", zone.lower())
    plain = "".join(ch for ch in folded if not unicodedata.combining(ch))
    return {w for w in re.findall(r"[a-z]+", plain) if len(w) >= ZONE_MIN_WORD_LENGTH}


# --- rules --------------------------------------------------------------------------------


def _date_rules(evidences: Sequence[Evidence]) -> list[Finding]:
    incident = next(
        (
            (ev, d)
            for ev, v in _values(evidences, SourceType.FORM, "incident_date")
            if (d := _as_date(v))
        ),
        None,
    )
    if incident is None:
        return []
    inc_ev, inc_date = incident
    out = []
    for ev, value in _values(evidences, SourceType.PDF, "estimate_date"):
        est_date = _as_date(value)
        if est_date is not None and est_date < inc_date:
            out.append(
                _finding(
                    "estimate_before_incident",
                    [inc_ev.evidence_id, ev.evidence_id],
                    f"Devis daté du {est_date.isoformat()}, antérieur au sinistre du "
                    f"{inc_date.isoformat()}.",
                )
            )
    return out


def _amount_rules(evidences: Sequence[Evidence]) -> list[Finding]:
    estimates = [
        (ev, a)
        for ev, v in _values(evidences, SourceType.PDF, "amount_eur")
        if (a := _as_amount(v)) is not None
    ]
    if not estimates:
        return []
    out: list[Finding] = []
    if len({a for _, a in estimates}) > 1:
        out.append(
            _finding(
                "estimate_conflict",
                [ev.evidence_id for ev, _ in estimates],
                "Les devis indiquent des montants différents : "
                + ", ".join(f"{_eur(a)} EUR" for _, a in estimates)
                + ".",
            )
        )
    declared = next(
        (
            (ev, a)
            for ev, v in _values(evidences, SourceType.FORM, "amount_eur")
            if (a := _as_amount(v)) is not None
        ),
        None,
    )
    if declared is None:
        return out
    dec_ev, dec_amount = declared
    lowest = min(estimates, key=lambda item: item[1])
    highest = max(estimates, key=lambda item: item[1])
    candidates = [lowest] if lowest[0] is highest[0] else [lowest, highest]
    # max() keeps the first of equal gaps, i.e. the smallest estimate (SPEC-06 §3).
    ev, amount, gap = max(
        ((e, a, _relative_gap(dec_amount, a)) for e, a in candidates), key=lambda item: item[2]
    )
    if gap > _MATERIAL_GAP:
        code = "amount_mismatch"
    elif gap > _MINOR_GAP:
        code = "amount_gap"
    else:
        return out
    detail = (
        "devis nul" if amount == 0 or not isinstance(gap, Fraction) else f"écart {_percent(gap)} %"
    )
    out.append(
        _finding(
            code,
            [dec_ev.evidence_id, ev.evidence_id],
            f"Montant déclaré {_eur(dec_amount)} EUR contre {_eur(amount)} EUR au devis "
            f"({detail}).",
        )
    )
    return out


def _percent(gap: Fraction) -> str:
    """Whole percentage (half-even), capped so no huge integer is ever printed."""
    percent = gap * 100
    if percent > _PERCENT_CAP:
        return f"> {_PERCENT_CAP}"
    return str(round(percent))


def _relative_gap(declared: Decimal, estimate: Decimal) -> Fraction | float:
    """Exact ``|declared - estimate| / estimate``; a zero estimate never divides (SPEC-06 §3).

    Returns ``math.inf`` for a positive declared amount against a zero estimate.
    """
    if estimate == 0:
        return Fraction(0) if declared == 0 else math.inf
    return abs(Fraction(declared) - Fraction(estimate)) / Fraction(estimate)


def _zone_rules(evidences: Sequence[Evidence]) -> list[Finding]:
    estimate_zones = [
        (ev, _words(v))
        for ev, v in _values(evidences, SourceType.PDF, "zone")
        if isinstance(v, str)
    ]
    if not estimate_zones:
        return []
    est_ev, est_words = estimate_zones[0]
    out = []
    for ev, value in _values(evidences, SourceType.IMAGE, "zone"):
        # A missing or unknown severity makes the comparison impossible (SPEC-06 §3).
        if not isinstance(value, str) or ev.attributes.get("severity") not in (
            IMAGE_DAMAGE_SEVERITIES
        ):
            continue
        if not (_words(value) & est_words):
            out.append(
                _finding(
                    "zone_mismatch",
                    [ev.evidence_id, est_ev.evidence_id],
                    "La zone endommagée visible sur la photo ne correspond pas à la zone "
                    "réparée du devis.",
                )
            )
    return out


def audit(evidences: Sequence[Evidence]) -> tuple[ConsistencyReport, list[Finding]]:
    findings = sorted(
        [*_date_rules(evidences), *_amount_rules(evidences), *_zone_rules(evidences)],
        key=lambda f: (f.code, f.evidence_ids),
    )
    if any(f.severity == "material" for f in findings):
        status = ConsistencyStatus.INCONSISTENT
    elif findings:
        status = ConsistencyStatus.AMBIGUOUS
    else:
        status = ConsistencyStatus.CONSISTENT
    report = ConsistencyReport(status=status, issues=[format_issue(f) for f in findings])
    return report, findings
