"""HTTP client and pure display helpers of the Streamlit UI (SPEC-11 §10).

The UI never decides anything: it calls the API server-side and displays what it returns.
Everything here is free of Streamlit so that it can be tested without a browser.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

DEFAULT_API_URL = "http://127.0.0.1:8000"
#: The pipeline runs during ``POST /claims``; the first call also loads the vision models.
SUBMIT_TIMEOUT_S = 120.0
READ_TIMEOUT_S = 15.0

ROUTE_LABELS: Mapping[str, str] = {
    "automatic": "Traitement automatique",
    "human_review": "Revue humaine",
    "fraud_review": "Revue fraude",
}
DECISION_LABELS: Mapping[str, str] = {
    "covered": "Couvert",
    "not_covered": "Non couvert",
    "undetermined": "Indéterminé",
}
FRAUD_LABELS: Mapping[str, str] = {
    "low": "faible",
    "medium": "moyen",
    "high": "élevé",
    "unknown": "inconnu",
}

Files = Sequence[tuple[str, bytes]]


@dataclass(frozen=True)
class ApiResult:
    """One API answer: ``status == 0`` means the API could not be reached."""

    status: int
    body: Any = None
    #: False when the answer could not be used (not JSON, or not the expected shape).
    valid: bool = True

    @property
    def ok(self) -> bool:
        return self.valid and 200 <= self.status < 300

    @property
    def error(self) -> str:
        return str(self.body.get("error", "")) if isinstance(self.body, dict) else ""

    @property
    def message(self) -> str:
        if isinstance(self.body, dict):
            text = str(self.body.get("message", ""))
            fields = self.body.get("fields") or []
            return f"{text} ({', '.join(map(str, fields))})" if fields else text
        return ""


@dataclass
class ApiClient:
    """Thin wrapper over the API routes; never raises on HTTP or network errors."""

    http: httpx.Client
    submit_timeout_s: float = SUBMIT_TIMEOUT_S
    read_timeout_s: float = READ_TIMEOUT_S
    #: Set when the configured URL is unusable: every call then returns this error.
    config_error: str | None = field(default=None)

    @classmethod
    def from_url(cls, base_url: str) -> ApiClient:
        """Never raises: a malformed URL becomes an error shown on every call."""
        try:
            url = httpx.URL(base_url.strip().rstrip("/"))
            if url.scheme not in ("http", "https") or not url.host:
                raise ValueError("schéma http(s) et hôte attendus")
            return cls(httpx.Client(base_url=url))
        except (httpx.InvalidURL, ValueError, TypeError) as exc:
            return cls(httpx.Client(), config_error=f"URL de l'API invalide ({base_url!r}) : {exc}")

    def _call(
        self, method: str, path: str, timeout: float, expect: type, **kwargs: Any
    ) -> ApiResult:
        if self.config_error is not None:
            return ApiResult(0, {"error": "invalid_url", "message": self.config_error}, False)
        try:
            response = self.http.request(method, path, timeout=timeout, **kwargs)
        except httpx.HTTPError as exc:
            body = {"error": "api_unreachable", "message": f"API injoignable : {exc}"}
            return ApiResult(0, body, False)
        try:
            body = response.json()
        except ValueError:
            message = "Réponse non JSON : l'URL ne semble pas être celle de l'API VeriClaim."
            return ApiResult(
                response.status_code, {"error": "bad_response", "message": message}, False
            )
        success = 200 <= response.status_code < 300
        shape_ok = isinstance(body, expect) and (
            not isinstance(body, list) or all(isinstance(item, dict) for item in body)
        )
        if (success and not shape_ok) or not isinstance(body, (dict, list)):
            message = (
                "Réponse de forme inattendue : l'URL ne semble pas être celle de l'API VeriClaim."
            )
            return ApiResult(
                response.status_code, {"error": "bad_response", "message": message}, False
            )
        return ApiResult(response.status_code, body)

    def health(self) -> ApiResult:
        result = self._call("GET", "/health", self.read_timeout_s, dict)
        if result.ok and result.body.get("status") != "ok":
            return ApiResult(
                result.status, {"error": "bad_response", "message": "Santé inattendue."}, False
            )
        return result

    def submit(self, form: Mapping[str, Any], files: Files) -> ApiResult:
        parts: list[tuple[str, tuple[str | None, Any, str]]] = [
            ("form", (None, json.dumps(form, ensure_ascii=False), "application/json"))
        ]
        parts += [("files", (name, data, "application/octet-stream")) for name, data in files]
        return self._call("POST", "/claims", self.submit_timeout_s, dict, files=parts)

    def claims(self) -> ApiResult:
        return self._call("GET", "/claims", self.read_timeout_s, list)

    def claim(self, claim_id: str) -> ApiResult:
        return self._call("GET", f"/claims/{claim_id}", self.read_timeout_s, dict)

    def evidence(self, claim_id: str) -> ApiResult:
        return self._call("GET", f"/claims/{claim_id}/evidence", self.read_timeout_s, dict)

    def trace(self, claim_id: str) -> ApiResult:
        return self._call("GET", f"/claims/{claim_id}/trace", self.read_timeout_s, dict)

    def letter(self, claim_id: str) -> ApiResult:
        return self._call("GET", f"/claims/{claim_id}/letter", self.read_timeout_s, dict)

    def review_queue(self) -> ApiResult:
        return self._call("GET", "/review-queue", self.read_timeout_s, list)

    def review(self, claim_id: str, body: Mapping[str, Any]) -> ApiResult:
        return self._call(
            "POST", f"/claims/{claim_id}/review", self.read_timeout_s, dict, json=body
        )


# --- pure helpers ------------------------------------------------------------------------------


@dataclass(frozen=True)
class KitExample:
    claim_id: str
    form: dict[str, Any]
    files: list[tuple[str, bytes]]


def kit_examples(claims_path: Path, sample_dir: Path) -> list[KitExample]:
    """Kit claims with their files read from ``sample_dir`` (missing files are skipped)."""
    rows = json.loads(claims_path.read_text(encoding="utf-8"))
    examples: list[KitExample] = []
    for row in rows:
        files = []
        for attachment in row.get("attachments", []):
            path = sample_dir / Path(attachment).name
            if path.is_file():
                files.append((path.name, path.read_bytes()))
        examples.append(KitExample(str(row.get("claim_id", "?")), dict(row), files))
    return examples


def fraud_text(risk: str, signals: Sequence[str]) -> str:
    """Fraud is shown as a signal that triggers a review, never as a proof."""
    label = FRAUD_LABELS.get(risk, risk)
    text = f"Signal de fraude : {label}"
    if signals:
        cleaned = [s.strip().rstrip(".") for s in signals if s.strip()]
        text += f" ({'; '.join(cleaned)})"
    return text + ". C'est un signal qui oriente vers une revue, pas une preuve."


def contract_clause_ids(contract_path: Path) -> list[str]:
    """Clause identifiers ``C-xx`` of the synthetic contract, in order of first appearance."""
    if not contract_path.is_file():
        return []
    found = re.findall(r"\bC-\d{2}\b", contract_path.read_text(encoding="utf-8"))
    return list(dict.fromkeys(found))


def evidence_ids(evidence_body: Mapping[str, Any] | None) -> list[str]:
    """Evidence ids of an ``EvidenceView`` body; empty when the store is null (R0)."""
    store = (evidence_body or {}).get("store")
    if not isinstance(store, Mapping):
        return []
    return [str(e["evidence_id"]) for e in store.get("evidences", []) if "evidence_id" in e]


def review_body(
    reviewer: str,
    decision: str,
    amount: float | None,
    rationale: str,
    citations: Sequence[str],
) -> dict[str, Any]:
    return {
        "reviewer": reviewer.strip(),
        "decision": decision,
        "eligible_amount_eur": amount if decision == "covered" else None,
        "rationale": rationale,
        "citations": list(citations),
    }


def dashboard_counts(summaries: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, int]]:
    """Counts by route, decision, fraud risk and rule, for the dashboard."""
    return {
        key: dict(Counter(str(s.get(key, "?")) for s in summaries))
        for key in ("route", "decision", "fraud_risk", "rule")
    }


__all__ = [
    "DECISION_LABELS",
    "DEFAULT_API_URL",
    "FRAUD_LABELS",
    "ROUTE_LABELS",
    "ApiClient",
    "ApiResult",
    "KitExample",
    "contract_clause_ids",
    "dashboard_counts",
    "evidence_ids",
    "fraud_text",
    "kit_examples",
    "review_body",
]
