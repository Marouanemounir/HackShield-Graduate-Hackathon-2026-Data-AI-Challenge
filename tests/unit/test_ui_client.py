"""T-11 UI: API client and display helpers, run against the real API in-process."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from tests.fixtures.stores import DATASET
from ui.client import (
    ApiClient,
    contract_clause_ids,
    dashboard_counts,
    evidence_ids,
    fraud_text,
    kit_examples,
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


def test_citation_choices_come_from_the_claim_and_the_contract(client: ApiClient) -> None:
    clauses = contract_clause_ids(DATASET / "contracts" / "auto-policy-synthetic.md")
    assert "C-03" in clauses and "C-99" not in clauses and len(clauses) == len(set(clauses))

    example = _kit()["CLM-SYN-002"]
    assert client.submit(example.form, example.files).ok  # type: ignore[attr-defined]
    proofs = evidence_ids(client.evidence("CLM-SYN-002").body)
    assert "ev-form-attachments" in proofs and all(p.startswith("ev-") for p in proofs)
    assert evidence_ids({"claim_id": "X", "store": None}) == []


def test_app_renders_without_api(monkeypatch: pytest.MonkeyPatch) -> None:
    from streamlit.testing.v1 import AppTest

    monkeypatch.setenv("VERICLAIM_API_URL", "http://127.0.0.1:9")
    app = AppTest.from_file(str(Path(__file__).resolve().parents[2] / "ui" / "app.py"))
    app.run(timeout=60)

    assert not app.exception
    assert any("API injoignable" in e.value for e in app.error)


# --- T-11 UI review (reviews/T-11-ui-review-codex.md) --------------------------------------


def test_malformed_url_is_reported_not_raised() -> None:
    client = ApiClient.from_url("http://127.0.0.1:abc")
    result = client.claims()
    assert result.status == 0 and not result.ok and result.error == "invalid_url"


@pytest.mark.parametrize(
    ("content", "content_type"),
    [(b"<html>proxy</html>", "text/html"), (b'["a", "b"]', "application/json")],
)
def test_200_with_unusable_body_is_not_ok(content: bytes, content_type: str) -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=content, headers={"content-type": content_type})

    client = ApiClient(httpx.Client(base_url="http://api", transport=httpx.MockTransport(answer)))
    for result in (client.health(), client.claims(), client.claim("CLM-SYN-001")):
        assert not result.ok and result.error == "bad_response"


class _FakeApi:
    """Tiny HTTP server answering fixed (status, content-type, bytes) per path."""

    def __init__(self, routes: dict[str, tuple[int, str, bytes]]) -> None:
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        table = routes

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                status, ctype, body = table.get(
                    self.path, (404, "application/json", b'{"error":"not_found","message":"x"}')
                )
                self.send_response(status)
                self.send_header("content-type", ctype)
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args: object) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()


def _run_app(monkeypatch: pytest.MonkeyPatch, url: str) -> Any:
    from streamlit.testing.v1 import AppTest

    monkeypatch.setenv("VERICLAIM_API_URL", url)
    app = AppTest.from_file(str(Path(__file__).resolve().parents[2] / "ui" / "app.py"))
    app.run(timeout=60)
    return app


def test_app_shows_detail_errors_and_survives_html_pages(
    client: ApiClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    example = _kit()["CLM-SYN-002"]
    assert client.submit(example.form, example.files).ok  # type: ignore[attr-defined]
    as_json = "application/json"
    detail = json.dumps(client.claim("CLM-SYN-002").body).encode()
    summaries = json.dumps(client.claims().body).encode()
    html = (200, "text/html", b"<html>proxy</html>")
    fake = _FakeApi(
        {
            "/health": (200, as_json, b'{"status":"ok","version":"0.1.0"}'),
            "/claims": (200, as_json, summaries),
            "/claims/CLM-SYN-002": (200, as_json, detail),
            "/claims/CLM-SYN-002/evidence": (
                404,
                as_json,
                b'{"error":"unknown_claim","message":"Dossier inconnu."}',
            ),
            "/claims/CLM-SYN-002/trace": (500, "text/html", b"<html>boom</html>"),
            "/claims/CLM-SYN-002/letter": html,
            "/review-queue": html,
        }
    )
    try:
        app = _run_app(monkeypatch, fake.url)
    finally:
        fake.close()

    assert not app.exception
    errors = " | ".join(e.value for e in app.error)
    assert "Erreur 404 — unknown_claim" in errors
    assert "Réponse non JSON" in errors
    assert not any("R0" in i.value for i in app.info)
    assert not any("DeltaGenerator" in c.value for c in app.caption)


def test_app_reports_a_malformed_url(monkeypatch: pytest.MonkeyPatch) -> None:
    app = _run_app(monkeypatch, "http://127.0.0.1:abc")

    assert not app.exception
    assert any("URL de l'API invalide" in e.value for e in app.error)
