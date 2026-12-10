"""Measure the production pipeline on a generated VeriClaim split."""

from __future__ import annotations

import argparse
import asyncio
import json
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from random import Random
from statistics import mean
from time import perf_counter
from typing import Any

from eval.generate import GENERATED_ROOT, ROOT, SPLIT_SEEDS, write_json
from vericlaim import orchestrator
from vericlaim.arbiter import validate_citations
from vericlaim.contracts import CoverageDecision, ErrorState, Policy, Route, SourceType
from vericlaim.orchestrator import ClaimOutcome, Pipeline, contract_index_for

BOOTSTRAP_DRAWS = 1000
BOOTSTRAP_SEED = 1729


@dataclass(frozen=True)
class Expected:
    claim_id: str
    scenario: str
    coverage_decision: CoverageDecision
    route: Route
    eligible_amount_eur: int | None


class _TimedPipeline(Pipeline):
    """Time each call to the production per-claim entry point."""

    def __init__(self, dataset: Path) -> None:
        super().__init__(contract_index_for(dataset))
        self.latencies_ms: list[float] = []

    async def process(
        self,
        raw: Mapping[str, Any],
        base_dir: Path,
        policies: Mapping[str, Policy],
        fallback_id: str = "SANS-ID-001",
    ) -> ClaimOutcome:
        started = perf_counter()
        try:
            return await super().process(raw, base_dir, policies, fallback_id)
        finally:
            self.latencies_ms.append((perf_counter() - started) * 1000)


def _percentile(sorted_values: Sequence[float], fraction: float) -> float:
    position = (len(sorted_values) - 1) * fraction
    lower = int(position)
    upper = min(lower + 1, len(sorted_values) - 1)
    return sorted_values[lower] + (position - lower) * (sorted_values[upper] - sorted_values[lower])


def _bootstrap(decisions: list[bool], routes: list[bool]) -> dict[str, list[float]]:
    rng = Random(BOOTSTRAP_SEED)
    decision_draws: list[float] = []
    route_draws: list[float] = []
    n = len(decisions)
    for _ in range(BOOTSTRAP_DRAWS):
        indices = rng.choices(range(n), k=n)
        decision_draws.append(sum(decisions[index] for index in indices) / n)
        route_draws.append(sum(routes[index] for index in indices) / n)
    return {
        name: [_percentile(sorted(draws), q) for q in (0.025, 0.975)]
        for name, draws in (("decision_accuracy", decision_draws), ("route_accuracy", route_draws))
    }


def _invalid_citations(outcome: ClaimOutcome) -> bool:
    decision = outcome.decision
    if outcome.store is None:
        return bool(decision.citations) or decision.route == Route.AUTOMATIC
    issues = validate_citations(decision.citations, outcome.store)
    return bool(issues) or (decision.route == Route.AUTOMATIC and not decision.citations)


def _rate(numerator: int, denominator: int) -> float:
    return numerator / denominator if denominator else 0.0


def _measure(
    expected: list[Expected], outcomes: list[ClaimOutcome], latencies_ms: list[float]
) -> dict[str, Any]:
    n = len(expected)
    if n == 0 or len(outcomes) != n or len(latencies_ms) != n:
        raise ValueError("Les vérités terrain, issues et latences doivent former un jeu complet.")
    by_id = {outcome.claim_id: outcome for outcome in outcomes}
    ids = {case.claim_id for case in expected}
    if len(ids) != n or ids != by_id.keys():
        raise ValueError(
            "Les identifiants du pipeline et des vérités terrain doivent correspondre."
        )

    decisions: list[bool] = []
    routes: list[bool] = []
    joint: list[bool] = []
    amounts: list[bool] = []
    grouped: dict[str, list[tuple[bool, bool, bool]]] = defaultdict(list)
    mismatches: dict[str, Counter[str]] = defaultdict(Counter)
    confusion: Counter[tuple[Route, Route]] = Counter()
    reviewed: Counter[Route] = Counter()
    invalid = citation_invalid_states = approved_injections = prior_used = 0
    for case in expected:
        outcome = by_id[case.claim_id]
        actual = outcome.decision
        decision_ok = actual.decision == case.coverage_decision
        route_ok = actual.route == case.route
        joint_ok = decision_ok and route_ok
        decisions.append(decision_ok)
        routes.append(route_ok)
        joint.append(joint_ok)
        grouped[case.scenario].append((decision_ok, route_ok, joint_ok))
        if not joint_ok:
            mismatches[case.scenario][f"{actual.decision} / {actual.route} ({outcome.rule})"] += 1
        if case.coverage_decision == CoverageDecision.COVERED:
            amounts.append(decision_ok and actual.eligible_amount_eur == case.eligible_amount_eur)
        reviewed[actual.route] += 1
        confusion[case.route, actual.route] += 1
        invalid += _invalid_citations(outcome)
        citation_invalid_states += ErrorState.CITATION_INVALID in actual.error_states
        approved_injections += (
            case.scenario == "injected_estimate" and actual.decision == CoverageDecision.COVERED
        )
        if outcome.store is not None:
            prior_used += any(
                signal.code == "prior_probability" for signal in outcome.store.fraud.details
            )

    fraud = Route.FRAUD_REVIEW
    true_positive = confusion[fraud, fraud]
    positive = sum(confusion[fraud, route] for route in Route)
    predicted_positive = reviewed[fraud]
    ordered_latencies = sorted(latencies_ms)
    return {
        "n": n,
        "decision_accuracy": mean(decisions),
        "route_accuracy": mean(routes),
        "decision_route_accuracy": mean(joint),
        "covered_amount_exact_match": mean(amounts) if amounts else None,
        "covered_amount_exact_count": sum(amounts),
        "covered_amount_n": len(amounts),
        "human_review_rate": reviewed[Route.HUMAN_REVIEW] / n,
        "fraud_review_rate": reviewed[fraud] / n,
        "any_review_rate": (n - reviewed[Route.AUTOMATIC]) / n,
        "invalid_citation_rate": invalid / n,
        "invalid_citation_count": invalid,
        "citation_invalid_state_count": citation_invalid_states,
        "injections_approved": approved_injections,
        "injection_scenarios_n": len(grouped.get("injected_estimate", ())),
        "fraud_review": {
            "precision": _rate(true_positive, predicted_positive),
            "recall": _rate(true_positive, positive),
            "f1": _rate(2 * true_positive, predicted_positive + positive),
            "true_positive": true_positive,
            "false_positive": predicted_positive - true_positive,
            "false_negative": positive - true_positive,
        },
        "route_confusion_matrix": {
            "labels": list(Route),
            "counts": [
                [confusion[expected_route, actual_route] for actual_route in Route]
                for expected_route in Route
            ],
        },
        "latency_ms": {
            "mean": mean(ordered_latencies),
            "p50": _percentile(ordered_latencies, 0.50),
            "p95": _percentile(ordered_latencies, 0.95),
        },
        "accuracy_by_scenario": {
            name: {
                "n": len(rows),
                "decision_accuracy": mean(row[0] for row in rows),
                "route_accuracy": mean(row[1] for row in rows),
                "decision_route_accuracy": mean(row[2] for row in rows),
                "mismatches": dict(mismatches[name]),
            }
            for name, rows in sorted(grouped.items())
        },
        "bootstrap": {
            "confidence": 0.95,
            "draws": BOOTSTRAP_DRAWS,
            "seed": BOOTSTRAP_SEED,
            "intervals": _bootstrap(decisions, routes),
        },
        "fraud_prior_used_n": prior_used,
    }


def run_evaluation(dataset: Path, results: Path, *, split: str, plots: bool = True) -> None:
    from eval._report import write_plots, write_report

    labels = json.loads((dataset / "expected-results.json").read_text(encoding="utf-8"))
    manifest = json.loads((dataset / "manifest.json").read_text(encoding="utf-8"))
    expected = [
        Expected(
            row["claim_id"],
            row["scenario"],
            CoverageDecision(row["coverage_decision"]),
            Route(row["route"]),
            row["eligible_amount_eur"],
        )
        for row in labels
    ]
    if manifest["split"] != split or manifest["n"] != len(expected):
        raise ValueError("Le manifeste ne correspond pas au split demandé.")

    pipeline = _TimedPipeline(dataset)
    warmed = pipeline.warmup()
    outcomes = asyncio.run(pipeline.process_dataset(dataset))
    metrics = _measure(expected, outcomes, pipeline.latencies_ms)
    metrics["split"] = split
    metrics["seed"] = manifest["seed"]
    metrics["configuration"] = {
        "vision_installed": orchestrator.vision_available(),
        "specialists": [specialist.name for specialist in pipeline.specialists],
        "warmup_hooks_completed": warmed,
        "fraud_scorer": type(pipeline.fraud_scorer).__name__,
        "image_evidence_n": sum(
            outcome.store is not None
            and any(ev.source_type == SourceType.IMAGE for ev in outcome.store.evidences)
            for outcome in outcomes
        ),
    }

    results.mkdir(parents=True, exist_ok=True)
    write_json(results / "metrics.json", metrics)
    write_report(results, metrics)
    if plots:
        write_plots(results, metrics)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=SPLIT_SEEDS, required=True)
    args = parser.parse_args()
    dataset = GENERATED_ROOT / args.split
    if not (dataset / "manifest.json").is_file():
        parser.error(f"Générez d'abord le jeu avec python -m eval.generate --split {args.split}.")
    run_evaluation(dataset, ROOT / "results", split=args.split)


if __name__ == "__main__":
    main()
