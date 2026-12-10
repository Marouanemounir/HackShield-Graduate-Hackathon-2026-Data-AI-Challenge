"""T-11 UI: API client and display helpers, run against the real API in-process."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from tests.fixtures.stores import DATASET
from ui.client import (
    ApiClient,
    dashboard_counts,
    fraud_text,
    kit_examples,
    parse_citations,
    review_body,
)
from vericlaim.api import ApiSettings, create_app

SAMPLE = DATASET.parent / "sample-claim"


@pytest.fixture
def client(tmp_path: Path) -> ApiClient:
    return ApiClient(TestClient(create_app(ApiSettings(runs_dir=tmp_path / "runs"))))


def _kit() -> dict[str, object]:
    return {e.claim_id: e for e in kit_examples(DATASET / "claims.json", SAMPLE)}


def test_kit_examples_load_rows_and_existing_files() -> None:
    kit = _kit()
    assert list(kit) == ["CLM-SYN-001", "CLM-SYN-002", "CLM-SYN-003", "CLM-SYN-004"]
    names = [name for name, _ in kit["CLM-SYN-001"].files]  # type: ignore[attr-defined]
    assert names == ["damage-left-side.svg", "repair-estimate.txt"]


def test_submit_read_queue_and_review_through_the_api(client: ApiClient) -> None:
    kit = _kit()
    for claim_id in ("CLM-SYN-001", "CLM-SYN-002"):
        example = kit[claim_id]
        result = client.submit(example.form, example.files)  # type: ignore[attr-defined]
        assert result.status == 201, result.body

    detail = client.claim("CLM-SYN-001")
    assert detail.ok and detail.body["outcome"]["rule"] == "R6"
    assert client.evidence("CLM-SYN-001").body["store"] is not None
    assert client.trace("CLM-SYN-001").ok
    assert "CLM-SYN-001" in client.letter("CLM-SYN-001").body["letter"]
    assert [q["claim_id"] for q in client.review_queue().body] == ["CLM-SYN-002"]

    body = review_body(
        "gestionnaire-1", "undetermined", 999.0, "Pièce demandée au client.", ["C-03"]
    )
    assert body["eligible_amount_eur"] is None
    review = client.review("CLM-SYN-002", body)
    assert review.status == 201 and review.body["review_id"] == "rev-001"
    assert client.review_queue().body == []

    counts = dashboard_counts(client.claims().body)
    assert counts["route"] == {"automatic": 1, "human_review": 1}


def test_api_errors_are_returned_not_raised(client: ApiClient) -> None:
    missing = client.claim("CLM-NOPE-001")
    assert missing.status == 404 and missing.error == "unknown_claim"

    bad = client.review("CLM-NOPE-001", review_body("x", "undetermined", None, "court", ["C-03"]))
    assert bad.status == 422 and "rationale" in bad.message


def test_unreachable_api_gives_status_zero() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    client = ApiClient(httpx.Client(base_url="http://api", transport=httpx.MockTransport(refuse)))
    result = client.health()
    assert result.status == 0 and not result.ok and result.error == "api_unreachable"


def test_fraud_is_worded_as_a_signal_never_a_proof() -> None:
    text = fraud_text("high", ["amount_mismatch"])
    assert "Signal de fraude : élevé" in text and "pas une preuve" in text
    assert "preuve de fraude" not in text


def test_parse_citations_splits_and_deduplicates() -> None:
    assert parse_citations("C-03, ev-form-attachments\nC-03  C-01") == [
        "C-03",
        "ev-form-attachments",
        "C-01",
    ]


def test_app_renders_without_api(monkeypatch: pytest.MonkeyPatch) -> None:
    from streamlit.testing.v1 import AppTest

    monkeypatch.setenv("VERICLAIM_API_URL", "http://127.0.0.1:9")
    app = AppTest.from_file(str(Path(__file__).resolve().parents[2] / "ui" / "app.py"))
    app.run(timeout=60)

    assert not app.exception
    assert any("API injoignable" in e.value for e in app.error)
