"""SPEC-09 AC-1..AC-12: deterministic orchestrator and CLI."""

from __future__ import annotations

import ast
import asyncio
import json
import logging
import shutil
import time
from pathlib import Path
from typing import Any

import pytest

import vericlaim.orchestrator as orchestrator
from tests.fixtures.stores import (
    CONTRACT,
    DATASET,
    EXPECTED,
    FakeDocumentSpecialist,
    expected,
    kit_raw,
)
from vericlaim.agents.contract_rag import ContractIndex, ContractSpecialist
from vericlaim.agents.form import FormSpecialist
from vericlaim.cli import main
from vericlaim.contracts import (
    ClaimContext,
    ConsistencyReport,
    ErrorState,
    Evidence,
    EvidenceStore,
    FraudAssessment,
    Route,
    SourceType,
    SpecialistError,
    SpecialistResult,
    SpecialistStatus,
)
from vericlaim.ingest import load_policies
from vericlaim.orchestrator import ClaimOutcome, Pipeline

CLAIM_IDS = ["CLM-SYN-001", "CLM-SYN-002", "CLM-SYN-003", "CLM-SYN-004"]


def _evidence(evidence_id: str, claim: str = "Preuve factice.") -> Evidence:
    return Evidence(
        evidence_id=evidence_id,
        source_type=SourceType.IMAGE,
        source_ref="fake#1",
        claim=claim,
        confidence=0.9,
        attributes={},
    )


def _ok(agent: str, *evidence_ids: str) -> SpecialistResult:
    return SpecialistResult(
        agent=agent,
        status=SpecialistStatus.OK,
        evidences=[_evidence(i) for i in evidence_ids],
    )


class SleepySpecialist:
    def __init__(self, name: str, evidence_id: str, delay: float = 0.2) -> None:
        self.name = name
        self._id = evidence_id
        self._delay = delay

    async def run(self, ctx: ClaimContext) -> SpecialistResult:
        await asyncio.sleep(self._delay)
        return _ok(self.name, self._id)


class FlakySpecialist:
    """Raises on the first call, then succeeds."""

    def __init__(self, name: str, evidence_id: str) -> None:
        self.name = name
        self._id = evidence_id
        self.calls = 0

    async def run(self, ctx: ClaimContext) -> SpecialistResult:
        self.calls += 1
        if self.calls == 1:
            raise RuntimeError("boom once")
        return _ok(self.name, self._id)


class BrokenSpecialist:
    def __init__(self, name: str) -> None:
        self.name = name
        self.calls = 0

    async def run(self, ctx: ClaimContext) -> SpecialistResult:
        self.calls += 1
        raise ValueError("always broken")


class HangingSpecialist:
    def __init__(self, name: str) -> None:
        self.name = name

    async def run(self, ctx: ClaimContext) -> SpecialistResult:
        await asyncio.sleep(5)
        return _ok(self.name)


class LowQualitySpecialist:
    def __init__(self, name: str) -> None:
        self.name = name
        self.calls = 0

    async def run(self, ctx: ClaimContext) -> SpecialistResult:
        self.calls += 1
        return SpecialistResult(
            agent=self.name,
            status=SpecialistStatus.LOW_QUALITY,
            errors=[SpecialistError(state=ErrorState.LOW_QUALITY, message="image floue")],
        )


class DuplicateSpecialist:
    def __init__(self, name: str, evidence_id: str, claim: str) -> None:
        self.name = name
        self._id = evidence_id
        self._claim = claim

    async def run(self, ctx: ClaimContext) -> SpecialistResult:
        return SpecialistResult(
            agent=self.name,
            status=SpecialistStatus.OK,
            evidences=[_evidence(self._id, self._claim)],
        )


class RaisingScorer:
    def score(self, evidences: Any, consistency: ConsistencyReport) -> FraudAssessment:
        raise RuntimeError("scorer down")


def _index() -> ContractIndex:
    return ContractIndex.from_markdown(CONTRACT)


def _kit_specialists(index: ContractIndex) -> list[Any]:
    return [FormSpecialist(), ContractSpecialist(index), FakeDocumentSpecialist()]


def _kit_pipeline(**kwargs: Any) -> Pipeline:
    index = _index()
    return Pipeline(index, specialists=_kit_specialists(index), **kwargs)


def _policies() -> Any:
    return load_policies(DATASET / "policies.json")


def _assert_matches_expected(claim_id: str, decision: Any, fraud_risk: str) -> None:
    exp = expected(claim_id)
    assert decision.decision.value == exp["coverage_decision"], claim_id
    assert decision.route.value == exp["route"], claim_id
    assert fraud_risk == exp["fraud_risk"], claim_id
    assert set(exp["required_citations"]) <= set(decision.citations), claim_id


def _copy_dataset(tmp_path: Path) -> Path:
    shutil.copytree(DATASET, tmp_path / "synthetic-dataset")
    shutil.copytree(DATASET.parent / "sample-claim", tmp_path / "sample-claim")
    return tmp_path / "synthetic-dataset"


async def test_ac1_dataset_four_outcomes_match_expected_results() -> None:
    outcomes = await _kit_pipeline().process_dataset(DATASET)

    assert [o.claim_id for o in outcomes] == CLAIM_IDS
    for outcome in outcomes:
        _assert_matches_expected(outcome.claim_id, outcome.decision, outcome.fraud_risk)


async def test_ac2_trace_order_and_status_for_clm_syn_001() -> None:
    outcome = await _kit_pipeline().process(kit_raw("CLM-SYN-001"), DATASET, _policies())

    steps = [t.step for t in outcome.trace]
    assert steps[0] == "ingest"
    assert [s.startswith("specialist:") for s in steps[1:4]] == [True, True, True]
    assert steps[4:] == ["consistency", "fraud", "arbiter", "letter"]
    assert len(steps) == 8
    assert all(t.status == "ok" for t in outcome.trace)
    assert all(t.attempts == 1 for t in outcome.trace)


async def test_ac3_specialists_run_in_parallel() -> None:
    specialists = [
        SleepySpecialist("s1", "ev-image-par-1"),
        SleepySpecialist("s2", "ev-image-par-2"),
        SleepySpecialist("s3", "ev-image-par-3"),
    ]
    pipeline = Pipeline(_index(), specialists=specialists)

    started = time.perf_counter()
    outcome = await pipeline.process(kit_raw("CLM-SYN-001"), DATASET, _policies())
    elapsed = time.perf_counter() - started

    assert outcome.claim_id == "CLM-SYN-001"
    assert elapsed < 0.5, f"specialists look sequential: {elapsed:.2f}s"


async def test_ac4_specialist_retry_then_extraction_failed() -> None:
    index = _index()
    flaky = FlakySpecialist("flaky", "ev-image-flaky")
    broken = BrokenSpecialist("broken")
    slow = HangingSpecialist("slow")
    pipeline = Pipeline(
        index,
        specialists=[FormSpecialist(), ContractSpecialist(index), flaky, broken, slow],
        timeout_s=0.05,
        retries=1,
    )

    outcome = await pipeline.process(kit_raw("CLM-SYN-001"), DATASET, _policies())

    traces = {t.step: t for t in outcome.trace}
    assert traces["specialist:flaky"].status == "ok"
    assert traces["specialist:flaky"].attempts == 2
    for name in ("broken", "slow"):
        assert traces[f"specialist:{name}"].status == "extraction_failed"
        assert traces[f"specialist:{name}"].attempts == 2
    assert broken.calls == 2
    failed = [e for e in outcome.specialist_errors if e.state is ErrorState.EXTRACTION_FAILED]
    assert len(failed) == 2
    assert any("broken" in e.message for e in failed)
    assert any("slow" in e.message for e in failed)
    assert outcome.decision.route is Route.HUMAN_REVIEW
    assert ErrorState.EXTRACTION_FAILED in outcome.decision.error_states


async def test_ac5_low_quality_result_is_not_retried() -> None:
    index = _index()
    lowq = LowQualitySpecialist("blurry")
    pipeline = Pipeline(index, specialists=[*_kit_specialists(index), lowq])

    outcome = await pipeline.process(kit_raw("CLM-SYN-001"), DATASET, _policies())

    assert lowq.calls == 1
    trace = next(t for t in outcome.trace if t.step == "specialist:blurry")
    assert trace.status == "low_quality"
    assert trace.attempts == 1
    assert ErrorState.LOW_QUALITY in outcome.decision.error_states


async def test_ac6_duplicate_evidence_id_is_dropped() -> None:
    index = _index()
    first = DuplicateSpecialist("dup-a", "ev-image-dup", "premiere")
    second = DuplicateSpecialist("dup-b", "ev-image-dup", "seconde")
    pipeline = Pipeline(index, specialists=[*_kit_specialists(index), first, second])

    outcome = await pipeline.process(kit_raw("CLM-SYN-001"), DATASET, _policies())

    assert outcome.store is not None
    EvidenceStore.model_validate_json(outcome.store.model_dump_json())
    ids = [e.evidence_id for e in outcome.store.evidences]
    assert len(ids) == len(set(ids))
    kept = [e for e in outcome.store.evidences if e.evidence_id == "ev-image-dup"]
    assert [e.claim for e in kept] == ["premiere"]
    dup_errors = [e for e in outcome.specialist_errors if e.state is ErrorState.EXTRACTION_FAILED]
    assert len(dup_errors) == 1


async def test_ac7_arbiter_receives_revalidated_snapshot(monkeypatch: pytest.MonkeyPatch) -> None:
    received: list[Any] = []
    original = orchestrator.decide

    def spy(store: Any, *args: Any, **kwargs: Any) -> Any:
        received.append(store)
        return original(store, *args, **kwargs)

    monkeypatch.setattr(orchestrator, "decide", spy)

    outcome = await _kit_pipeline().process(kit_raw("CLM-SYN-001"), DATASET, _policies())

    assert len(received) == 1
    assert isinstance(received[0], EvidenceStore)
    assert outcome.store is not None
    assert received[0] is not outcome.store
    assert received[0] == outcome.store


async def test_ac8_fraud_scorer_failure_degrades_to_human_review() -> None:
    pipeline = _kit_pipeline(fraud_scorer=RaisingScorer())

    outcome = await pipeline.process(kit_raw("CLM-SYN-001"), DATASET, _policies())

    fraud = next(t for t in outcome.trace if t.step == "fraud")
    assert fraud.status == "error"
    assert outcome.decision.fraud_score == 0.0
    assert outcome.decision.route is Route.HUMAN_REVIEW


async def test_ac9_invalid_claim_still_yields_outcome() -> None:
    raw = {k: v for k, v in kit_raw("CLM-SYN-001").items() if k != "incident"}

    outcome = await _kit_pipeline().process(raw, DATASET, _policies())

    assert outcome.rule == "R0"
    assert outcome.fraud_risk == "unknown"
    assert outcome.decision.route is Route.HUMAN_REVIEW
    assert ErrorState.INVALID_INPUT in outcome.decision.error_states
    assert outcome.decision.citations == []
    assert outcome.store is None
    after = [t for t in outcome.trace if t.step != "ingest"]
    assert after
    assert all(t.status == "skipped" for t in after)


async def test_ac10_each_step_logs_json(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger="vericlaim"):
        outcome = await _kit_pipeline().process(kit_raw("CLM-SYN-001"), DATASET, _policies())

    records = [json.loads(r.getMessage()) for r in caplog.records if r.name == "vericlaim"]
    assert records, "no log record on logger 'vericlaim'"
    for rec in records:
        assert rec["claim_id"] == "CLM-SYN-001"
        assert isinstance(rec["step"], str)
        assert isinstance(rec["duration_ms"], int | float)
        assert isinstance(rec["status"], str)
    logged_steps = {rec["step"] for rec in records}
    assert {t.step for t in outcome.trace} <= logged_steps


def test_ac11_cli_run_writes_results(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    dataset = _copy_dataset(tmp_path)
    monkeypatch.setattr(orchestrator, "DocumentSpecialist", FakeDocumentSpecialist, raising=False)
    out = tmp_path / "out"

    code = main(["run", str(dataset), "--out", str(out)])

    assert code == 0
    for claim_id in CLAIM_IDS:
        reloaded = ClaimOutcome.model_validate_json(
            (out / f"{claim_id}.json").read_text(encoding="utf-8")
        )
        assert reloaded.claim_id == claim_id
        _assert_matches_expected(claim_id, reloaded.decision, reloaded.fraud_risk)
    summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    assert [row["claim_id"] for row in summary] == CLAIM_IDS
    for row, exp in zip(summary, EXPECTED, strict=True):
        assert row["decision"] == exp["coverage_decision"]
        assert row["route"] == exp["route"]
        assert row["fraud_risk"] == exp["fraud_risk"]
        assert set(exp["required_citations"]) <= set(row["citations"])


def test_ac12_orchestrator_does_not_import_llm() -> None:
    source = Path(orchestrator.__file__).read_text(encoding="utf-8")
    imported: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            imported += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            imported.append(module)
            imported += [f"{module}.{a.name}" for a in node.names]
    for name in imported:
        assert name.split(".")[0] != "litellm", name
        assert name != "vericlaim.llm" and not name.startswith("vericlaim.llm."), name
