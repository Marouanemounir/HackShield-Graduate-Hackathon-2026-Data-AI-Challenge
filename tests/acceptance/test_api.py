"""SPEC-11 AC-1..AC-20: HTTP API of the pipeline and of the human review.

Conventions of this file:

* Every test builds its application itself with ``_client(settings)``: ``create_app`` is the
  unit under test, so it must be called inside the test body (a fixture would report an
  error at setup instead of a failure).
* Every submission goes through ``_post_parts`` and sends **all** parts through httpx's
  ``files=`` argument, the ``form`` part being ``("form", (None, text))`` (a plain text part).
  httpx falls back to urlencoded bodies when ``files`` is empty and ``data`` is used, so a
  submission without any attachment would otherwise not be multipart at all.
* Data: ``data/synthetic-dataset``, ``data/sample-claim`` and bytes generated here. Never
  ``eval/hidden/``.
"""

from __future__ import annotations

import ast
import importlib.util
import json
import logging
import re
import shutil
import sys
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

import vericlaim
import vericlaim.api
from tests.fixtures.stores import CONTRACT, DATASET, expected, kit_raw
from vericlaim.agents.contract_rag import ContractIndex
from vericlaim.api import ApiSettings, create_app
from vericlaim.api.models import (
    ApiError,
    ClaimDetail,
    ClaimSummary,
    EvidenceView,
    Health,
    HumanReview,
    LetterView,
    ReviewQueueItem,
    TraceView,
)
from vericlaim.api.storage import sanitize_filename, unique_names
from vericlaim.arbiter.citations import validate_citations
from vericlaim.config import API_MAX_ATTACHMENTS
from vericlaim.contracts import (
    CoverageDecision,
    Decision,
    ErrorState,
    Policy,
    Route,
)
from vericlaim.ingest import load_policies
from vericlaim.orchestrator import ClaimOutcome, Pipeline

SAMPLE = DATASET.parent / "sample-claim"
CLAIM_IDS = ["CLM-SYN-001", "CLM-SYN-002", "CLM-SYN-003", "CLM-SYN-004"]
REVIEW_RATIONALE = "Devis manquant : pièce demandée au client."
DESCRIPTION_001 = "Lateral impact while parking."

Parts = list[tuple[str, tuple[Any, ...]]]
Files = list[tuple[str, bytes]]


# --- helpers -------------------------------------------------------------------------------


@pytest.fixture
def settings(tmp_path: Path) -> ApiSettings:
    return ApiSettings(runs_dir=tmp_path / "runs")


def _client(settings: ApiSettings, pipeline: Pipeline | None = None) -> TestClient:
    return TestClient(create_app(settings, pipeline))


def _runs(tmp_path: Path) -> Path:
    return tmp_path / "runs"


def _runs_empty(tmp_path: Path) -> bool:
    runs = _runs(tmp_path)
    return not runs.exists() or not any(runs.iterdir())


def _files_outside_runs(tmp_path: Path) -> list[Path]:
    runs = _runs(tmp_path)
    return [
        p
        for p in tmp_path.rglob("*")
        if p.is_file() and runs not in p.parents and not p.is_relative_to(runs)
    ]


def _row(claim_id: str | None, base: str = "CLM-SYN-001", **changes: Any) -> dict[str, Any]:
    """A kit row, renamed (``claim_id=None`` removes the key) and optionally altered."""
    row = {**kit_raw(base), **changes}
    if claim_id is None:
        row.pop("claim_id", None)
    else:
        row["claim_id"] = claim_id
    return row


def _kit_files(row: Mapping[str, Any]) -> Files:
    """Files of a kit row, read from data/sample-claim under their base name."""
    names = [Path(a).name for a in row["attachments"]]
    return [(name, (SAMPLE / name).read_bytes()) for name in names]


def _parts(form_text: str | None, files: Files) -> Parts:
    parts: Parts = []
    if form_text is not None:
        parts.append(("form", (None, form_text)))
    parts += [("files", (name, content, "application/octet-stream")) for name, content in files]
    return parts


def _post_parts(client: TestClient, parts: Parts) -> httpx.Response:
    return client.post("/claims", files=parts)


def _submit(
    client: TestClient, row: Mapping[str, Any], files: Files | None = None
) -> httpx.Response:
    chosen = _kit_files(row) if files is None else files
    return _post_parts(client, _parts(json.dumps(row), chosen))


def _submit_ok(
    client: TestClient, row: Mapping[str, Any], files: Files | None = None
) -> ClaimDetail:
    response = _submit(client, row, files)
    assert response.status_code == 201, response.text
    return ClaimDetail.model_validate(response.json())


def _submit_kit(client: TestClient) -> dict[str, ClaimDetail]:
    return {cid: _submit_ok(client, kit_raw(cid)) for cid in CLAIM_IDS}


def _invalid_row() -> dict[str, Any]:
    """AC-6 (a): CLM-SYN-001 renamed CLM-INV-001, without incident, pieces kept."""
    row = _row("CLM-INV-001")
    del row["incident"]
    return row


def _queue_state(client: TestClient) -> dict[str, ClaimDetail]:
    """AC-13 state: the four kit cases, then the invalid claim of AC-6 (a)."""
    details = _submit_kit(client)
    details["CLM-INV-001"] = _submit_ok(client, _invalid_row())
    return details


def _assert_error(
    response: httpx.Response,
    status: int,
    error: str,
    error_state: ErrorState | None,
    fields: list[str] | None = None,
) -> ApiError:
    assert response.status_code == status, response.text
    api_error = ApiError.model_validate(response.json())
    assert api_error.error == error
    assert api_error.error_state == error_state
    if fields is not None:
        assert api_error.fields == fields
    return api_error


def _review_body(**changes: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "reviewer": "gestionnaire-1",
        "decision": "undetermined",
        "eligible_amount_eur": None,
        "rationale": REVIEW_RATIONALE,
        "citations": ["C-03", "ev-form-attachments"],
    }
    body.update(changes)
    return body


def _snapshot(run_dir: Path) -> dict[str, bytes]:
    return {str(p.relative_to(run_dir)): p.read_bytes() for p in run_dir.rglob("*") if p.is_file()}


def _all_strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, Mapping):
        return [s for v in value.values() for s in _all_strings(v)]
    if isinstance(value, list):
        return [s for v in value for s in _all_strings(v)]
    return []


def _handmade_outcome(claim_id: str, rule: str = "RTEST") -> ClaimOutcome:
    decision = Decision(
        claim_id=claim_id,
        decision=CoverageDecision.UNDETERMINED,
        route=Route.HUMAN_REVIEW,
        fraud_score=0.0,
        fraud_signals=[],
        eligible_amount_eur=None,
        citations=[],
        confidence=0.5,
        needs_human_review=True,
        explanation="explication de test",
        error_states=[ErrorState.NEEDS_HUMAN_REVIEW],
    )
    return ClaimOutcome(
        claim_id=claim_id,
        decision=decision,
        fraud_risk="unknown",
        rule=rule,
        store=None,
        letter="lettre de test",
        trace=[],
        specialist_errors=[],
    )


class RaisingPipeline(Pipeline):
    async def process(
        self,
        raw: Mapping[str, Any],
        base_dir: Path,
        policies: Mapping[str, Policy],
        fallback_id: str = "SANS-ID-001",
    ) -> ClaimOutcome:
        raise RuntimeError("pipeline down")


class WrongIdPipeline(Pipeline):
    async def process(
        self,
        raw: Mapping[str, Any],
        base_dir: Path,
        policies: Mapping[str, Policy],
        fallback_id: str = "SANS-ID-001",
    ) -> ClaimOutcome:
        return _handmade_outcome("AUTRE-001")


class RecordingPipeline(Pipeline):
    """Records its arguments and returns a hand-made outcome."""

    def __init__(self, contract_index: ContractIndex, outcome: ClaimOutcome) -> None:
        super().__init__(contract_index)
        self.outcome = outcome
        self.calls: list[dict[str, Any]] = []

    async def process(
        self,
        raw: Mapping[str, Any],
        base_dir: Path,
        policies: Mapping[str, Policy],
        fallback_id: str = "SANS-ID-001",
    ) -> ClaimOutcome:
        self.calls.append(
            {
                "raw": dict(raw),
                "base_dir": base_dir,
                "policies": dict(policies),
                "fallback_id": fallback_id,
            }
        )
        return self.outcome


def _index() -> ContractIndex:
    return ContractIndex.from_markdown(CONTRACT)


# --- AC-1 ----------------------------------------------------------------------------------


def test_ac1_health_returns_ok_and_version(settings: ApiSettings) -> None:
    client = _client(settings)

    response = client.get("/health")

    assert response.status_code == 200
    assert response.headers["content-type"].split(";")[0] == "application/json"
    health = Health.model_validate(response.json())
    assert health.status == "ok"
    assert health.version == vericlaim.__version__


# --- AC-2 ----------------------------------------------------------------------------------


def test_ac2_kit_cases_submitted_match_expected_results(settings: ApiSettings) -> None:
    client = _client(settings)

    for claim_id in CLAIM_IDS:
        row = kit_raw(claim_id)
        response = _submit(client, row)

        assert response.status_code == 201, response.text
        assert response.headers["location"] == f"/claims/{claim_id}"
        detail = ClaimDetail.model_validate(response.json())
        outcome = detail.outcome
        exp = expected(claim_id)
        assert detail.claim_id == claim_id
        assert outcome.decision.decision.value == exp["coverage_decision"], claim_id
        assert outcome.decision.route.value == exp["route"], claim_id
        assert outcome.fraud_risk == exp["fraud_risk"], claim_id
        assert set(exp["required_citations"]) <= set(outcome.decision.citations), claim_id
        if outcome.store is not None:
            assert validate_citations(outcome.decision.citations, outcome.store) == []
        assert detail.attachments == [Path(a).name for a in row["attachments"]]
        assert detail.human_reviews == []

        if claim_id == "CLM-SYN-001":
            assert outcome.decision.eligible_amount_eur == 1550
            assert outcome.rule == "R6"
            assert "1550 EUR" in outcome.letter


# --- AC-3 ----------------------------------------------------------------------------------


def test_ac3_runs_persisted_and_served_by_new_app(settings: ApiSettings, tmp_path: Path) -> None:
    client = _client(settings)
    details = _submit_kit(client)

    for claim_id, detail in details.items():
        run = _runs(tmp_path) / claim_id
        for name in ("form.json", "outcome.json", "meta.json"):
            assert (run / name).is_file(), f"{claim_id}/{name}"
        assert not (run / "reviews.jsonl").exists()
        row = kit_raw(claim_id)
        sent = _kit_files(row)
        assert sorted(p.name for p in (run / "attachments").iterdir()) == sorted(
            name for name, _ in sent
        )
        for name, content in sent:
            assert (run / "attachments" / name).read_bytes() == content
        stored_form = json.loads((run / "form.json").read_text(encoding="utf-8"))
        assert stored_form == {**row, "attachments": detail.attachments}
        reloaded = ClaimOutcome.model_validate_json((run / "outcome.json").read_text("utf-8"))
        assert reloaded == detail.outcome
    assert _files_outside_runs(tmp_path) == []

    second = _client(settings)
    assert second.get("/claims").json() == client.get("/claims").json()
    for claim_id in CLAIM_IDS:
        for suffix in ("", "/evidence", "/trace", "/letter"):
            path = f"/claims/{claim_id}{suffix}"
            first_response = client.get(path)
            second_response = second.get(path)
            assert first_response.status_code == 200, path
            assert second_response.status_code == 200, path
            assert second_response.json() == first_response.json(), path


# --- AC-4 ----------------------------------------------------------------------------------


def test_ac4_list_and_detail_match_submission(settings: ApiSettings) -> None:
    client = _client(settings)
    posted: dict[str, httpx.Response] = {}
    for claim_id in CLAIM_IDS:
        posted[claim_id] = _submit(client, kit_raw(claim_id))
        assert posted[claim_id].status_code == 201

    listing = client.get("/claims")

    assert listing.status_code == 200
    summaries = [ClaimSummary.model_validate(item) for item in listing.json()]
    assert [s.claim_id for s in summaries] == CLAIM_IDS
    for summary in summaries:
        outcome = ClaimDetail.model_validate(posted[summary.claim_id].json()).outcome
        assert summary.decision == outcome.decision.decision
        assert summary.route == outcome.decision.route
        assert summary.fraud_risk == outcome.fraud_risk
        assert summary.rule == outcome.rule
        assert summary.needs_human_review == outcome.decision.needs_human_review
        assert summary.human_reviews == 0
        detail = client.get(f"/claims/{summary.claim_id}")
        assert detail.status_code == 200
        assert detail.json() == posted[summary.claim_id].json()


# --- AC-5 ----------------------------------------------------------------------------------


def test_ac5_evidence_trace_and_letter_views(settings: ApiSettings) -> None:
    client = _client(settings)
    detail = _submit_ok(client, kit_raw("CLM-SYN-001"))
    outcome = detail.outcome

    evidence = client.get("/claims/CLM-SYN-001/evidence")
    trace = client.get("/claims/CLM-SYN-001/trace")
    letter = client.get("/claims/CLM-SYN-001/letter")

    assert (evidence.status_code, trace.status_code, letter.status_code) == (200, 200, 200)
    evidence_view = EvidenceView.model_validate(evidence.json())
    assert evidence_view.claim_id == "CLM-SYN-001"
    assert evidence_view.store == outcome.store
    assert outcome.store is not None
    ids = outcome.store.ids()
    assert all(c in ids for c in outcome.decision.citations if c.startswith("ev-"))

    trace_view = TraceView.model_validate(trace.json())
    steps = [t.step for t in trace_view.trace]
    assert steps[0] == "ingest"
    assert [s.startswith("specialist:") for s in steps[1:4]] == [True, True, True]
    assert steps[4:] == ["consistency", "fraud", "arbiter", "letter"]
    assert len(steps) == 8
    assert all(t.status == "ok" for t in trace_view.trace)
    assert trace_view.specialist_errors == outcome.specialist_errors

    letter_view = LetterView.model_validate(letter.json())
    assert letter_view.letter == outcome.letter
    assert "CLM-SYN-001" in letter_view.letter


# --- AC-6 ----------------------------------------------------------------------------------


def test_ac6_unusable_claims_still_yield_201_outcome(settings: ApiSettings, tmp_path: Path) -> None:
    client = _client(settings)

    # (a) no incident.
    detail = _submit_ok(client, _invalid_row())
    assert detail.claim_id == "CLM-INV-001"
    assert detail.outcome.rule == "R0"
    assert detail.outcome.decision.decision is CoverageDecision.UNDETERMINED
    assert detail.outcome.decision.route is Route.HUMAN_REVIEW
    assert ErrorState.INVALID_INPUT in detail.outcome.decision.error_states
    assert detail.outcome.decision.citations == []
    assert detail.outcome.store is None

    # (b) no claim_id: the server draws one, and draws another on the second submission.
    no_id = _row(None)
    first = _submit_ok(client, no_id)
    second = _submit_ok(client, no_id)
    for drawn in (first, second):
        assert re.fullmatch(r"SANS-ID-[0-9a-f]{12}", drawn.claim_id), drawn.claim_id
        assert drawn.outcome.claim_id == drawn.claim_id
        assert drawn.outcome.rule == "R0"
        assert client.get(f"/claims/{drawn.claim_id}").status_code == 200
    assert first.claim_id != second.claim_id

    # (c) an empty attachment is stored and rejected by the ingestion, not by HTTP.
    empty_row = _row("CLM-EMPTY-001")
    files = [
        (name, b"" if name == "repair-estimate.txt" else data)
        for name, data in _kit_files(empty_row)
    ]
    empty = _submit_ok(client, empty_row, files)
    stored = _runs(tmp_path) / "CLM-EMPTY-001" / "attachments" / "repair-estimate.txt"
    assert stored.is_file()
    assert stored.stat().st_size == 0
    assert empty.outcome.rule == "R3"
    assert empty.outcome.decision.decision is CoverageDecision.UNDETERMINED
    assert empty.outcome.decision.route is Route.HUMAN_REVIEW
    assert ErrorState.INVALID_INPUT in empty.outcome.decision.error_states

    # (d) the form designates server paths but no file is sent: nothing is read.
    nofile = _submit_ok(client, _row("CLM-NOFILE-001"), files=[])
    assert nofile.attachments == []
    stored_form = json.loads(
        (_runs(tmp_path) / "CLM-NOFILE-001" / "form.json").read_text(encoding="utf-8")
    )
    assert stored_form["attachments"] == []
    assert nofile.outcome.decision.route is Route.HUMAN_REVIEW
    for error in nofile.outcome.specialist_errors:
        assert "sample-claim" not in error.message
        assert "sample-claim" not in (error.source_ref or "")


# --- AC-7 ----------------------------------------------------------------------------------

_VALID_FORM = json.dumps(_row("CLM-ERR-001"))
_FORM_FILES = _kit_files(_row("CLM-ERR-001"))


def _with_id(claim_id: str) -> Parts:
    return _parts(json.dumps(_row(claim_id)), _FORM_FILES)


_AC7_CASES = [
    pytest.param(_parts(None, [("a.txt", b"hello")]), ["form"], id="form-absent"),
    pytest.param(_parts("pas du json", []), ["form"], id="not-json"),
    pytest.param(_parts("[1, 2]", []), ["form"], id="not-an-object"),
    pytest.param(_parts("[" * 5000 + "]" * 5000, []), ["form"], id="too-deeply-nested"),
    pytest.param(
        _parts('{"claim_id": "CLM-NAN-001", "estimated_amount_eur": NaN}', []),
        ["form"],
        id="nan-constant",
    ),
    pytest.param(_with_id("../evil"), ["claim_id"], id="claim-id-traversal"),
    pytest.param(_with_id("a/b"), ["claim_id"], id="claim-id-slash"),
    pytest.param(_with_id("A" * 65), ["claim_id"], id="claim-id-too-long"),
    pytest.param(
        _parts(_VALID_FORM, [(f"f{i}.txt", b"hello") for i in range(API_MAX_ATTACHMENTS + 1)]),
        None,
        id="too-many-files",
    ),
    pytest.param(_parts(_VALID_FORM, [("..", b"hello")]), ["files[0]"], id="unusable-file-name"),
    pytest.param([*_parts(_VALID_FORM, []), ("extra", (None, "inconnu"))], None, id="unknown-part"),
]


@pytest.mark.parametrize(("parts", "fields"), _AC7_CASES)
def test_ac7_invalid_submission_returns_422_and_leaves_nothing(
    settings: ApiSettings, tmp_path: Path, parts: Parts, fields: list[str] | None
) -> None:
    client = _client(settings)

    response = _post_parts(client, parts)

    _assert_error(response, 422, "invalid_input", ErrorState.INVALID_INPUT, fields)
    assert _runs_empty(tmp_path)


# --- AC-8 ----------------------------------------------------------------------------------


def _form_text_of_size(row: dict[str, Any], size: int) -> str:
    """JSON of ``row`` whose description is padded so that its UTF-8 size is exactly ``size``."""
    blank = {**row, "incident": {**row["incident"], "description": ""}}
    pad = size - len(json.dumps(blank).encode("utf-8"))
    assert pad >= 0, "the row is already bigger than the target size"
    text = json.dumps({**row, "incident": {**row["incident"], "description": "x" * pad}})
    assert len(text.encode("utf-8")) == size
    return text


def test_ac8_oversized_payload_returns_413(tmp_path: Path) -> None:
    limits = ApiSettings(runs_dir=_runs(tmp_path), max_attachment_bytes=1024, max_form_bytes=1024)
    client = _client(limits)

    # One byte too many: rejected, nothing left behind.
    big_file = _post_parts(
        client, _parts(json.dumps(_row("CLM-BIG-001")), [("devis.txt", b"a" * 1025)])
    )
    _assert_error(big_file, 413, "payload_too_large", ErrorState.INVALID_INPUT)
    assert _runs_empty(tmp_path)

    big_form = _post_parts(client, _parts(_form_text_of_size(_row("CLM-BIG-002"), 1025), []))
    _assert_error(big_form, 413, "payload_too_large", ErrorState.INVALID_INPUT)
    assert _runs_empty(tmp_path)

    # Exactly at the limit: accepted.
    exact_file = _post_parts(
        client, _parts(json.dumps(_row("CLM-OK-001")), [("devis.txt", b"a" * 1024)])
    )
    assert exact_file.status_code == 201, exact_file.text
    exact_form = _post_parts(client, _parts(_form_text_of_size(_row("CLM-OK-002"), 1024), []))
    assert exact_form.status_code == 201, exact_form.text


# --- AC-9 ----------------------------------------------------------------------------------

_AC9_CASES = [
    pytest.param("devis.exe", b"MZ\x90\x00", id="exe-extension"),
    pytest.param("page.html", b"<html></html>", id="html-extension"),
    pytest.param("photo.png", b"hello", id="png-bad-signature"),
    pytest.param("devis.pdf", b"hello", id="pdf-bad-signature"),
    pytest.param("dessin.svg", b"<html></html>", id="svg-without-svg-tag"),
    pytest.param("notes.txt", b"\xff\xfe\xfa", id="txt-not-utf8"),
]


@pytest.mark.parametrize(("name", "content"), _AC9_CASES)
def test_ac9_unsupported_media_returns_415(
    settings: ApiSettings, tmp_path: Path, name: str, content: bytes
) -> None:
    client = _client(settings)

    response = _submit(client, _row("CLM-SYN-001"), files=[(name, content)])

    _assert_error(response, 415, "unsupported_media_type", ErrorState.INVALID_INPUT, ["files[0]"])
    assert _runs_empty(tmp_path)


# --- AC-10 ---------------------------------------------------------------------------------


def test_ac10_attachment_names_sanitized_and_confined(
    settings: ApiSettings, tmp_path: Path
) -> None:
    client = _client(settings)
    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
    files: Files = [
        ("../../evil.txt", b"evil 1"),
        ("..\\..\\evil2.txt", b"evil 2"),
        ("/abs/evil3.txt", b"evil 3"),
        ("photo.PNG", png),
        ("dup.txt", b"un"),
        ("dup.txt", b"deux"),
    ]

    detail = _submit_ok(client, _row("CLM-SYN-001"), files)

    expected_names = ["evil.txt", "evil2.txt", "evil3.txt", "photo.png", "dup.txt", "dup-2.txt"]
    assert detail.attachments == expected_names
    attach_dir = _runs(tmp_path) / "CLM-SYN-001" / "attachments"
    for name in expected_names:
        assert (attach_dir / name).is_file(), name
    assert (attach_dir / "dup.txt").read_bytes() == b"un"
    assert (attach_dir / "dup-2.txt").read_bytes() == b"deux"
    assert _files_outside_runs(tmp_path) == []
    assert [p for p in tmp_path.rglob("evil*") if p.parent != attach_dir] == []


def test_ac10_sanitize_filename_table() -> None:
    table: list[tuple[str, str | None]] = [
        ("../../evil.txt", "evil.txt"),
        ("..\\..\\evil2.txt", "evil2.txt"),
        ("/abs/evil3.txt", "evil3.txt"),
        ("C:\\Users\\x\\Devis.PDF", "Devis.pdf"),
        ("photo voiture (1).JPG", "photo_voiture__1_.jpg"),
        (".hidden.txt", "hidden.txt"),
        # Full-width "evil.txt" (NFKC must run before the separators are split).
        ("\uff45\uff56\uff49\uff4c\uff0e\uff54\uff58\uff54", "evil.txt"),
        ("a" * 200 + ".txt", "a" * 76 + ".txt"),
        ("..", None),
        ("/", None),
        ("....", None),
        ("", None),
    ]
    for raw, stored in table:
        assert sanitize_filename(raw) == stored, repr(raw)
    assert len("a" * 76 + ".txt") == 80

    assert unique_names(["devis.txt", "devis.txt", "DEVIS.txt"]) == [
        "devis.txt",
        "devis-2.txt",
        "DEVIS-3.txt",
    ]
    long_name = "a" * 76 + ".txt"
    suffixed = unique_names([long_name, long_name])
    assert suffixed[0] == long_name
    assert len(suffixed[1]) <= 80
    assert suffixed[1].endswith("-2.txt")


# --- AC-11 ---------------------------------------------------------------------------------


def test_ac11_unknown_or_unsafe_claim_id_returns_404(settings: ApiSettings, tmp_path: Path) -> None:
    client = _client(settings)
    _submit_kit(client)
    # A complete run under a name that is not a valid claim_id, and a valid run one level up.
    shutil.copytree(_runs(tmp_path) / "CLM-SYN-001", _runs(tmp_path) / "a.b")
    for name in ("outcome.json", "meta.json"):
        shutil.copy(_runs(tmp_path) / "CLM-SYN-001" / name, tmp_path / name)
    body = _review_body(citations=["C-03"])

    for claim_id in ["CLM-NOPE-001", "a.b", "-abc", "A" * 65, "a%20b"]:
        for suffix in ("", "/evidence", "/trace", "/letter"):
            response = client.get(f"/claims/{claim_id}{suffix}")
            _assert_error(response, 404, "unknown_claim", None)
        response = client.post(f"/claims/{claim_id}/review", json=body)
        _assert_error(response, 404, "unknown_claim", None)

    traversal = client.get("/claims/%2e%2e")
    assert traversal.status_code == 404
    ApiError.model_validate(traversal.json())

    listing = client.get("/claims")
    assert listing.status_code == 200
    assert "a.b" not in [item["claim_id"] for item in listing.json()]

    _assert_error(client.get("/nope"), 404, "not_found", None)
    attachment = client.get("/claims/CLM-SYN-001/attachments/damage-left-side.svg")
    _assert_error(attachment, 404, "not_found", None)
    assert "svg" not in attachment.headers.get("content-type", "")


# --- AC-12 ---------------------------------------------------------------------------------


def test_ac12_duplicate_submission_returns_409_and_keeps_original(tmp_path: Path) -> None:
    limited = ApiSettings(runs_dir=_runs(tmp_path), max_attachment_bytes=64 * 1024)
    client = _client(limited)
    row = kit_raw("CLM-SYN-001")
    _submit_ok(client, row)
    run = _runs(tmp_path) / "CLM-SYN-001"
    before = _snapshot(run)
    assert {"form.json", "outcome.json", "meta.json"} <= set(before)

    again = _submit(client, row)
    _assert_error(again, 409, "claim_exists", None)
    assert _snapshot(run) == before

    oversized = _submit(client, row, files=[("devis.txt", b"a" * (64 * 1024 + 1))])
    _assert_error(oversized, 409, "claim_exists", None)
    assert _snapshot(run) == before
    assert not (run / "reviews.jsonl").exists()

    listing = client.get("/claims").json()
    assert [item["claim_id"] for item in listing] == ["CLM-SYN-001"]


# --- AC-13 ---------------------------------------------------------------------------------


def test_ac13_review_queue_lists_non_automatic_unreviewed_claims(settings: ApiSettings) -> None:
    client = _client(settings)
    details = _queue_state(client)

    response = client.get("/review-queue")

    assert response.status_code == 200
    queue = [ReviewQueueItem.model_validate(item) for item in response.json()]
    assert [q.claim_id for q in queue] == ["CLM-SYN-002", "CLM-SYN-003", "CLM-INV-001"]
    for item in queue:
        outcome = details[item.claim_id].outcome
        assert item.route == outcome.decision.route
        assert item.rule == outcome.rule
        assert item.error_states == outcome.decision.error_states
        assert item.fraud_signals == outcome.decision.fraud_signals
        assert item.fraud_risk == outcome.fraud_risk
    by_id = {q.claim_id: q for q in queue}
    assert by_id["CLM-SYN-003"].route == Route.FRAUD_REVIEW
    assert by_id["CLM-SYN-003"].fraud_risk == "high"
    assert not any("preuve" in s.lower() for s in _all_strings(response.json()))


# --- AC-14 ---------------------------------------------------------------------------------


def test_ac14_human_review_appended_without_touching_outcome(
    settings: ApiSettings, tmp_path: Path
) -> None:
    client = _client(settings)
    details = _queue_state(client)
    original = details["CLM-SYN-002"]
    outcome_path = _runs(tmp_path) / "CLM-SYN-002" / "outcome.json"
    outcome_bytes = outcome_path.read_bytes()

    before = datetime.now(UTC)
    response = client.post("/claims/CLM-SYN-002/review", json=_review_body())
    after = datetime.now(UTC)

    assert response.status_code == 201, response.text
    first = HumanReview.model_validate(response.json())
    assert first.review_id == "rev-001"
    assert first.claim_id == "CLM-SYN-002"
    assert first.reviewer == "gestionnaire-1"
    assert first.decision is CoverageDecision.UNDETERMINED
    assert first.citations == ["C-03", "ev-form-attachments"]
    assert first.reviewed_at.tzinfo is not None
    assert first.reviewed_at.utcoffset() == timedelta(0)
    assert before <= first.reviewed_at <= after

    detail = ClaimDetail.model_validate(client.get("/claims/CLM-SYN-002").json())
    assert detail.outcome == original.outcome
    assert detail.outcome.decision.decision is CoverageDecision.UNDETERMINED
    assert detail.outcome.decision.route is Route.HUMAN_REVIEW
    assert detail.human_reviews == [first]
    assert outcome_path.read_bytes() == outcome_bytes
    queue_ids = [item["claim_id"] for item in client.get("/review-queue").json()]
    assert "CLM-SYN-002" not in queue_ids
    summaries = {s["claim_id"]: s for s in client.get("/claims").json()}
    assert ClaimSummary.model_validate(summaries["CLM-SYN-002"]).human_reviews == 1

    second_body = _review_body(
        decision="covered",
        eligible_amount_eur=1200,
        citations=["C-01", "ev-form-incident-date"],
    )
    response = client.post("/claims/CLM-SYN-002/review", json=second_body)

    assert response.status_code == 201, response.text
    second = HumanReview.model_validate(response.json())
    assert second.review_id == "rev-002"
    assert second.eligible_amount_eur == 1200
    detail = ClaimDetail.model_validate(client.get("/claims/CLM-SYN-002").json())
    assert detail.human_reviews == [first, second]
    assert detail.outcome == original.outcome
    assert outcome_path.read_bytes() == outcome_bytes


# --- AC-15 ---------------------------------------------------------------------------------


def test_ac15_invalid_review_rejected_and_nothing_written(
    settings: ApiSettings, tmp_path: Path
) -> None:
    client = _client(settings)
    _queue_state(client)
    reviews_002 = _runs(tmp_path) / "CLM-SYN-002" / "reviews.jsonl"

    # (a) citations that do not exist for this claim, in request order.
    response = client.post(
        "/claims/CLM-SYN-002/review",
        json=_review_body(citations=["ev-form-nope", "C-99", "C-03"]),
    )
    _assert_error(
        response,
        422,
        "citation_invalid",
        ErrorState.CITATION_INVALID,
        ["ev-form-nope", "C-99"],
    )
    assert not reviews_002.exists()
    queue_ids = [item["claim_id"] for item in client.get("/review-queue").json()]
    assert "CLM-SYN-002" in queue_ids

    # (b) a claim without store: no evidence can be cited, a clause still can.
    inv_body = _review_body(citations=["ev-form-incident-date"])
    response = client.post("/claims/CLM-INV-001/review", json=inv_body)
    _assert_error(
        response,
        422,
        "citation_invalid",
        ErrorState.CITATION_INVALID,
        ["ev-form-incident-date"],
    )
    assert not (_runs(tmp_path) / "CLM-INV-001" / "reviews.jsonl").exists()
    response = client.post("/claims/CLM-INV-001/review", json=_review_body(citations=["C-03"]))
    assert response.status_code == 201, response.text

    # (c) malformed bodies: 422 invalid_input naming the faulty field.
    valid = _review_body()
    without_reviewer = {k: v for k, v in valid.items() if k != "reviewer"}
    invalid_bodies: list[tuple[str, dict[str, Any]]] = [
        ("citations", _review_body(citations=[])),
        ("citations", _review_body(citations=["C-03", "C-03"])),
        ("citations", _review_body(citations=["bad id"])),
        ("eligible_amount_eur", _review_body(decision="covered", eligible_amount_eur=None)),
        ("eligible_amount_eur", _review_body(decision="not_covered", eligible_amount_eur=100)),
        ("reviewer", without_reviewer),
        ("reviewer", _review_body(reviewer="../x")),
        ("rationale", _review_body(rationale="court")),
        ("rationale", _review_body(rationale=" " * 12)),
        ("reviewed_at", {**valid, "reviewed_at": "2026-12-10T10:00:00Z"}),
        ("review_id", {**valid, "review_id": "rev-009"}),
    ]
    for field, body in invalid_bodies:
        response = client.post("/claims/CLM-SYN-002/review", json=body)
        api_error = _assert_error(response, 422, "invalid_input", ErrorState.INVALID_INPUT)
        assert field in api_error.fields, (field, body, api_error.fields)
        assert not reviews_002.exists(), (field, body)


# --- AC-16 ---------------------------------------------------------------------------------


def test_ac16_review_on_automatic_claim_returns_409(settings: ApiSettings, tmp_path: Path) -> None:
    client = _client(settings)
    _submit_kit(client)
    citations = ["C-01", "ev-form-incident-date"]
    covered = _review_body(decision="covered", eligible_amount_eur=1550, citations=citations)
    not_covered = _review_body(decision="not_covered", citations=citations)
    outcomes = {
        cid: (_runs(tmp_path) / cid / "outcome.json").read_bytes()
        for cid in ("CLM-SYN-001", "CLM-SYN-004")
    }

    for claim_id, body in (
        ("CLM-SYN-001", covered),
        ("CLM-SYN-004", not_covered),
        ("CLM-SYN-001", _review_body(citations=["C-99"])),
    ):
        response = client.post(f"/claims/{claim_id}/review", json=body)
        _assert_error(response, 409, "not_reviewable", None)

    for claim_id, outcome_bytes in outcomes.items():
        run = _runs(tmp_path) / claim_id
        assert not (run / "reviews.jsonl").exists()
        assert (run / "outcome.json").read_bytes() == outcome_bytes


# --- AC-17 ---------------------------------------------------------------------------------


def test_ac17_each_request_logs_one_json_record_without_content(
    settings: ApiSettings, caplog: pytest.LogCaptureFixture
) -> None:
    client = _client(settings)
    for claim_id in ("CLM-SYN-002", "CLM-SYN-003", "CLM-SYN-004"):
        _submit_ok(client, kit_raw(claim_id))
    caplog.set_level(logging.INFO, logger="vericlaim")

    requests: list[tuple[httpx.Response, tuple[str | None, str, int]]] = []

    def start() -> int:
        return len(caplog.records)

    marks: list[int] = []
    marks.append(start())
    requests.append((_submit(client, kit_raw("CLM-SYN-001")), ("CLM-SYN-001", "api:submit", 201)))
    marks.append(start())
    requests.append(
        (
            client.post("/claims/CLM-SYN-002/review", json=_review_body()),
            ("CLM-SYN-002", "api:review", 201),
        )
    )
    marks.append(start())
    requests.append((client.get("/claims/CLM-NOPE-001"), ("CLM-NOPE-001", "api:get", 404)))
    marks.append(start())
    requests.append((client.get("/review-queue"), (None, "api:review_queue", 200)))
    marks.append(start())

    for index, (response, (claim_id, step, status)) in enumerate(requests):
        assert response.status_code == status, response.text
        window = caplog.records[marks[index] : marks[index + 1]]
        api_records = [r for r in window if r.name == "vericlaim.api"]
        assert len(api_records) == 1, (step, [r.getMessage() for r in api_records])
        payload = json.loads(api_records[0].getMessage())
        assert set(payload) >= {"claim_id", "step", "duration_ms", "status"}
        assert payload["claim_id"] == claim_id
        assert payload["step"] == step
        assert payload["status"] == status
        duration = payload["duration_ms"]
        assert isinstance(duration, int | float)
        assert not isinstance(duration, bool)
        assert duration >= 0

    for record in caplog.records:
        if record.name == "vericlaim" or record.name.startswith("vericlaim."):
            message = record.getMessage()
            assert DESCRIPTION_001 not in message
            assert REVIEW_RATIONALE not in message
        if record.name == "vericlaim.api":
            assert "damage-left-side" not in record.getMessage()


# --- AC-18 ---------------------------------------------------------------------------------


def _imported_modules(source: str, package: str) -> list[str]:
    """Absolute names of every import of ``source``, relative ones resolved in ``package``."""
    imported: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            imported += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if node.level:
                module = importlib.util.resolve_name("." * node.level + module, package)
            imported.append(module)
            imported += [f"{module}.{a.name}" for a in node.names]
    return imported


class _LLMImportProbe:
    """``sys.meta_path`` finder that records and refuses LLM client imports."""

    def __init__(self, sink: list[str]) -> None:
        self.sink = sink

    def find_spec(self, fullname: str, path: Any = None, target: Any = None) -> None:
        if fullname.split(".")[0] == "litellm" or fullname.startswith("vericlaim.llm"):
            self.sink.append(fullname)
            raise ImportError(f"LLM import refused in tests: {fullname}")
        return None


def test_ac18_api_never_imports_llm_nor_leaks_secrets(
    settings: ApiSettings, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    sentinel = "sk-sentinelle-api-ne-doit-jamais-sortir"
    monkeypatch.setenv("GROQ_API_KEY", sentinel)
    monkeypatch.setenv("NVIDIA_NIM_API_KEY", sentinel)

    # The resolver itself must handle relative imports.
    assert "vericlaim.llm.completion" in _imported_modules(
        "from .llm import completion", "vericlaim"
    )
    assert "vericlaim.llm" in _imported_modules("from . import llm", "vericlaim")

    # Static reading of every module of the package.
    package_dir = Path(vericlaim.api.__file__).parent
    modules = sorted(package_dir.rglob("*.py"))
    assert {m.name for m in modules} >= {"__init__.py", "app.py", "models.py", "storage.py"}
    for module in modules:
        relative = module.relative_to(package_dir).parent.parts
        package = ".".join(("vericlaim", "api", *relative))
        for name in _imported_modules(module.read_text(encoding="utf-8"), package):
            assert name.split(".")[0] != "litellm", (module.name, name)
            assert name != "vericlaim.llm", (module.name, name)
            assert not name.startswith("vericlaim.llm."), (module.name, name)

    # Dynamic probe: no import attempt at all while serving two submissions.
    attempts: list[str] = []
    for name in ("litellm", "vericlaim.llm"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    monkeypatch.setattr(sys, "meta_path", [_LLMImportProbe(attempts), *sys.meta_path])
    caplog.set_level(logging.INFO, logger="vericlaim")
    client = _client(settings)

    valid = _submit(client, kit_raw("CLM-SYN-001"))
    invalid = _submit(client, _invalid_row())

    assert valid.status_code == 201, valid.text
    assert invalid.status_code == 201, invalid.text
    assert attempts == [], f"LLM import attempted by the API: {attempts}"
    assert sentinel not in valid.text
    assert sentinel not in invalid.text
    assert sentinel not in caplog.text


# --- AC-19 ---------------------------------------------------------------------------------


@pytest.mark.parametrize("pipeline_class", [RaisingPipeline, WrongIdPipeline])
def test_ac19_pipeline_failure_returns_500_and_leaves_nothing(
    settings: ApiSettings, tmp_path: Path, pipeline_class: type[Pipeline]
) -> None:
    client = _client(settings, pipeline_class(_index()))

    response = _submit(client, kit_raw("CLM-SYN-001"))

    _assert_error(response, 500, "pipeline_error", ErrorState.NEEDS_HUMAN_REVIEW)
    assert _runs_empty(tmp_path)
    listing = client.get("/claims")
    assert listing.status_code == 200
    assert listing.json() == []


# --- AC-20 ---------------------------------------------------------------------------------


def test_ac20_pipeline_outcome_served_unchanged(settings: ApiSettings, tmp_path: Path) -> None:
    handmade = _handmade_outcome("CLM-SYN-001")
    pipeline = RecordingPipeline(_index(), handmade)
    client = _client(settings, pipeline)
    row = kit_raw("CLM-SYN-001")

    detail = _submit_ok(client, row)

    assert detail.outcome == handmade
    assert detail.outcome.rule == "RTEST"
    served = ClaimDetail.model_validate(client.get("/claims/CLM-SYN-001").json())
    assert served.outcome == handmade
    assert len(pipeline.calls) == 1
    call = pipeline.calls[0]
    assert call["raw"] == {**row, "attachments": ["damage-left-side.svg", "repair-estimate.txt"]}
    assert call["base_dir"] == (_runs(tmp_path) / "CLM-SYN-001" / "attachments").resolve()
    assert set(call["policies"]) == set(load_policies(DATASET / "policies.json"))
    assert call["fallback_id"] == "CLM-SYN-001"
