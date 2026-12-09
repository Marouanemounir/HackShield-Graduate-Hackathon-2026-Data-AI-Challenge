"""REQ-9 en profondeur (revue G2 Codex r1) : les collections imbriquées sont immuables."""

from __future__ import annotations

import copy
import json
import pickle
from pathlib import Path

import pytest

from vericlaim.contracts import EvidenceStore, Policy


@pytest.fixture
def store(repo_root: Path) -> EvidenceStore:
    raw = json.loads(
        (repo_root / "data" / "sample-claim" / "expected-evidence-store.json").read_text("utf-8")
    )
    return EvidenceStore.model_validate(raw)


def test_nested_list_of_store_cannot_be_mutated(store: EvidenceStore) -> None:
    with pytest.raises(TypeError):
        store.evidences.append(store.evidences[0])
    with pytest.raises(TypeError):
        store.evidences[0] = store.evidences[1]
    with pytest.raises(TypeError):
        del store.evidences[0]
    with pytest.raises(TypeError):
        store.fraud.signals.clear()
    assert len(store.ids()) == len(store.evidences)


def test_nested_dict_attributes_cannot_be_mutated(store: EvidenceStore) -> None:
    attrs = store.evidences[0].attributes
    with pytest.raises(TypeError):
        attrs["incident_date"] = "2030-01-01"
    with pytest.raises(TypeError):
        attrs.pop("incident_date")
    with pytest.raises(TypeError):
        attrs.update({"x": 1})


def test_policy_coverage_cannot_be_mutated() -> None:
    policy = Policy(
        policy_id="POL-X",
        product="auto",
        effective_from="2026-01-01",
        effective_to="2026-12-31",
        coverage=["collision_damage"],
        deductible_eur=300,
    )
    with pytest.raises(TypeError):
        policy.coverage.append("theft")
    assert policy.coverage == ["collision_damage"]


def test_frozen_values_still_compare_copy_and_serialize(store: EvidenceStore) -> None:
    assert store.evidences[0].attributes == {"incident_date": "2026-11-17"}
    assert copy.deepcopy(store) == store
    assert pickle.loads(pickle.dumps(store)) == store
    assert EvidenceStore.model_validate_json(store.model_dump_json()) == store
