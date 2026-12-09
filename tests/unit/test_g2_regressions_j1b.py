"""G2 round-1 regressions for T-06, T-08 and T-09 (reviews/T-0x-G2-codex.md).

The acceptance tests are frozen after G1: every scenario reproduced by the reviewer is
pinned here instead.
"""

from __future__ import annotations

import asyncio
import json
import shutil
from pathlib import Path
from typing import Any

import pytest

import vericlaim.orchestrator as orchestrator
from tests.fixtures.stores import (
    CONTRACT,
    DATASET,
    FakeDocumentSpecialist,
    estimate_evidences,
    kit_raw,
    kit_store,
    with_fraud,
)
from vericlaim.agents.contract_rag import ContractIndex, ContractSpecialist
from vericlaim.agents.form import FormSpecialist
from vericlaim.arbiter import decide
from vericlaim.arbiter.citations import validate_citations
from vericlaim.cli import main
from vericlaim.consistency import audit
from vericlaim.contracts import (
    CoverageDecision,
    Decision,
    ErrorState,
    Evidence,
    EvidenceStore,
    Route,
    SourceType,
)
from vericlaim.ingest import load_policies
from vericlaim.letter import render_letter
from vericlaim.orchestrator import Pipeline


def _ev(evidence_id: str, source: SourceType, **attributes: Any) -> Evidence:
    return Evidence(
        evidence_id=evidence_id,
        source_type=source,
        claim="Preuve de test.",
        confidence=0.9,
        attributes=attributes,
    )


def _amounts(declared: Any, estimate: Any) -> list[Evidence]:
    return [
        _ev("ev-form-declared-amount", SourceType.FORM, amount_eur=declared),
        _ev("ev-pdf-estimate-amount", SourceType.PDF, amount_eur=estimate),
    ]


def _replace(store: EvidenceStore, evidence_id: str, **attributes: Any) -> EvidenceStore:
    evidences = [
        e.model_copy(update={"attributes": {**e.attributes, **attributes}})
        if e.evidence_id == evidence_id
        else e
        for e in store.evidences
    ]
    return EvidenceStore.model_validate_json(
        store.model_copy(update={"evidences": evidences}).model_dump_json()
    )


# ------------------------------------------------------------------- T-06


def test_t06_thresholds_are_exact_at_the_boundaries() -> None:
    report, findings = audit(_amounts(2.40, 3))  # exactly 20 %
    assert report.status == "ambiguous"
    assert [f.code for f in findings] == ["amount_gap"]
    assert findings[0].message == "Montant déclaré 2.4 EUR contre 3 EUR au devis (écart 20 %)."

    report, findings = audit(_amounts(1.05, 1))  # exactly 5 %
    assert report.status == "consistent"
    assert findings == []


@pytest.mark.parametrize("declared", [1e308, 10**400])
def test_t06_huge_amounts_never_overflow(declared: Any) -> None:
    report, findings = audit(_amounts(declared, 1))
    assert report.status == "inconsistent"
    assert [f.code for f in findings] == ["amount_mismatch"]


def test_t06_image_without_recognised_severity_is_not_compared() -> None:
    quote = _ev("ev-pdf-estimate-zone", SourceType.PDF, zone="portière")
    for attributes in ({"zone": "pavillon"}, {"zone": "pavillon", "severity": "inconnue"}):
        report, findings = audit([quote, _ev("ev-image-a", SourceType.IMAGE, **attributes)])
        assert report.status == "consistent", attributes
        assert findings == []


# ------------------------------------------------------------------- T-08


def test_t08_unpublishable_exclusion_clause_falls_back_to_review() -> None:
    base = kit_store("CLM-SYN-004")
    evidences = [e for e in base.evidences if e.evidence_id != "ev-contract-c-02"]
    evidences.append(
        _ev("ev-contract-c-123", SourceType.CONTRACT, clause_id="C-123", polarity="exclusion")
    )
    store = base.model_copy(update={"evidences": evidences})
    res = decide(store)
    assert res.decision.route is Route.HUMAN_REVIEW
    assert ErrorState.CITATION_INVALID in res.decision.error_states
    assert "C-123" not in res.decision.citations
    assert "C-123" not in res.decision.explanation
    assert validate_citations(res.decision.citations, store) == []


class _Returns:
    def __init__(self, answer: Any) -> None:
        self.answer = answer
        self.calls = 0

    def explain(self, draft: Decision, store: EvidenceStore) -> Any:
        self.calls += 1
        return self.answer


@pytest.mark.parametrize(
    "answer",
    [("Résultat expérimental", None), (123, ["C-01"]), "texte seul", None, ("a", "b", "c")],
)
def test_t08_malformed_explainer_answer_falls_back_to_template(answer: Any) -> None:
    store = kit_store("CLM-SYN-001")
    ref = decide(store)
    explainer = _Returns(answer)
    res = decide(store, explainer=explainer)
    assert explainer.calls == 3
    assert res.decision.explanation == ref.decision.explanation
    assert ErrorState.CITATION_INVALID not in res.decision.error_states


def test_t08_free_text_is_never_published_with_a_fraud_signal() -> None:
    store = with_fraud(kit_store("CLM-SYN-001"), 0.5)
    ref = decide(store)
    text = "Le score établit la culpabilité de l'assuré."
    res = decide(store, explainer=_Returns((text, list(ref.decision.citations))))
    assert res.rule == "R6"
    assert res.decision.explanation == ref.decision.explanation

    # Even without any fraud signal, the wording guard still rejects the sentence.
    clean = kit_store("CLM-SYN-001")
    ref = decide(clean)
    res = decide(clean, explainer=_Returns((text, list(ref.decision.citations))))
    assert res.decision.explanation == ref.decision.explanation


def test_t08_huge_estimate_amount_routes_to_review_without_overflow() -> None:
    store = _replace(kit_store("CLM-SYN-001"), "ev-pdf-estimate-amount", amount_eur=10**400)
    res = decide(store)
    assert res.rule == "R3"
    assert res.decision.route is Route.HUMAN_REVIEW
    render_letter(res, store)


def test_t08_unusable_deductible_routes_to_review_and_letter_renders() -> None:
    store = _replace(
        kit_store("CLM-SYN-001"), "ev-policy-deductible", deductible_eur="indisponible"
    )
    res = decide(store)
    assert res.rule == "R1"
    assert res.decision.route is Route.HUMAN_REVIEW
    assert store.claim_id in render_letter(res, store)


def test_t08_letter_reads_the_cited_estimate_when_eligible_is_capped() -> None:
    base = kit_store("CLM-SYN-001")
    quotes = estimate_evidences("data/devis.txt", 1, amount_eur=100)
    evidences = [e for e in base.evidences if e.source_type is not SourceType.PDF] + quotes
    store = base.model_copy(update={"evidences": evidences})
    res = decide(store)
    assert res.rule == "R6"
    assert res.decision.eligible_amount_eur == 0
    letter = render_letter(res, store)
    assert "Montant du devis retenu : 100 EUR." in letter
    assert "Franchise prévue au contrat : 300 EUR." in letter
    assert "Montant pris en charge : 0 EUR." in letter


def test_t08_fraud_review_letter_keeps_neutral_clause_titles() -> None:
    store = kit_store("CLM-SYN-003")
    letter = render_letter(decide(store), store)
    assert "- C-01 (Collision damage)" in letter
    assert "fraud" not in letter.lower()


# ------------------------------------------------------------------- T-09


def _pipeline() -> Pipeline:
    index = ContractIndex.from_markdown(CONTRACT)
    return Pipeline(
        index, specialists=[FormSpecialist(), ContractSpecialist(index), FakeDocumentSpecialist()]
    )


def _dataset(tmp_path: Path, rows: list[Any]) -> Path:
    shutil.copytree(DATASET, tmp_path / "synthetic-dataset")
    shutil.copytree(DATASET.parent / "sample-claim", tmp_path / "sample-claim")
    dataset = tmp_path / "synthetic-dataset"
    (dataset / "claims.json").write_text(json.dumps(rows), encoding="utf-8")
    return dataset


def test_t09_non_object_rows_do_not_stop_the_batch(tmp_path: Path) -> None:
    dataset = _dataset(tmp_path, [None, [], 3, kit_raw("CLM-SYN-001")])
    outcomes = asyncio.run(_pipeline().process_dataset(dataset))
    assert [o.rule for o in outcomes[:3]] == ["R0", "R0", "R0"]
    assert all(ErrorState.INVALID_INPUT in o.decision.error_states for o in outcomes[:3])
    assert outcomes[3].claim_id == "CLM-SYN-001"
    assert outcomes[3].decision.decision is CoverageDecision.COVERED


def test_t09_a_failing_business_step_still_yields_an_outcome(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*args: Any, **kwargs: Any) -> Any:
        raise OverflowError("simulated")

    monkeypatch.setattr(orchestrator, "audit", boom)
    dataset = _dataset(tmp_path, [kit_raw("CLM-SYN-001"), kit_raw("CLM-SYN-004")])
    outcomes = asyncio.run(_pipeline().process_dataset(dataset))
    assert len(outcomes) == 2
    for outcome in outcomes:
        assert outcome.rule == "RX"
        assert outcome.decision.route is Route.HUMAN_REVIEW
        assert outcome.decision.citations == []
        assert ErrorState.NEEDS_HUMAN_REVIEW in outcome.decision.error_states
        steps = [(t.step, t.status) for t in outcome.trace[-4:]]
        assert steps == [
            ("consistency", "error"),
            ("fraud", "skipped"),
            ("arbiter", "skipped"),
            ("letter", "skipped"),
        ]


def test_t09_malformed_explainer_does_not_break_process() -> None:
    index = ContractIndex.from_markdown(CONTRACT)
    pipeline = Pipeline(
        index,
        specialists=[FormSpecialist(), ContractSpecialist(index), FakeDocumentSpecialist()],
        explainer=_Returns(("Résultat expérimental", None)),
    )
    policies = load_policies(DATASET / "policies.json")
    outcome = asyncio.run(pipeline.process(kit_raw("CLM-SYN-001"), DATASET, policies))
    assert outcome.decision.decision is CoverageDecision.COVERED


def test_t09_cli_never_overwrites_a_claim_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(orchestrator, "DocumentSpecialist", FakeDocumentSpecialist, raising=False)
    valid = kit_raw("CLM-SYN-001")
    ids = ["LOT-A--003", "LOT-A", "LOT-A", "summary", "../evil"]
    dataset = _dataset(tmp_path, [{**valid, "claim_id": cid} for cid in ids])
    out = tmp_path / "out"

    assert main(["run", str(dataset), "--out", str(out)]) == 0

    files = sorted(p.name for p in out.iterdir())
    assert len(files) == len(ids) + 1, files
    assert "summary.json" in files
    summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    assert [row["claim_id"] for row in summary] == ids
    assert len({row["file"] for row in summary}) == len(ids)
    assert all(row["file"] != "summary.json" for row in summary)
    assert not (tmp_path / "evil.json").exists()

    # A non-empty output directory is refused unless --overwrite is given.
    assert main(["run", str(dataset), "--out", str(out)]) == 2
    assert main(["run", str(dataset), "--out", str(out), "--overwrite"]) == 0


# ------------------------------------------------------------------- G2 round 2


def test_t06_r2_huge_percentage_is_capped_not_converted() -> None:
    report, findings = audit(_amounts(10**4299, 1))
    assert report.status == "inconsistent"
    assert findings[0].message.endswith("(écart > 1000000 %).")


def test_t06_r2_threshold_is_exact_for_long_integers() -> None:
    _, findings = audit(_amounts(12 * 10**61 + 1, 10**62))  # just above 20 %
    assert [f.code for f in findings] == ["amount_mismatch"]


def test_t06_r2_display_ignores_the_callers_decimal_context() -> None:
    import decimal

    with decimal.localcontext(decimal.Context(prec=3)):
        _, findings = audit(_amounts(12345.67, 10000))
    assert findings[0].message.startswith("Montant déclaré 12345.67 EUR contre 10000 EUR")


@pytest.mark.parametrize(
    ("score", "signals"), [(0.2, ["Écart de montant à examiner"]), (0.0, ["signal"])]
)
def test_t08_r2_any_fraud_signal_closes_free_text(score: float, signals: list[str]) -> None:
    from vericlaim.contracts import FraudAssessment

    base = kit_store("CLM-SYN-001")
    store = base.model_copy(update={"fraud": FraudAssessment(score=score, signals=signals)})
    ref = decide(store)
    assert ref.rule == "R6"
    text = "Le score montre que l'assuré a menti."
    res = decide(store, explainer=_Returns((text, list(ref.decision.citations))))
    assert res.decision.explanation == ref.decision.explanation


def test_t08_r2_letter_title_guard_ignores_accents() -> None:
    store = _replace(kit_store("CLM-SYN-003"), "ev-contract-c-01", title="Dossier súspéct")
    letter = render_letter(decide(store), store)
    assert "- C-01\n" in letter
    assert "súspéct" not in letter


def test_t09_r2_ingest_failure_yields_outcome_and_batch_continues(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = orchestrator.ingest_claim
    calls = {"n": 0}

    def flaky_ingest(*args: Any, **kwargs: Any) -> Any:
        calls["n"] += 1
        if calls["n"] == 1:
            raise FileNotFoundError("attachment vanished")
        return real(*args, **kwargs)

    monkeypatch.setattr(orchestrator, "ingest_claim", flaky_ingest)
    dataset = _dataset(tmp_path, [kit_raw("CLM-SYN-001"), kit_raw("CLM-SYN-004")])
    outcomes = asyncio.run(_pipeline().process_dataset(dataset))
    assert [o.rule for o in outcomes] == ["R0", "R2"]
    assert ErrorState.EXTRACTION_FAILED in outcomes[0].decision.error_states
    assert outcomes[0].trace[0].status == "extraction_failed"


def test_t09_r2_process_failure_is_isolated_per_claim(tmp_path: Path) -> None:
    pipeline = _pipeline()
    real = pipeline.process
    calls = {"n": 0}

    async def flaky_process(*args: Any, **kwargs: Any) -> Any:
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("unexpected")
        return await real(*args, **kwargs)

    pipeline.process = flaky_process  # type: ignore[method-assign]
    dataset = _dataset(tmp_path, [kit_raw("CLM-SYN-001"), kit_raw("CLM-SYN-004")])
    outcomes = asyncio.run(pipeline.process_dataset(dataset))
    assert [o.claim_id for o in outcomes] == ["CLM-SYN-001", "CLM-SYN-004"]
    assert outcomes[0].rule == "RX"
    assert outcomes[1].rule == "R2"


def test_t09_r2_cli_reserves_the_output_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from vericlaim.cli import LOCK

    monkeypatch.setattr(orchestrator, "DocumentSpecialist", FakeDocumentSpecialist, raising=False)
    dataset = _dataset(tmp_path, [kit_raw("CLM-SYN-001")])
    out = tmp_path / "out"
    out.mkdir()
    (out / LOCK).touch()  # another run holds the directory
    assert main(["run", str(dataset), "--out", str(out)]) == 2
    assert main(["run", str(dataset), "--out", str(out), "--overwrite"]) == 2
    assert [p.name for p in out.iterdir()] == [LOCK]

    (out / LOCK).unlink()
    assert main(["run", str(dataset), "--out", str(out)]) == 0
    assert not (out / LOCK).exists()


def test_t09_r2_long_ids_get_bounded_file_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(orchestrator, "DocumentSpecialist", FakeDocumentSpecialist, raising=False)
    valid = kit_raw("CLM-SYN-001")
    long_id = "X" * 256
    dataset = _dataset(tmp_path, [{**valid, "claim_id": long_id}, valid])
    out = tmp_path / "out"
    assert main(["run", str(dataset), "--out", str(out)]) == 0
    summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    assert summary[0]["claim_id"] == long_id
    assert len(summary[0]["file"]) <= 100
    reloaded = json.loads((out / summary[0]["file"]).read_text(encoding="utf-8"))
    assert reloaded["claim_id"] == long_id
    assert summary[1]["file"] == "CLM-SYN-001.json"
