"""Regression tests for the G2 round-1 findings on T-01, T-02 and T-05 (codex review)."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from vericlaim.agents.contract_rag import ContractIndex, ContractSpecialist, parse_clauses
from vericlaim.agents.form import FormSpecialist
from vericlaim.contracts import Claim, ClaimContext, Policy
from vericlaim.ingest import ingest_claim, ingest_dataset

DATASET = Path(__file__).resolve().parents[2] / "data" / "synthetic-dataset"
CONTRACT = DATASET / "contracts" / "auto-policy-synthetic.md"


def _claims() -> list[dict[str, Any]]:
    return json.loads((DATASET / "claims.json").read_text(encoding="utf-8"))


def _policies() -> dict[str, Policy]:
    raw = json.loads((DATASET / "policies.json").read_text(encoding="utf-8"))
    return {p["policy_id"]: Policy.model_validate(p) for p in raw}


# --- T-01 ---------------------------------------------------------------------------------


def test_t01_non_list_attachments_is_invalid_and_batch_continues(tmp_path: Path) -> None:
    claims = _claims()[:3]
    claims[1] = {**claims[1], "attachments": 42}
    (tmp_path / "claims.json").write_text(json.dumps(claims), encoding="utf-8")
    (tmp_path / "policies.json").write_bytes((DATASET / "policies.json").read_bytes())
    results = ingest_dataset(tmp_path)
    assert [r.claim_id for r in results] == [c["claim_id"] for c in claims]
    assert results[1].context is None
    assert any(e.state == "invalid_input" and "attachments" in e.message for e in results[1].errors)


def test_t01_attachment_entry_without_path_is_reported() -> None:
    raw = copy.deepcopy(_claims()[0])
    raw["attachments"] = [*raw["attachments"], {"type": "pdf"}]
    result = ingest_claim(raw, base_dir=DATASET, policies=_policies())
    assert result.usable
    assert len(result.attachments) == 2
    bad = [e for e in result.errors if e.source_ref == "claim#/attachments/2"]
    assert [e.state for e in bad] == ["invalid_input"]


def test_t01_embedded_policy_with_another_id_is_rejected() -> None:
    raw = copy.deepcopy(_claims()[0])  # policy_id POL-SYN-AUTO-001
    other = _policies()["POL-SYN-AUTO-002"].model_dump(mode="json")
    raw["policy"] = other
    result = ingest_claim(raw, base_dir=DATASET, policies={})
    assert result.context is not None
    assert result.context.policy is None
    assert any("contradictoires" in e.message for e in result.errors)


# --- T-02 ---------------------------------------------------------------------------------


async def test_t02_amount_sentences_are_not_rounded() -> None:
    raw = copy.deepcopy(_claims()[0])
    raw["estimated_amount_eur"] = 12345.67
    policy = _policies()["POL-SYN-AUTO-001"].model_copy(update={"deductible_eur": 10250.25})
    ctx = ClaimContext(claim=Claim.model_validate(raw), policy=policy, base_dir=DATASET)
    ev = {e.evidence_id: e for e in (await FormSpecialist().run(ctx)).evidences}
    assert "12345.67 EUR" in ev["ev-form-declared-amount"].claim
    assert "10250.25 EUR" in ev["ev-policy-deductible"].claim


# --- T-05 ---------------------------------------------------------------------------------


def test_t05_headings_inside_code_blocks_are_not_clauses() -> None:
    md = (
        "## Clause C-01 - Scope\nDamage is covered.\n\n```markdown\n## Clause C-99 - Example\n"
        "```\nStill part of C-01.\n"
    )
    clauses = parse_clauses(md)
    assert [c.clause_id for c in clauses] == ["C-01"]
    assert clauses[0].text.endswith("Still part of C-01.")


def test_t05_crlf_line_endings_are_preserved(tmp_path: Path) -> None:
    path = tmp_path / "crlf.md"
    path.write_bytes(b"## Clause C-01 - Scope\r\nLine one is covered.\r\nLine two.\r\n")
    clause = ContractIndex.from_markdown(path).clauses[0]
    assert clause.title == "Scope"
    assert clause.text == "Line one is covered.\r\nLine two."


class _FailsOnSecondQuery:
    """Steers dense retrieval to the 3rd clause (C-03), succeeds once on a query, then fails.

    With k=1 the hybrid top-1 of query 0 is C-03 while BM25 alone returns C-01, so a stale
    hybrid result labelled ``bm25`` is detectable.
    """

    def __init__(self) -> None:
        self.calls = 0

    def encode(self, texts: list[str]) -> list[list[float]]:
        self.calls += 1
        if self.calls == 1:  # the five clauses
            # C-03 dense first, C-01 dense last among non-excluded clauses (breaks the RRF tie).
            vectors = {0: [-1.0, 0.0], 2: [1.0, 0.0]}
            return [vectors.get(i, [0.0, 1.0]) for i in range(len(texts))]
        if self.calls == 2:  # first query
            return [[1.0, 0.0]]
        raise RuntimeError("encoder down")


async def test_t05_mid_claim_encoder_failure_recomputes_in_bm25() -> None:
    claim = Claim.model_validate(_claims()[0])
    ctx = ClaimContext(claim=claim, policy=None, base_dir=DATASET)
    flaky = ContractIndex.from_markdown(CONTRACT, _FailsOnSecondQuery())
    result = await ContractSpecialist(flaky, k=1).run(ctx)
    reference = await ContractSpecialist(ContractIndex.from_markdown(CONTRACT), k=1).run(ctx)
    assert "ev-contract-c-01" in {e.evidence_id for e in reference.evidences}
    assert {e.attributes["retrieval_mode"] for e in result.evidences} == {"bm25"}
    assert [e.model_dump() for e in result.evidences] == [
        e.model_dump() for e in reference.evidences
    ]


# --- G2 round 2 ------------------------------------------------------------------------


@pytest.mark.parametrize("marker", ["~~~", "```"])
def test_t05_fence_line_with_info_text_does_not_close_block(marker: str) -> None:
    md = (
        f"## Clause C-01 - Scope\nDamage is covered.\n{marker}text\n{marker}example\n"
        f"## Clause C-09 - Fake\n{marker}\nEnd of C-01.\n\n## Clause C-02 - Next\nC-02 body.\n"
    )
    clauses = {c.clause_id: c for c in parse_clauses(md)}
    assert sorted(clauses) == ["C-01", "C-02"]
    assert clauses["C-01"].text == (
        f"Damage is covered.\n{marker}text\n{marker}example\n## Clause C-09 - Fake\n{marker}\n"
        "End of C-01."
    )
    assert clauses["C-02"].text == "C-02 body."


def test_t05_lone_cr_line_endings(tmp_path: Path) -> None:
    path = tmp_path / "cr.md"
    path.write_bytes(b"## Clause C-01 - One\rBody one\rmore.\r## Clause C-02 - Two\rBody two.\r")
    clauses = ContractIndex.from_markdown(path).clauses
    assert [(c.clause_id, c.title, c.text) for c in clauses] == [
        ("C-01", "One", "Body one\rmore."),
        ("C-02", "Two", "Body two."),
    ]


def test_t05_retrieval_limits_come_from_config(monkeypatch: pytest.MonkeyPatch) -> None:
    import inspect

    import vericlaim.config as config

    search_k = inspect.signature(ContractIndex.search).parameters["k"].default
    assert search_k == config.CONTRACT_SEARCH_K
    index = ContractIndex.from_markdown(CONTRACT)
    assert ContractSpecialist(index).k == config.CONTRACT_TOP_K_PER_QUERY
    assert len(index.search("collision damage covered")) == config.CONTRACT_SEARCH_K


def test_t01_t02_repair_document_rule_comes_from_config(monkeypatch: pytest.MonkeyPatch) -> None:
    import vericlaim.agents.form as form_module
    import vericlaim.ingest as ingest_module

    raw = _claims()[0]  # image + repair-estimate.txt (kind "text")
    monkeypatch.setattr(ingest_module, "REPAIR_DOCUMENT_KINDS", frozenset({"pdf"}))
    monkeypatch.setattr(form_module, "REPAIR_DOCUMENT_KINDS", frozenset({"pdf"}))
    result = ingest_claim(raw, base_dir=DATASET, policies=_policies())
    assert result.missing_documents == ["repair_document"]
    assert result.context is not None
    ev = {e.evidence_id: e for e in form_module._form_evidences(result.context)}
    assert ev["ev-form-attachments"].attributes["has_repair_document"] is False
