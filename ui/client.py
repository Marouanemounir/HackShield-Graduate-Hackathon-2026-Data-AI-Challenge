"""HTTP client and pure display helpers of the Streamlit UI (SPEC-11 §10).

The UI never decides anything: it calls the API server-side and displays what it returns.
Everything here is free of Streamlit so that it can be tested without a browser.
"""

from __future__ import annotations

import json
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

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 300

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
    _closed: bool = field(default=False, repr=False)

    @classmethod
    def from_url(cls, base_url: str) -> ApiClient:
        return cls(httpx.Client(base_url=base_url.rstrip("/")))

    def _call(self, method: str, path: str, timeout: float, **kwargs: Any) -> ApiResult:
        try:
            response = self.http.request(method, path, timeout=timeout, **kwargs)
        except httpx.HTTPError as exc:
            body = {"error": "api_unreachable", "message": f"API injoignable : {exc}"}
            return ApiResult(0, body)
        try:
            body = response.json()
        except ValueError:
            body = {"error": "bad_response", "message": "Réponse non JSON de l'API."}
        return ApiResult(response.status_code, body)

    def health(self) -> ApiResult:
        return self._call("GET", "/health", self.read_timeout_s)

    def submit(self, form: Mapping[str, Any], files: Files) -> ApiResult:
        parts: list[tuple[str, tuple[str | None, Any, str]]] = [
            ("form", (None, json.dumps(form, ensure_ascii=False), "application/json"))
        ]
        parts += [("files", (name, data, "application/octet-stream")) for name, data in files]
        return self._call("POST", "/claims", self.submit_timeout_s, files=parts)

    def claims(self) -> ApiResult:
        return self._call("GET", "/claims", self.read_timeout_s)

    def claim(self, claim_id: str) -> ApiResult:
        return self._call("GET", f"/claims/{claim_id}", self.read_timeout_s)

    def evidence(self, claim_id: str) -> ApiResult:
        return self._call("GET", f"/claims/{claim_id}/evidence", self.read_timeout_s)

    def trace(self, claim_id: str) -> ApiResult:
        return self._call("GET", f"/claims/{claim_id}/trace", self.read_timeout_s)

    def letter(self, claim_id: str) -> ApiResult:
        return self._call("GET", f"/claims/{claim_id}/letter", self.read_timeout_s)

    def review_queue(self) -> ApiResult:
        return self._call("GET", "/review-queue", self.read_timeout_s)

    def review(self, claim_id: str, body: Mapping[str, Any]) -> ApiResult:
        return self._call("POST", f"/claims/{claim_id}/review", self.read_timeout_s, json=body)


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
        text += f" ({', '.join(signals)})"
    return text + ". C'est un signal qui oriente vers une revue, pas une preuve."


def parse_citations(text: str) -> list[str]:
    """Citations typed as ``C-03, ev-form-attachments`` (commas, spaces or new lines)."""
    seen: list[str] = []
    for token in text.replace(",", " ").split():
        if token not in seen:
            seen.append(token)
    return seen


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
    "dashboard_counts",
    "fraud_text",
    "kit_examples",
    "parse_citations",
    "review_body",
]
