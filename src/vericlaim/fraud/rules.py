"""Rule-based fraud signals (SPEC-07 §3.3).

Signals derive from the published evidences and from the T-06 findings only. Each description
is a fixed template (integers only, never text from the claim files). A signal orients towards
a fraud review; it is never proof (clause C-04).
"""

from __future__ import annotations

from collections.abc import Sequence

from vericlaim.config import (
    DAMAGE_IMAGE_REQUIRED_FOR,
    FRAUD_LATE_REPORT_DAYS,
    FRAUD_MIN_IMAGE_CONFIDENCE,
    FRAUD_NO_DAMAGE_SEVERITY,
    FRAUD_RECENT_POLICY_DAYS,
    FRAUD_RULE_WEIGHTS,
    FRAUD_SIGNAL_TEXTS,
    FRAUD_UNSPECIFIED_CONSISTENCY_WEIGHTS,
    IMAGE_DAMAGE_SEVERITIES,
)
from vericlaim.consistency import Finding, parse_issue
from vericlaim.contracts import (
    ConsistencyReport,
    ConsistencyStatus,
    Evidence,
    FraudSignal,
    SourceType,
)
from vericlaim.fraud.features import as_bool, as_int, as_number, as_str, first

#: Output order of the rule signals (table of SPEC-07 §3.3).
RULE_ORDER: tuple[str, ...] = (
    "estimate_before_incident",
    "amount_mismatch",
    "declared_before_incident",
    "consistency_unspecified",
    "no_visible_damage",
    "recent_policy",
    "zone_mismatch",
    "late_reporting",
    "amount_gap",
    "estimate_conflict",
)

#: Severity of findings that explain each report status (SPEC-06).
_STATUS_SEVERITY = {
    ConsistencyStatus.INCONSISTENT: "material",
    ConsistencyStatus.AMBIGUOUS: "minor",
}

_USABLE_IMAGE_SEVERITIES = IMAGE_DAMAGE_SEVERITIES | {FRAUD_NO_DAMAGE_SEVERITY}


def _signal(code: str, ids: list[str], **fields: int) -> FraudSignal:
    return FraudSignal(
        code=code,
        description=FRAUD_SIGNAL_TEXTS[code].format(**fields),
        weight=FRAUD_RULE_WEIGHTS[code],
        evidence_ids=list(dict.fromkeys(ids)),
    )


def usable_findings(evidences: Sequence[Evidence], consistency: ConsistencyReport) -> list[Finding]:
    """T-06 findings that parse and only cite evidences present in ``evidences``."""
    known = {ev.evidence_id for ev in evidences}
    out = []
    for issue in consistency.issues:
        try:
            finding = parse_issue(issue)
        except ValueError:
            continue
        if set(finding.evidence_ids) <= known:
            out.append(finding)
    return out


def _consistency_signals(
    evidences: Sequence[Evidence], consistency: ConsistencyReport
) -> dict[str, FraudSignal]:
    findings = usable_findings(evidences, consistency)
    ids_by_code: dict[str, list[str]] = {}
    for finding in findings:
        ids_by_code.setdefault(finding.code, []).extend(finding.evidence_ids)
    out = {
        code: _signal(code, ids) for code, ids in ids_by_code.items() if code in FRAUD_RULE_WEIGHTS
    }

    severity = _STATUS_SEVERITY.get(consistency.status)
    if severity is not None and not any(f.severity == severity for f in findings):
        status = consistency.status.value
        out["consistency_unspecified"] = FraudSignal(
            code="consistency_unspecified",
            description=FRAUD_SIGNAL_TEXTS[f"consistency_unspecified_{status}"],
            weight=FRAUD_UNSPECIFIED_CONSISTENCY_WEIGHTS[status],
        )
    return out


def _timing_signals(evidences: Sequence[Evidence]) -> dict[str, FraudSignal]:
    out: dict[str, FraudSignal] = {}
    delay = first(evidences, SourceType.FORM, "reporting_delay_days", as_int)
    if delay is not None:
        delay_ev, days = delay
        if days < 0:
            incident = first(evidences, SourceType.FORM, "incident_date", as_str)
            ids = [delay_ev.evidence_id] + ([incident[0].evidence_id] if incident else [])
            out["declared_before_incident"] = _signal("declared_before_incident", ids)
        elif days > FRAUD_LATE_REPORT_DAYS:
            out["late_reporting"] = _signal("late_reporting", [delay_ev.evidence_id], n=days)

    period = first(evidences, SourceType.CONTRACT, "days_since_policy_start", as_int)
    if period is not None and 0 <= period[1] <= FRAUD_RECENT_POLICY_DAYS:
        out["recent_policy"] = _signal("recent_policy", [period[0].evidence_id], n=period[1])
    return out


def _no_visible_damage(evidences: Sequence[Evidence]) -> FraudSignal | None:
    incident = first(evidences, SourceType.FORM, "incident_type", as_str)
    if incident is None or incident[1] not in DAMAGE_IMAGE_REQUIRED_FOR:
        return None
    photos = [
        ev
        for ev in evidences
        if ev.source_type is SourceType.IMAGE
        and as_str(ev.attributes.get("severity")) in _USABLE_IMAGE_SEVERITIES
        and ev.confidence >= FRAUD_MIN_IMAGE_CONFIDENCE
    ]
    if not photos or any(ev.attributes["severity"] in IMAGE_DAMAGE_SEVERITIES for ev in photos):
        return None
    estimate = first(evidences, SourceType.PDF, "amount_eur", as_number)
    if estimate is None:
        return None
    ids = [*(ev.evidence_id for ev in photos), estimate[0].evidence_id, incident[0].evidence_id]
    return _signal("no_visible_damage", ids)


def rule_signals(
    evidences: Sequence[Evidence], consistency: ConsistencyReport
) -> list[FraudSignal]:
    """At most one signal per code, in the order of ``RULE_ORDER``."""
    found = {**_consistency_signals(evidences, consistency), **_timing_signals(evidences)}
    if (signal := _no_visible_damage(evidences)) is not None:
        found[signal.code] = signal
    return [found[code] for code in RULE_ORDER if code in found]


def no_exposure_ids(evidences: Sequence[Evidence]) -> list[str]:
    """Policy evidences showing that nothing is indemnifiable (SPEC-07 §3.6), else ``[]``."""
    ids = []
    for key in ("incident_type_covered", "incident_within_period"):
        flag = first(evidences, SourceType.CONTRACT, key, as_bool)
        if flag is not None and flag[1] is False:
            ids.append(flag[0].evidence_id)
    return ids
