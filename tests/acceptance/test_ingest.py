"""Acceptance tests for SPEC-01 (ingestion and validation). One test per AC."""

from __future__ import annotations

import builtins
import copy
import json
import shutil
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from vericlaim.contracts import Policy
from vericlaim.ingest import (
    IngestResult,
    ingest_claim,
    ingest_dataset,
    load_policies,
)

SAMPLE_FILES = (
    "damage-left-side.svg",
    "damage-front-bumper.svg",
    "damage-rear-view.svg",
    "repair-estimate.txt",
)


# --------------------------------------------------------------------------- helpers


def _kit_claim(data_dir: Path, claim_id: str) -> dict[str, Any]:
    claims = json.loads((data_dir / "synthetic-dataset" / "claims.json").read_text("utf-8"))
    return copy.deepcopy(next(c for c in claims if c["claim_id"] == claim_id))


def _kit_policies(data_dir: Path) -> dict[str, Policy]:
    """Independent of the code under test: validated straight from policies.json."""
    rows = json.loads((data_dir / "synthetic-dataset" / "policies.json").read_text("utf-8"))
    return {row["policy_id"]: Policy.model_validate(row) for row in rows}


@pytest.fixture
def workdir(tmp_path: Path, data_dir: Path) -> Path:
    """tmp_path/files holds copies of the kit attachments; tmp_path/case is the base_dir."""
    files = tmp_path / "files"
    files.mkdir()
    for name in SAMPLE_FILES:
        shutil.copy(data_dir / "sample-claim" / name, files / name)
    (tmp_path / "case").mkdir()
    return tmp_path


def _ingest(raw: dict[str, Any], work: Path, data_dir: Path) -> IngestResult:
    return ingest_claim(
        raw,
        base_dir=work / "case",
        policies=_kit_policies(data_dir),
        allowed_root=work,
    )


def _with_attachments(raw: dict[str, Any], attachments: list[str]) -> dict[str, Any]:
    raw = copy.deepcopy(raw)
    raw["attachments"] = attachments
    return raw


def _states(result: IngestResult) -> list[str]:
    return [str(e.state.value if hasattr(e.state, "value") else e.state) for e in result.errors]


def _status_of(result: IngestResult, path: str) -> str:
    return next(a.status for a in result.attachments if a.path == path)


# --------------------------------------------------------------------------- AC-1..AC-4


def test_ac1_dataset_four_usable_results_with_policy(data_dir: Path) -> None:
    results = ingest_dataset(data_dir / "synthetic-dataset")
    assert len(results) == 4
    assert all(r.usable for r in results)
    ids = [r.context.policy.policy_id for r in results if r.context and r.context.policy]
    assert ids == [f"POL-SYN-AUTO-00{n}" for n in range(1, 5)]


def test_load_policies_reads_kit_policies(data_dir: Path) -> None:
    loaded = load_policies(data_dir / "synthetic-dataset" / "policies.json")
    assert loaded == _kit_policies(data_dir)


def test_ac2_clm_syn_001_two_ok_attachments_no_error(data_dir: Path) -> None:
    raw = _kit_claim(data_dir, "CLM-SYN-001")
    result = ingest_claim(
        raw,
        base_dir=data_dir / "synthetic-dataset",
        policies=_kit_policies(data_dir),
    )
    assert result.usable
    assert [(a.kind, a.status) for a in result.attachments] == [("image", "ok"), ("text", "ok")]
    assert result.missing_documents == []
    assert result.errors == []


def test_ac3_clm_syn_002_missing_repair_document_needs_review(data_dir: Path) -> None:
    result = ingest_claim(
        _kit_claim(data_dir, "CLM-SYN-002"),
        base_dir=data_dir / "synthetic-dataset",
        policies=_kit_policies(data_dir),
    )
    assert result.missing_documents == ["repair_document"]
    assert _states(result) == ["needs_human_review"]


def test_ac4_clm_syn_004_image_not_required_for_mechanical_failure(data_dir: Path) -> None:
    result = ingest_claim(
        _kit_claim(data_dir, "CLM-SYN-004"),
        base_dir=data_dir / "synthetic-dataset",
        policies=_kit_policies(data_dir),
    )
    assert result.missing_documents == []
    assert result.errors == []


# --------------------------------------------------------------------------- AC-5


def test_ac5_format_b_sample_claim_policy_absent(data_dir: Path) -> None:
    sample = data_dir / "sample-claim"
    raw = json.loads((sample / "claim.json").read_text("utf-8"))
    result = ingest_claim(raw, base_dir=sample, policies={})
    assert result.usable
    ctx = result.context
    assert ctx is not None
    assert ctx.claim.policy_id == "POL-SYN-001"
    assert ctx.claim.estimated_amount_eur == 1850
    assert ctx.claim.declared_at == datetime(2026, 11, 18, 9, 30, tzinfo=UTC)
    expected_pairs = [
        ("damage-left-side.svg", "image"),
        ("damage-front-bumper.svg", "image"),
        ("damage-rear-view.svg", "image"),
        ("repair-estimate.txt", "text"),
    ]
    assert [(a.path, a.kind) for a in result.attachments] == expected_pairs
    assert [(a.path, a.kind) for a in ctx.claim.attachments] == expected_pairs
    assert [a.status for a in result.attachments] == ["ok"] * 4
    assert ctx.policy is None
    policy_errors = [e for e in result.errors if e.state == "invalid_input"]
    assert len(policy_errors) == 1
    assert "POL-SYN-001" in policy_errors[0].message


def _format_b_with_full_policy(data_dir: Path, deductible: float) -> dict[str, Any]:
    raw = json.loads((data_dir / "sample-claim" / "claim.json").read_text("utf-8"))
    raw["policy"] = {
        "policy_id": "POL-SYN-001",
        "product": "auto-premium",
        "effective_from": "2026-01-01",
        "effective_to": "2026-12-31",
        "coverage": ["collision_damage"],
        "deductible_eur": deductible,
    }
    return raw


def test_ac15_embedded_full_policy_used_and_policies_take_priority(data_dir: Path) -> None:
    sample = data_dir / "sample-claim"
    raw = _format_b_with_full_policy(data_dir, deductible=300)

    # (a) absent from `policies`: the complete embedded policy is used, no policy error
    r_a = ingest_claim(raw, base_dir=sample, policies={})
    assert r_a.context is not None
    assert r_a.context.policy is not None
    assert r_a.context.policy == Policy.model_validate(raw["policy"])
    assert [e for e in r_a.errors if e.state == "invalid_input"] == []

    # (b) same policy_id in `policies` with a different deductible: `policies` wins
    provided = Policy.model_validate(
        {
            "policy_id": "POL-SYN-001",
            "product": "auto-standard",
            "effective_from": "2026-01-01",
            "effective_to": "2026-12-31",
            "coverage": ["collision_damage"],
            "deductible_eur": 999,
        }
    )
    r_b = ingest_claim(raw, base_dir=sample, policies={"POL-SYN-001": provided})
    assert r_b.context is not None
    assert r_b.context.policy is not None
    assert r_b.context.policy == provided


# --------------------------------------------------------------------------- AC-6..AC-8


def test_ac6_missing_repair_file_removed_from_claim(workdir: Path, data_dir: Path) -> None:
    raw = _with_attachments(
        _kit_claim(data_dir, "CLM-SYN-001"),
        ["../files/damage-left-side.svg", "../files/does-not-exist.txt"],
    )
    result = _ingest(raw, workdir, data_dir)
    assert result.usable
    assert _status_of(result, "../files/does-not-exist.txt") == "missing"
    invalid = [e for e in result.errors if e.state == "invalid_input"]
    assert [e.source_ref for e in invalid] == ["../files/does-not-exist.txt"]
    assert result.context is not None
    assert [a.path for a in result.context.claim.attachments] == ["../files/damage-left-side.svg"]
    assert result.missing_documents == ["repair_document"]
    assert "needs_human_review" in _states(result)


def test_ac16_collision_with_estimate_but_no_image(workdir: Path, data_dir: Path) -> None:
    raw = _kit_claim(data_dir, "CLM-SYN-001")
    raw["incident"]["type"] = "collision"
    raw = _with_attachments(raw, ["../files/repair-estimate.txt"])
    result = _ingest(raw, workdir, data_dir)
    assert result.usable
    assert result.missing_documents == ["damage_image"]
    assert _states(result) == ["needs_human_review"]


def test_ac7_empty_and_unsupported_attachments(workdir: Path, data_dir: Path) -> None:
    (workdir / "files" / "empty.txt").write_bytes(b"")
    (workdir / "files" / "report.docx").write_bytes(b"PK not read")
    declared = ["../files/empty.txt", "../files/report.docx", "../files/damage-left-side.svg"]
    result = _ingest(
        _with_attachments(_kit_claim(data_dir, "CLM-SYN-001"), declared), workdir, data_dir
    )
    assert sorted((a.path, a.status) for a in result.attachments) == [
        ("../files/damage-left-side.svg", "ok"),
        ("../files/empty.txt", "empty"),
        ("../files/report.docx", "unsupported"),
    ]
    invalid = [e for e in result.errors if e.state == "invalid_input"]
    assert sorted(e.source_ref or "" for e in invalid) == [
        "../files/empty.txt",
        "../files/report.docx",
    ]
    assert result.usable
    assert result.context is not None
    assert [a.path for a in result.context.claim.attachments] == ["../files/damage-left-side.svg"]


def test_ac8_path_outside_root_is_rejected(workdir: Path, data_dir: Path) -> None:
    evil = "../../../../etc/hosts"
    declared = ["../files/damage-left-side.svg", "../files/repair-estimate.txt", evil]
    result = _ingest(
        _with_attachments(_kit_claim(data_dir, "CLM-SYN-001"), declared), workdir, data_dir
    )
    assert _status_of(result, evil) == "outside_root"
    assert any(e.state == "invalid_input" and e.source_ref == evil for e in result.errors)
    assert result.context is not None
    assert evil not in [a.path for a in result.context.claim.attachments]


# --------------------------------------------------------------------------- AC-9


def _no_incident(raw: dict[str, Any]) -> None:
    del raw["incident"]


def _bad_date(raw: dict[str, Any]) -> None:
    raw["incident"]["date"] = "2026-13-45"


def _negative_amount(raw: dict[str, Any]) -> None:
    raw["estimated_amount_eur"] = -10


@pytest.mark.parametrize(
    ("mutate", "field_hint"),
    [
        pytest.param(_no_incident, "incident", id="missing-incident"),
        pytest.param(_bad_date, "date", id="invalid-date"),
        pytest.param(_negative_amount, "estimated_amount_eur", id="negative-amount"),
    ],
)
def test_ac9_unnormalisable_claim_yields_invalid_input(
    mutate: Callable[[dict[str, Any]], None], field_hint: str, data_dir: Path
) -> None:
    raw = _kit_claim(data_dir, "CLM-SYN-001")
    mutate(raw)
    result = ingest_claim(
        raw, base_dir=data_dir / "synthetic-dataset", policies=_kit_policies(data_dir)
    )
    assert result.context is None
    assert result.usable is False
    assert _states(result) == ["invalid_input"]
    assert field_hint in result.errors[0].message


# --------------------------------------------------------------------------- AC-10, AC-11


def test_ac10_unknown_policy_id(data_dir: Path) -> None:
    raw = _kit_claim(data_dir, "CLM-SYN-001")
    raw["policy_id"] = "POL-UNKNOWN-999"
    result = ingest_claim(
        raw, base_dir=data_dir / "synthetic-dataset", policies=_kit_policies(data_dir)
    )
    assert result.usable
    assert result.context is not None
    assert result.context.policy is None
    assert any(e.state == "invalid_input" and "POL-UNKNOWN-999" in e.message for e in result.errors)


def test_ac11_out_of_domain_incident_type_and_domain_home(data_dir: Path) -> None:
    ds = data_dir / "synthetic-dataset"
    raw = _kit_claim(data_dir, "CLM-SYN-001")
    raw["incident"]["type"] = "house_fire"
    r1 = ingest_claim(raw, base_dir=ds, policies=_kit_policies(data_dir))
    assert r1.usable
    assert any(e.state == "needs_human_review" and "hors domaine" in e.message for e in r1.errors)

    sample = data_dir / "sample-claim"
    raw_b = json.loads((sample / "claim.json").read_text("utf-8"))
    raw_b["domain"] = "home"
    r2 = ingest_claim(raw_b, base_dir=sample, policies={})
    assert r2.usable
    assert any(e.state == "needs_human_review" and "hors domaine" in e.message for e in r2.errors)


# --------------------------------------------------------------------------- AC-12


def test_ac12_dataset_isolation_invalid_claim_does_not_block_others(
    tmp_path: Path, data_dir: Path
) -> None:
    ds = tmp_path / "ds"
    ds.mkdir()
    files = tmp_path / "files"
    files.mkdir()
    for name in SAMPLE_FILES:
        shutil.copy(data_dir / "sample-claim" / name, files / name)
    shutil.copy(data_dir / "synthetic-dataset" / "policies.json", ds / "policies.json")
    claims = [
        _with_attachments(
            _kit_claim(data_dir, cid),
            ["../files/damage-left-side.svg", "../files/repair-estimate.txt"],
        )
        for cid in ("CLM-SYN-001", "CLM-SYN-002", "CLM-SYN-003")
    ]
    claims[1]["incident"]["date"] = "2026-13-45"
    (ds / "claims.json").write_text(json.dumps(claims), encoding="utf-8")

    results = ingest_dataset(ds)
    assert [r.claim_id for r in results] == ["CLM-SYN-001", "CLM-SYN-002", "CLM-SYN-003"]
    assert results[0].usable
    assert not results[1].usable
    assert "invalid_input" in _states(results[1])
    assert results[2].usable


# --------------------------------------------------------------------------- AC-13


def test_ac13_attachment_content_is_never_read(
    workdir: Path, data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    raw = _with_attachments(
        _kit_claim(data_dir, "CLM-SYN-001"),
        ["../files/damage-left-side.svg", "../files/repair-estimate.txt"],
    )
    policies = _kit_policies(data_dir)  # all JSON loaded before patching
    files_dir = (workdir / "files").resolve()

    def _is_attachment(p: object) -> bool:
        try:
            return Path(str(p)).resolve().parent == files_dir
        except OSError:
            return False

    real_read_bytes = Path.read_bytes
    real_read_text = Path.read_text
    real_open = builtins.open
    real_path_open = Path.open

    def no_read_bytes(self: Path) -> bytes:
        if _is_attachment(self):
            raise AssertionError(f"ingest read the content of {self}")
        return real_read_bytes(self)

    def no_read_text(self: Path, *args: Any, **kwargs: Any) -> str:
        if _is_attachment(self):
            raise AssertionError(f"ingest read the content of {self}")
        return real_read_text(self, *args, **kwargs)

    def no_open(file: Any, mode: str = "r", *args: Any, **kwargs: Any) -> Any:
        if _is_attachment(file) and not any(c in mode for c in "wax+"):
            raise AssertionError(f"ingest opened {file} for reading")
        return real_open(file, mode, *args, **kwargs)

    def no_path_open(self: Path, mode: str = "r", *args: Any, **kwargs: Any) -> Any:
        if _is_attachment(self) and not any(c in mode for c in "wax+"):
            raise AssertionError(f"ingest opened {self} for reading")
        return real_path_open(self, mode, *args, **kwargs)

    monkeypatch.setattr(Path, "read_bytes", no_read_bytes)
    monkeypatch.setattr(Path, "open", no_path_open)
    monkeypatch.setattr(Path, "read_text", no_read_text)
    monkeypatch.setattr(builtins, "open", no_open)

    result = ingest_claim(raw, base_dir=workdir / "case", policies=policies, allowed_root=workdir)
    assert result.usable
    assert [a.status for a in result.attachments] == ["ok", "ok"]


@pytest.mark.parametrize(
    ("description", "expected_type", "out_of_domain"),
    [
        pytest.param(None, "collision", False, id="sample-claim-choc"),
        pytest.param("Panne moteur sur autoroute", "mechanical_failure", False, id="panne"),
        pytest.param("Evenement inexplique", "unknown", True, id="inconnu"),
        pytest.param("Grêle sur le capot", "natural_event", False, id="accents"),
        pytest.param("Choc contre le pare-brise", "glass", False, id="priorite-dictionnaire"),
    ],
)
def test_ac14_incident_type_inferred_when_absent(
    data_dir: Path, description: str | None, expected_type: str, out_of_domain: bool
) -> None:
    base = data_dir / "sample-claim"
    raw = json.loads((base / "claim.json").read_text(encoding="utf-8"))
    assert "type" not in raw["incident"]
    if description is not None:
        raw["incident"]["description"] = description
    result = ingest_claim(raw, base_dir=base, policies={})
    assert result.context is not None
    assert result.context.claim.incident.type == expected_type
    hors = [e for e in result.errors if "hors domaine" in e.message]
    assert bool(hors) is out_of_domain
    if out_of_domain:
        assert [e.state for e in hors] == ["needs_human_review"]
    assert f"type d'incident déduit : {expected_type}" in result.warnings
