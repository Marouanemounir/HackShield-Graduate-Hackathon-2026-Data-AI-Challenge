"""Explainable fraud scorer: noisy-OR of rule signals and a capped prior (SPEC-07 §3.6).

The scorer reads only the published evidences and the consistency report. Its score is an
indication that orients towards a fraud review, never proof (clause C-04).
"""

from __future__ import annotations

import json
import logging
import re
import unicodedata
from collections.abc import Callable, Sequence
from typing import Literal

from vericlaim.config import (
    FRAUD_FEATURE_LABELS,
    FRAUD_MODEL_VERSION_PATTERN,
    FRAUD_NO_EXPOSURE_CAP,
    FRAUD_PRIOR_CAP,
    FRAUD_PRIOR_FEATURES,
    FRAUD_SCORE_DECIMALS,
    FRAUD_SHAP_MIN_CONTRIBUTION,
    FRAUD_SHAP_TOP_K,
    FRAUD_SIGNAL_FORBIDDEN_TERMS,
    FRAUD_SIGNAL_TEXTS,
    FRAUD_UNKNOWN_MODEL_VERSION,
)
from vericlaim.contracts import ConsistencyReport, Evidence, FraudAssessment, FraudSignal
from vericlaim.fraud.features import FeatureRow, as_number, extract_features
from vericlaim.fraud.prior import PriorModel, PriorPrediction, load_prior_model
from vericlaim.fraud.rules import no_exposure_ids, rule_signals

logger = logging.getLogger("vericlaim.fraud")

PriorStatus = Literal["used", "unavailable", "no_features"]

#: Weight of the trace details (``prior_unavailable``, ``no_exposure``): they never add risk.
_TRACE_WEIGHT = 0.0


def _decimal_comma(p: float) -> str:
    return f"{p:.2f}".replace(".", ",")


def normalize(text: str) -> str:
    """SPEC-07 §3.7 normalisation: NFKD, diacritics removed, ``casefold``."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).casefold()


_FORBIDDEN = tuple(normalize(term) for term in FRAUD_SIGNAL_FORBIDDEN_TERMS)


def _safe_version(version: object) -> str:
    """Published model version: normalised, well formed and neutral, else ``inconnue``."""
    if not isinstance(version, str):
        return FRAUD_UNKNOWN_MODEL_VERSION
    folded = normalize(version)
    well_formed = re.fullmatch(FRAUD_MODEL_VERSION_PATTERN, folded) is not None
    if well_formed and not any(term in folded for term in _FORBIDDEN):
        return folded
    return FRAUD_UNKNOWN_MODEL_VERSION


def _valid_probability(prediction: object) -> float | None:
    p = as_number(getattr(prediction, "probability", None))
    return p if p is not None and 0.0 <= p <= 1.0 else None


def _render(feature: str, value: float) -> str | None:
    """Fixed rendering of a prior variable value (SPEC-07 §3.5), ``None`` if out of range."""
    renderer = FRAUD_FEATURE_LABELS[feature][1]
    if isinstance(renderer, str):
        return renderer.format(n=round(value))
    index = int(value)
    return renderer[index] if index == value and 0 <= index < len(renderer) else None


def _prior_signals(prediction: PriorPrediction, row: FeatureRow) -> list[FraudSignal]:
    """Positive SHAP contributions of present, known variables as fixed sentences."""
    present: dict[str, float] = {}
    for name, raw_phi in dict(prediction.contributions).items():
        phi = as_number(raw_phi)
        if name in FRAUD_PRIOR_FEATURES and row.values[name] is not None and phi is not None:
            present[name] = phi
    total = sum(abs(phi) for phi in present.values())
    kept = sorted(
        (name for name, phi in present.items() if phi > 0 and phi >= FRAUD_SHAP_MIN_CONTRIBUTION),
        key=lambda name: (-present[name], name),
    )[:FRAUD_SHAP_TOP_K]

    out = []
    for name in kept:
        value = row.values[name]
        rendered = None if value is None else _render(name, value)
        if rendered is None:
            continue
        out.append(
            FraudSignal(
                code=f"prior_{name}",
                description=FRAUD_SIGNAL_TEXTS["prior_factor"].format(
                    label=FRAUD_FEATURE_LABELS[name][0], value=rendered
                ),
                weight=round(present[name] / total, FRAUD_SCORE_DECIMALS),
                evidence_ids=list(row.sources[name]),
            )
        )
    return out


def _combine(rule_weights: Sequence[float], q: float, no_exposure: bool) -> float:
    """``1 - prod(1 - w_i) * (1 - q)``, capped on no exposure, rounded (SPEC-07 §3.6)."""
    rest = 1.0
    for weight in rule_weights:
        rest *= 1.0 - weight
    rest *= 1.0 - q
    score = min(1.0, max(0.0, 1.0 - rest))
    if no_exposure:
        score = min(score, FRAUD_NO_EXPOSURE_CAP)
    return round(score, FRAUD_SCORE_DECIMALS)


class ExplainableFraudScorer:
    """Satisfies ``vericlaim.orchestrator.FraudScorer``; opens no file until the first score."""

    def __init__(
        self,
        prior: PriorModel | None = None,
        loader: Callable[[], PriorModel] | None = load_prior_model,
    ) -> None:
        self._prior = prior
        self._loader = None if prior is not None else loader
        self._load_error: str | None = None

    def _resolve_prior(self) -> PriorModel | None:
        """Calls the loader lazily, at most once; a failure is cached (rules only)."""
        if self._loader is not None:
            loader, self._loader = self._loader, None
            try:
                self._prior = loader()
            except Exception as exc:  # any loader failure means rules only
                self._load_error = type(exc).__name__
        return self._prior

    def _predict(
        self, row: FeatureRow
    ) -> tuple[PriorStatus, PriorPrediction | None, float, str | None]:
        """Status, prediction, calibrated probability and fallback reason of the prior."""
        prior = self._resolve_prior()
        if prior is None:
            return "unavailable", None, 0.0, self._load_error or "rules_only"
        if all(value is None for value in row.values.values()):
            return "no_features", None, 0.0, None
        try:
            prediction = prior.predict(row.values)
        except Exception as exc:  # a failing port never breaks the scorer
            return "unavailable", None, 0.0, type(exc).__name__
        p = _valid_probability(prediction)
        if p is None:
            return "unavailable", None, 0.0, "invalid_probability"
        return "used", prediction, p, None

    def score(
        self, evidences: Sequence[Evidence], consistency: ConsistencyReport
    ) -> FraudAssessment:
        rules = rule_signals(evidences, consistency)
        row = extract_features(evidences)
        status, prediction, p, reason = self._predict(row)
        q = min(p, FRAUD_PRIOR_CAP)
        exposure_ids = no_exposure_ids(evidences)

        if prediction is not None:
            trace_ids = [i for name in FRAUD_PRIOR_FEATURES for i in row.sources[name]]
            trace = FraudSignal(
                code="prior_probability",
                description=FRAUD_SIGNAL_TEXTS["prior_probability"].format(
                    model_version=_safe_version(prediction.model_version), p=_decimal_comma(p)
                ),
                weight=q,
                evidence_ids=list(dict.fromkeys(trace_ids)),
            )
            factors = _prior_signals(prediction, row)
        else:
            text = "prior_no_features" if status == "no_features" else "prior_unavailable"
            trace = FraudSignal(
                code="prior_unavailable",
                description=FRAUD_SIGNAL_TEXTS[text],
                weight=_TRACE_WEIGHT,
            )
            factors = []

        details = [*rules, trace, *factors]
        if exposure_ids:
            details.append(
                FraudSignal(
                    code="no_exposure",
                    description=FRAUD_SIGNAL_TEXTS["no_exposure"],
                    weight=_TRACE_WEIGHT,
                    evidence_ids=exposure_ids,
                )
            )
        score = _combine([s.weight for s in rules], q, bool(exposure_ids))
        logger.info(
            json.dumps(
                {"step": "fraud", "prior": status, "reason": reason, "score": score},
                ensure_ascii=False,
            )
        )
        return FraudAssessment(
            score=score,
            signals=[s.description for s in (*rules, *factors)],
            details=details,
        )
