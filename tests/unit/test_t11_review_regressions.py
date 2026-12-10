"""Regressions for the T-11 single review (reviews/T-11-review-codex.md)."""

from __future__ import annotations

import errno
import json
import logging
import os
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.fixtures.stores import kit_raw
from vericlaim.api import ApiSettings, create_app
from vericlaim.api import storage as storage_module
from vericlaim.api.storage import RunStore, sanitize_filename

SAMPLE = Path(__file__).resolve().parents[2] / "data" / "sample-claim"


def _client(tmp_path: Path, raise_errors: bool = True) -> TestClient:
    app = create_app(ApiSettings(runs_dir=tmp_path / "runs"))
    return TestClient(app, raise_server_exceptions=raise_errors)


def _parts(row: dict[str, Any], files: list[tuple[str, bytes]] | None = None) -> list[Any]:
    if files is None:
        files = [(Path(a).name, (SAMPLE / Path(a).name).read_bytes()) for a in row["attachments"]]
    parts: list[Any] = [("form", (None, json.dumps(row)))]
    parts += [("files", (name, data, "application/octet-stream")) for name, data in files]
    return parts


def _review(**changes: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "reviewer": "gestionnaire-1",
        "decision": "undetermined",
        "eligible_amount_eur": None,
        "rationale": "Devis manquant : pièce demandée au client.",
        "citations": ["C-03"],
    }
    body.update(changes)
    return body


def _runs_empty(tmp_path: Path) -> bool:
    runs = tmp_path / "runs"
    return not runs.exists() or not any(runs.iterdir())


# --- BLOQUANT 1: failure right after the exclusive reservation -----------------------------


def test_failure_creating_attachments_dir_leaves_no_partial_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    client = _client(tmp_path, raise_errors=False)
    real_mkdir = Path.mkdir

    def failing_mkdir(self: Path, *args: Any, **kwargs: Any) -> None:
        if self.name == storage_module.ATTACHMENTS_DIR:
            raise OSError(errno.ENOSPC, "No space left on device")
        real_mkdir(self, *args, **kwargs)

    monkeypatch.setattr(Path, "mkdir", failing_mkdir)
    caplog.set_level(logging.INFO, logger="vericlaim.api")

    response = client.post("/claims", files=_parts(kit_raw("CLM-SYN-001")))

    assert response.status_code == 500
    assert response.json()["error"] == "internal_error"
    assert _runs_empty(tmp_path)
    # MAJEUR: the unexpected 500 still yields exactly one structured API log record.
    records = [json.loads(r.getMessage()) for r in caplog.records if r.name == "vericlaim.api"]
    assert [(r["step"], r["status"]) for r in records] == [("api:submit", 500)]

    monkeypatch.setattr(Path, "mkdir", real_mkdir)
    retry = client.post("/claims", files=_parts(kit_raw("CLM-SYN-001")))
    assert retry.status_code == 201


# --- BLOQUANT 2: U+2028 inside a review rationale -------------------------------------------


def test_review_with_unicode_line_separator_keeps_reads_available(tmp_path: Path) -> None:
    client = _client(tmp_path)
    assert client.post("/claims", files=_parts(kit_raw("CLM-SYN-002"))).status_code == 201

    body = _review(rationale="Devis manquant\u2028pièce demandée\u2029au client.")
    assert client.post("/claims/CLM-SYN-002/review", json=body).status_code == 201

    detail = client.get("/claims/CLM-SYN-002")
    assert detail.status_code == 200
    assert detail.json()["human_reviews"][0]["rationale"] == body["rationale"]
    assert client.get("/claims").status_code == 200
    assert client.get("/review-queue").status_code == 200


# --- BLOQUANT 3: pre-existing symbolic links under runs_dir ---------------------------------


def test_symlinked_run_directory_is_ignored(tmp_path: Path) -> None:
    client = _client(tmp_path)
    assert client.post("/claims", files=_parts(kit_raw("CLM-SYN-002"))).status_code == 201
    outside = tmp_path / "moved"
    (tmp_path / "runs" / "CLM-SYN-002").rename(outside)
    (tmp_path / "runs" / "CLM-LINK-001").symlink_to(outside, target_is_directory=True)

    assert client.get("/claims").json() == []
    assert client.get("/claims/CLM-LINK-001").status_code == 404
    response = client.post("/claims/CLM-LINK-001/review", json=_review())
    assert response.status_code == 404
    assert not (outside / "reviews.jsonl").exists()


def test_symlinked_reviews_file_is_never_followed(tmp_path: Path) -> None:
    store = RunStore(tmp_path / "runs")
    client = _client(tmp_path, raise_errors=False)
    assert client.post("/claims", files=_parts(kit_raw("CLM-SYN-002"))).status_code == 201
    target = tmp_path / "elsewhere.jsonl"
    target.write_text("")
    os.symlink(target, tmp_path / "runs" / "CLM-SYN-002" / "reviews.jsonl")

    response = client.post("/claims/CLM-SYN-002/review", json=_review())

    assert response.status_code == 500
    assert target.read_text() == ""
    with pytest.raises(OSError):
        store.reviews("CLM-SYN-002")


# --- MAJEUR: urlencoded submissions, OpenAPI body -------------------------------------------


def test_urlencoded_submission_is_rejected_before_reservation(tmp_path: Path) -> None:
    client = _client(tmp_path)
    row = kit_raw("CLM-SYN-001")

    response = client.post("/claims", data={"form": json.dumps(row)})

    assert response.status_code == 422
    assert response.json()["error"] == "invalid_input"
    assert _runs_empty(tmp_path)


def test_openapi_declares_the_multipart_submission_body(tmp_path: Path) -> None:
    schema = _client(tmp_path).get("/openapi.json").json()

    body = schema["paths"]["/claims"]["post"]["requestBody"]
    properties = body["content"]["multipart/form-data"]["schema"]["properties"]
    assert set(properties) == {"form", "files"}


# --- MINEUR: first failure in sending order, long extensions, no disk access ----------------


def test_first_failing_file_decides_the_error(tmp_path: Path) -> None:
    client = _client(tmp_path)
    files = [("noext", b"hello"), ("..", b"hello")]

    response = client.post("/claims", files=_parts(kit_raw("CLM-SYN-001"), files))

    assert response.status_code == 415
    assert response.json()["fields"] == ["files[0]"]
    assert _runs_empty(tmp_path)


def test_extension_longer_than_the_limit_is_unusable() -> None:
    assert sanitize_filename("nom." + "x" * 90) is None
    kept = sanitize_filename("a" * 200 + ".txt")
    assert kept is not None and len(kept) == 80


def test_unsafe_claim_id_never_touches_the_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = _client(tmp_path)
    calls: list[str] = []
    real = RunStore.is_complete

    def spy(self: RunStore, claim_id: str) -> bool:
        calls.append(claim_id)
        return real(self, claim_id)

    monkeypatch.setattr(RunStore, "is_complete", spy)
    for suffix in ("", "/evidence", "/trace", "/letter"):
        assert client.get(f"/claims/a.b{suffix}").status_code == 404
    assert client.post("/claims/a.b/review", json=_review()).status_code == 404
    assert calls == []
