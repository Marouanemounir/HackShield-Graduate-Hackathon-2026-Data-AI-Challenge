"""ADR-014 integration prep: per-agent timeouts and model warm-up (T-09 extension)."""

from __future__ import annotations

import asyncio
from typing import Any

from tests.fixtures.stores import kit_raw
from vericlaim import orchestrator
from vericlaim.agents.contract_rag import ContractSpecialist
from vericlaim.agents.form import FormSpecialist
from vericlaim.config import SPECIALIST_TIMEOUT_S, SPECIALIST_TIMEOUTS_S
from vericlaim.contracts import ClaimContext, SpecialistResult, SpecialistStatus

DATASET = orchestrator.Path("data/synthetic-dataset")


class _SlowImage:
    name = "image"

    def __init__(self, delay: float) -> None:
        self.delay = delay
        self.warmed = 0

    def warmup(self) -> None:
        self.warmed += 1

    async def run(self, ctx: ClaimContext) -> SpecialistResult:
        await asyncio.sleep(self.delay)
        return SpecialistResult(agent=self.name, status=SpecialistStatus.OK)


class _BrokenWarmup:
    name = "broken"

    def warmup(self) -> None:
        raise RuntimeError("no model")

    async def run(self, ctx: ClaimContext) -> SpecialistResult:
        return SpecialistResult(agent=self.name, status=SpecialistStatus.OK)


def _pipeline(*extra: Any, **kwargs: Any) -> orchestrator.Pipeline:
    index = orchestrator.contract_index_for(DATASET)
    specialists = [FormSpecialist(), ContractSpecialist(index), *extra]
    return orchestrator.Pipeline(index, specialists=specialists, **kwargs)


def test_image_agent_has_a_longer_default_timeout() -> None:
    pipeline = _pipeline()
    assert pipeline.timeout_for(_SlowImage(0)) == SPECIALIST_TIMEOUTS_S["image"]
    assert pipeline.timeout_for(FormSpecialist()) == SPECIALIST_TIMEOUT_S
    assert SPECIALIST_TIMEOUTS_S["image"] > SPECIALIST_TIMEOUT_S


def test_override_lets_a_slow_agent_finish_and_default_still_times_out() -> None:
    raw = kit_raw("CLM-SYN-001")
    slow = _pipeline(_SlowImage(0.05), timeout_s=0.01, retries=0, timeouts_s={"image": 1.0})
    outcome = asyncio.run(
        slow.process(raw, DATASET, orchestrator.load_policies(DATASET / "policies.json"))
    )
    image_step = next(s for s in outcome.trace if s.step == "specialist:image")
    assert image_step.status == "ok"

    strict = _pipeline(_SlowImage(0.05), timeout_s=0.01, retries=0, timeouts_s={})
    outcome = asyncio.run(
        strict.process(raw, DATASET, orchestrator.load_policies(DATASET / "policies.json"))
    )
    image_step = next(s for s in outcome.trace if s.step == "specialist:image")
    assert image_step.status == "extraction_failed"
    assert "délai dépassé (0.01 s)" in image_step.detail


def test_warmup_calls_hooks_once_and_ignores_failures() -> None:
    image = _SlowImage(0)
    pipeline = _pipeline(image, _BrokenWarmup())
    assert pipeline.warmup() == ["image"]
    assert image.warmed == 1


def test_warmup_without_hooks_is_a_no_op() -> None:
    assert _pipeline().warmup() == []


def test_image_agent_is_wired_only_when_vision_is_installed(
    monkeypatch: Any,
) -> None:
    index = orchestrator.contract_index_for(DATASET)
    monkeypatch.setattr(orchestrator, "vision_available", lambda: False)
    names = [s.name for s in orchestrator.Pipeline(index).specialists]
    assert "image" not in names
    monkeypatch.setattr(orchestrator, "vision_available", lambda: True)
    names = [s.name for s in orchestrator.Pipeline(index).specialists]
    assert names[-1] == "image"


def test_default_pipeline_uses_the_t07_scorer() -> None:
    from vericlaim.fraud import ExplainableFraudScorer

    index = orchestrator.contract_index_for(DATASET)
    assert isinstance(orchestrator.Pipeline(index).fraud_scorer, ExplainableFraudScorer)
