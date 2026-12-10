"""Explainable fraud scorer: noisy-OR of rule signals and a capped prior (SPEC-07 §3.6)."""

from __future__ import annotations

from collections.abc import Callable, Sequence

from vericlaim.contracts import ConsistencyReport, Evidence, FraudAssessment
from vericlaim.fraud.prior import PriorModel, load_prior_model


class ExplainableFraudScorer:
    def __init__(
        self,
        prior: PriorModel | None = None,
        loader: Callable[[], PriorModel] | None = load_prior_model,
    ) -> None:
        raise NotImplementedError("T-07: ExplainableFraudScorer.__init__")

    def score(
        self, evidences: Sequence[Evidence], consistency: ConsistencyReport
    ) -> FraudAssessment:
        raise NotImplementedError("T-07: ExplainableFraudScorer.score")
