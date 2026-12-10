"""Deterministic claim pipeline (SPEC-09).

ingest -> specialists (parallel) -> EvidenceStore -> consistency -> fraud -> snapshot ->
blind arbiter -> letter. The coordinator is plain code: no LLM chooses the steps.
"""

from __future__ import annotations

import asyncio
import importlib
import importlib.util
import json
import logging
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Protocol

from vericlaim.agents.contract_rag import ContractIndex, ContractSpecialist
from vericlaim.agents.form import FormSpecialist
from vericlaim.arbiter import Explainer, FraudRisk, decide
from vericlaim.config import SPECIALIST_RETRIES, SPECIALIST_TIMEOUT_S, SPECIALIST_TIMEOUTS_S
from vericlaim.consistency import audit
from vericlaim.contracts import (
    ClaimContext,
    ConsistencyReport,
    CoverageDecision,
    Decision,
    ErrorState,
    Evidence,
    EvidenceStore,
    FraudAssessment,
    Policy,
    Route,
    Specialist,
    SpecialistError,
    SpecialistResult,
    SpecialistStatus,
)
from vericlaim.contracts._base import ContractModel
from vericlaim.ingest import ingest_claim, load_policies
from vericlaim.letter import render_letter


def _document_specialist_class() -> Any:
    """T-03 (Codex) is optional until merged: look it up without a static import."""
    try:
        module = importlib.import_module("vericlaim.agents.document")
    except ImportError:
        return None
    return getattr(module, "DocumentSpecialist", None)


DocumentSpecialist: Any = _document_specialist_class()


def vision_available() -> bool:
    """True when the optional vision stack is installed (`uv sync --extra vision`)."""
    return any(importlib.util.find_spec(name) is not None for name in ("ultralytics", "open_clip"))


def _image_specialist() -> Specialist | None:
    """T-04 image agent, only when a model can actually run.

    Without the vision extra the agent would answer model_unavailable on every photo and
    send every claim to human review; the claim is then decided on the other modalities.
    """
    if not vision_available():
        return None
    try:
        module = importlib.import_module("vericlaim.agents.image")
    except ImportError:
        return None
    specialist_class = getattr(module, "ImageSpecialist", None)
    return None if specialist_class is None else specialist_class()


logger = logging.getLogger("vericlaim")

_AFTER_INGEST = ("specialists", "consistency", "fraud", "arbiter", "letter")
_BUSINESS_STEPS = ("consistency", "fraud", "arbiter", "letter")


class FraudScorer(Protocol):
    def score(
        self, evidences: Sequence[Evidence], consistency: ConsistencyReport
    ) -> FraudAssessment: ...


class NoFraudModel:
    """Default scorer until T-07 ships: no signal, score 0."""

    def score(
        self, evidences: Sequence[Evidence], consistency: ConsistencyReport
    ) -> FraudAssessment:
        return FraudAssessment(score=0.0)


def default_fraud_scorer() -> FraudScorer:
    """T-07 explainable scorer when installed; the prior model itself loads lazily and
    falls back to rules only if its artefact is missing or invalid (SPEC-07)."""
    try:
        module = importlib.import_module("vericlaim.fraud")
    except ImportError:
        return NoFraudModel()
    scorer_class = getattr(module, "ExplainableFraudScorer", None)
    return NoFraudModel() if scorer_class is None else scorer_class()


class StepTrace(ContractModel):
    step: str
    status: str
    duration_ms: float
    attempts: int = 1
    detail: str = ""


class ClaimOutcome(ContractModel):
    claim_id: str
    decision: Decision
    fraud_risk: FraudRisk
    rule: str
    store: EvidenceStore | None
    letter: str
    trace: list[StepTrace]
    specialist_errors: list[SpecialistError]


class _Tracer:
    def __init__(self, claim_id: str) -> None:
        self.claim_id = claim_id
        self.steps: list[StepTrace] = []
        self.store: EvidenceStore | None = None  # last validated store, kept on failure

    def add(
        self, step: str, status: str, started: float, attempts: int = 1, detail: str = ""
    ) -> None:
        trace = StepTrace(
            step=step,
            status=status,
            duration_ms=round((time.perf_counter() - started) * 1000, 3),
            attempts=attempts,
            detail=detail,
        )
        self.steps.append(trace)
        logger.info(
            json.dumps(
                {
                    "claim_id": self.claim_id,
                    "step": step,
                    "duration_ms": trace.duration_ms,
                    "status": status,
                    "attempts": attempts,
                },
                ensure_ascii=False,
            )
        )


def _declared_id(raw: object) -> str | None:
    if not isinstance(raw, Mapping):
        return None
    value = raw.get("claim_id")
    return value if isinstance(value, str) and value else None


def _states(errors: Sequence[SpecialistError]) -> list[ErrorState]:
    return list(dict.fromkeys(e.state for e in errors))


class Pipeline:
    def __init__(
        self,
        contract_index: ContractIndex,
        specialists: Sequence[Specialist] | None = None,
        fraud_scorer: FraudScorer | None = None,
        explainer: Explainer | None = None,
        timeout_s: float = SPECIALIST_TIMEOUT_S,
        retries: int = SPECIALIST_RETRIES,
        timeouts_s: Mapping[str, float] | None = None,
    ) -> None:
        self.contract_index = contract_index
        if specialists is None:
            defaults: list[Specialist] = [FormSpecialist(), ContractSpecialist(contract_index)]
            if DocumentSpecialist is not None:
                defaults.append(DocumentSpecialist())
            image = _image_specialist()
            if image is not None:
                defaults.append(image)
            specialists = defaults
        self.specialists = list(specialists)
        self.fraud_scorer: FraudScorer = fraud_scorer or default_fraud_scorer()
        self.explainer = explainer
        self.timeout_s = timeout_s
        self.retries = retries
        self.timeouts_s = dict(SPECIALIST_TIMEOUTS_S if timeouts_s is None else timeouts_s)

    def timeout_for(self, specialist: Specialist) -> float:
        """Per-agent override (e.g. the image agent loading CLIP on CPU), else the default."""
        return self.timeouts_s.get(specialist.name, self.timeout_s)

    def warmup(self) -> list[str]:
        """Preload heavy models outside the timed path (CLI, API start-up).

        Calls ``warmup()`` on each specialist and on the fraud scorer when they define one;
        a failing warm-up is logged and ignored, since each agent keeps its own fallback.
        Returns the names of the components that were warmed up.
        """
        warmed: list[str] = []
        components: list[tuple[str, object]] = [(s.name, s) for s in self.specialists]
        components.append(("fraud", self.fraud_scorer))
        for name, component in components:
            hook = getattr(component, "warmup", None)
            if not callable(hook):
                continue
            try:
                hook()
            except Exception as exc:  # an agent without its model still has a fallback
                logger.warning(
                    json.dumps(
                        {
                            "step": "warmup",
                            "agent": name,
                            "status": "error",
                            "detail": type(exc).__name__,
                        }
                    )
                )
                continue
            warmed.append(name)
        return warmed

    # --- specialists -------------------------------------------------------------------

    async def _run_specialist(
        self, specialist: Specialist, ctx: ClaimContext, tracer: _Tracer
    ) -> SpecialistResult:
        started = time.perf_counter()
        failure = ""
        timeout = self.timeout_for(specialist)
        for attempt in range(1, self.retries + 2):
            try:
                result = await asyncio.wait_for(specialist.run(ctx), timeout=timeout)
            except TimeoutError:
                failure = f"délai dépassé ({timeout} s)"
                continue
            except Exception as exc:  # a crashing specialist must not stop the claim
                failure = f"exception {type(exc).__name__}"
                continue
            tracer.add(f"specialist:{specialist.name}", result.status.value, started, attempt)
            return result
        tracer.add(
            f"specialist:{specialist.name}",
            SpecialistStatus.EXTRACTION_FAILED.value,
            started,
            self.retries + 1,
            failure,
        )
        return SpecialistResult(
            agent=specialist.name,
            status=SpecialistStatus.EXTRACTION_FAILED,
            errors=[
                SpecialistError(
                    state=ErrorState.EXTRACTION_FAILED,
                    message=f"agent {specialist.name} en échec : {failure}",
                )
            ],
            duration_ms=(time.perf_counter() - started) * 1000,
        )

    # --- claim -------------------------------------------------------------------------

    async def process(
        self,
        raw: Mapping[str, Any],
        base_dir: Path,
        policies: Mapping[str, Policy],
        fallback_id: str = "SANS-ID-001",
    ) -> ClaimOutcome:
        claim_id = _declared_id(raw) or fallback_id
        tracer = _Tracer(claim_id)

        started = time.perf_counter()
        if not isinstance(raw, Mapping):
            # A non-object row (null, list, number) is an unusable claim, not a crash.
            tracer.add("ingest", "invalid_input", started, detail="dossier non objet")
            for step in _AFTER_INGEST:
                tracer.add(step, "skipped", time.perf_counter())
            invalid = SpecialistError(
                state=ErrorState.INVALID_INPUT,
                message="le dossier n'est pas un objet JSON",
                source_ref="claims.json",
            )
            return self._rejected(claim_id, [invalid], tracer)
        try:
            ingested = ingest_claim(raw, base_dir=base_dir, policies=policies)
        except Exception as exc:  # e.g. an attachment removed between check and read
            tracer.add("ingest", "extraction_failed", started, detail=type(exc).__name__)
            for step in _AFTER_INGEST:
                tracer.add(step, "skipped", time.perf_counter())
            unreadable = SpecialistError(
                state=ErrorState.EXTRACTION_FAILED,
                message=f"lecture du dossier impossible ({type(exc).__name__})",
            )
            return self._rejected(claim_id, [unreadable], tracer)
        errors: list[SpecialistError] = list(ingested.errors)
        if ingested.context is None:
            tracer.add("ingest", "invalid_input", started)
            for step in _AFTER_INGEST:
                tracer.add(step, "skipped", time.perf_counter())
            return self._rejected(claim_id, errors, tracer)
        tracer.add("ingest", "ok", started, detail=", ".join(s.value for s in _states(errors)))
        ctx = ingested.context
        claim_id = ctx.claim.claim_id
        tracer.claim_id = claim_id

        results = await asyncio.gather(
            *(self._run_specialist(s, ctx, tracer) for s in self.specialists)
        )
        evidences: list[Evidence] = []
        seen: set[str] = set()
        for result in results:
            errors.extend(result.errors)
            for ev in result.evidences:
                if ev.evidence_id in seen:
                    errors.append(
                        SpecialistError(
                            state=ErrorState.EXTRACTION_FAILED,
                            message=f"preuve en double écartée (agent {result.agent})",
                            source_ref=ev.evidence_id,
                        )
                    )
                    continue
                seen.add(ev.evidence_id)
                evidences.append(ev)

        return self._decide(claim_id, evidences, errors, tracer)

    def _decide(
        self,
        claim_id: str,
        evidences: list[Evidence],
        errors: list[SpecialistError],
        tracer: _Tracer,
    ) -> ClaimOutcome:
        """Steps after the specialists; any unexpected failure still yields an outcome."""
        started = time.perf_counter()
        try:
            return self._finish(claim_id, evidences, errors, tracer)
        except Exception as exc:  # REQ-6: the graph always goes to the end
            done = {t.step for t in tracer.steps}
            step = next((s for s in _BUSINESS_STEPS if s not in done), "letter")
            store = tracer.store
            tracer.add(step, "error", started, detail=f"exception {type(exc).__name__}")
            for later in _BUSINESS_STEPS[_BUSINESS_STEPS.index(step) + 1 :]:
                tracer.add(later, "skipped", time.perf_counter())
            return self._failed(claim_id, errors, tracer, store)

    def _finish(
        self,
        claim_id: str,
        evidences: list[Evidence],
        errors: list[SpecialistError],
        tracer: _Tracer,
    ) -> ClaimOutcome:
        started = time.perf_counter()
        consistency, _ = audit(evidences)
        tracer.add("consistency", "ok", started, detail=consistency.status.value)

        started = time.perf_counter()
        upstream = _states(errors)
        try:
            fraud = self.fraud_scorer.score(evidences, consistency)
            tracer.add("fraud", "ok", started)
        except Exception as exc:
            fraud = FraudAssessment(score=0.0)
            tracer.add("fraud", "error", started, detail=f"exception {type(exc).__name__}")
            upstream = list(dict.fromkeys([*upstream, ErrorState.NEEDS_HUMAN_REVIEW]))

        store = EvidenceStore(
            claim_id=claim_id, evidences=evidences, fraud=fraud, consistency=consistency
        )
        tracer.store = store
        # The arbiter only ever sees a revalidated snapshot (SPEC-00 §6).
        snapshot = EvidenceStore.model_validate_json(store.model_dump_json())

        started = time.perf_counter()
        verdict = decide(snapshot, upstream, self.explainer)
        tracer.add(
            "arbiter", "ok", started, detail=f"{verdict.rule} {verdict.decision.route.value}"
        )

        started = time.perf_counter()
        letter = render_letter(verdict, snapshot)
        tracer.add("letter", "ok", started)

        return ClaimOutcome(
            claim_id=claim_id,
            decision=verdict.decision,
            fraud_risk=verdict.fraud_risk,
            rule=verdict.rule,
            store=store,
            letter=letter,
            trace=tracer.steps,
            specialist_errors=errors,
        )

    def _failed(
        self,
        claim_id: str,
        errors: list[SpecialistError],
        tracer: _Tracer,
        store: EvidenceStore | None,
    ) -> ClaimOutcome:
        """Rule RX: an internal step failed; no decision, no citation, human review."""
        states = list(dict.fromkeys([*_states(errors), ErrorState.NEEDS_HUMAN_REVIEW]))
        decision = Decision(
            claim_id=claim_id,
            decision=CoverageDecision.UNDETERMINED,
            route=Route.HUMAN_REVIEW,
            fraud_score=0.0,
            eligible_amount_eur=None,
            citations=[],
            confidence=0.0,
            needs_human_review=True,
            explanation=(
                "Une étape du traitement automatique a échoué : aucune décision n'est prise, "
                "le dossier est transmis en revue humaine."
            ),
            error_states=states,
        )
        letter = (
            f"Objet : votre déclaration de sinistre {claim_id}\n\n"
            "Votre dossier est transmis à un gestionnaire pour examen. "
            "Il vous contactera prochainement.\n"
        )
        return ClaimOutcome(
            claim_id=claim_id,
            decision=decision,
            fraud_risk="unknown",
            rule="RX",
            store=store,
            letter=letter,
            trace=tracer.steps,
            specialist_errors=errors,
        )

    def _rejected(
        self, claim_id: str, errors: list[SpecialistError], tracer: _Tracer
    ) -> ClaimOutcome:
        states = _states(errors) or [ErrorState.INVALID_INPUT]
        decision = Decision(
            claim_id=claim_id,
            decision=CoverageDecision.UNDETERMINED,
            route=Route.HUMAN_REVIEW,
            fraud_score=0.0,
            eligible_amount_eur=None,
            citations=[],
            confidence=0.0,
            needs_human_review=True,
            explanation=(
                "Le dossier n'a pas pu être lu ou validé : aucune décision n'est prise, il est "
                "transmis en revue humaine."
            ),
            error_states=states,
        )
        letter = (
            f"Objet : votre déclaration de sinistre {claim_id}\n\n"
            "Votre dossier est incomplet ou illisible. Un gestionnaire vous contactera.\n"
        )
        return ClaimOutcome(
            claim_id=claim_id,
            decision=decision,
            fraud_risk="unknown",
            rule="R0",
            store=None,
            letter=letter,
            trace=tracer.steps,
            specialist_errors=errors,
        )

    async def process_dataset(self, dataset_dir: Path) -> list[ClaimOutcome]:
        policies = load_policies(dataset_dir / "policies.json")
        raw_claims = json.loads((dataset_dir / "claims.json").read_text(encoding="utf-8"))
        if not isinstance(raw_claims, list):
            raise ValueError("claims.json doit contenir une liste de dossiers")
        taken = {cid for raw in raw_claims if (cid := _declared_id(raw))}
        outcomes = []
        for position, raw in enumerate(raw_claims, start=1):
            fallback = f"SANS-ID-{position:03d}"
            if _declared_id(raw) is None:
                # Never collide with a declared id nor with an earlier fallback (SPEC-09 §3).
                base, k = fallback, 1
                while fallback in taken:
                    k += 1
                    fallback = f"{base}-{k}"
                taken.add(fallback)
            claim_id = _declared_id(raw) or fallback
            try:
                outcome = await self.process(raw, dataset_dir, policies, fallback)
            except Exception as exc:  # last-resort isolation: one claim never stops the batch
                tracer = _Tracer(claim_id)
                tracer.add("ingest", "error", time.perf_counter(), detail=type(exc).__name__)
                for step in _AFTER_INGEST:
                    tracer.add(step, "skipped", time.perf_counter())
                outcome = self._failed(claim_id, [], tracer, None)
            outcomes.append(outcome)
        return outcomes


def contract_index_for(dataset_dir: Path) -> ContractIndex:
    contracts = sorted((dataset_dir / "contracts").glob("*.md"))
    if not contracts:
        return ContractIndex()
    return ContractIndex.from_markdown(contracts[0])


__all__ = [
    "ClaimOutcome",
    "FraudScorer",
    "NoFraudModel",
    "Pipeline",
    "StepTrace",
    "contract_index_for",
    "decide",
    "default_fraud_scorer",
]
