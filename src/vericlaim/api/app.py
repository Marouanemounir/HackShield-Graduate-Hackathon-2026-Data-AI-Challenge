"""FastAPI application exposing the deterministic pipeline (SPEC-11).

The API never decides anything: it validates the HTTP envelope, stores what it receives
under ``runs_dir``, runs :meth:`Pipeline.process` and serves the outcome unchanged. Human
reviews are stored next to it, append-only, and never rewrite ``outcome.json``.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import secrets
import time
from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException as StarletteHTTPException

from vericlaim import __version__
from vericlaim.agents.contract_rag import ContractIndex
from vericlaim.api.models import (
    ApiError,
    ApiSettings,
    ClaimDetail,
    ClaimSummary,
    EvidenceView,
    Health,
    HumanReview,
    HumanReviewRequest,
    LetterView,
    ReviewQueueItem,
    TraceView,
)
from vericlaim.api.storage import (
    ATTACHMENTS_DIR,
    RunMeta,
    RunStore,
    is_valid_claim_id,
    sanitize_filename,
    unique_names,
)
from vericlaim.contracts import ErrorState, Route
from vericlaim.ingest import load_policies
from vericlaim.orchestrator import ClaimOutcome, Pipeline

logger = logging.getLogger("vericlaim.api")

_SIGNATURES: dict[str, Callable[[bytes], bool]] = {
    ".pdf": lambda b: b.startswith(b"%PDF-"),
    ".png": lambda b: b.startswith(b"\x89PNG\r\n\x1a\n"),
    ".jpg": lambda b: b.startswith(b"\xff\xd8\xff"),
    ".jpeg": lambda b: b.startswith(b"\xff\xd8\xff"),
    ".webp": lambda b: b[:4] == b"RIFF" and b[8:12] == b"WEBP",
    ".svg": lambda b: _utf8(b) is not None and "<svg" in (_utf8(b) or ""),
    ".txt": lambda b: _utf8(b) is not None,
    ".md": lambda b: _utf8(b) is not None,
}

#: (method, path regex, log step); the first group, when present, is the claim id.
_LOGGED_ROUTES: tuple[tuple[str, re.Pattern[str], str], ...] = tuple(
    (method, re.compile(pattern), step)
    for method, pattern, step in (
        ("GET", r"^/health$", "api:health"),
        ("POST", r"^/claims$", "api:submit"),
        ("GET", r"^/claims$", "api:list"),
        ("GET", r"^/claims/([^/]+)$", "api:get"),
        ("GET", r"^/claims/([^/]+)/evidence$", "api:evidence"),
        ("GET", r"^/claims/([^/]+)/trace$", "api:trace"),
        ("GET", r"^/claims/([^/]+)/letter$", "api:letter"),
        ("GET", r"^/review-queue$", "api:review_queue"),
        ("POST", r"^/claims/([^/]+)/review$", "api:review"),
    )
)


#: OpenAPI description of the multipart body (parsed by hand in the route, so that the
#: envelope checks of SPEC-11 §3.5 keep their order); lets Swagger UI offer the fields.
_SUBMIT_BODY: dict[str, Any] = {
    "required": True,
    "content": {
        "multipart/form-data": {
            "schema": {
                "type": "object",
                "required": ["form"],
                "properties": {
                    "form": {
                        "type": "string",
                        "description": "Formulaire du dossier, objet JSON (synthétique).",
                    },
                    "files": {
                        "type": "array",
                        "items": {"type": "string", "format": "binary"},
                        "description": "Pièces jointes (svg, png, jpg, webp, pdf, txt, md).",
                    },
                },
            }
        }
    },
}


def _utf8(data: bytes) -> str | None:
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


class ApiFailure(Exception):
    """An HTTP error of the §3.9 table, rendered as :class:`ApiError`."""

    def __init__(
        self,
        status: int,
        error: str,
        message: str,
        error_state: ErrorState | None = None,
        fields: Sequence[str] = (),
    ) -> None:
        super().__init__(message)
        self.status = status
        self.body = ApiError(
            error=error, message=message, error_state=error_state, fields=list(fields)
        )


def _invalid(message: str, fields: Sequence[str] = ()) -> ApiFailure:
    return ApiFailure(422, "invalid_input", message, ErrorState.INVALID_INPUT, fields)


def _too_large(message: str, fields: Sequence[str]) -> ApiFailure:
    return ApiFailure(413, "payload_too_large", message, ErrorState.INVALID_INPUT, fields)


def _unsupported(message: str, fields: Sequence[str]) -> ApiFailure:
    return ApiFailure(415, "unsupported_media_type", message, ErrorState.INVALID_INPUT, fields)


def _unknown_claim() -> ApiFailure:
    return ApiFailure(404, "unknown_claim", "Dossier inconnu.")


def _pipeline_error() -> ApiFailure:
    return ApiFailure(
        500,
        "pipeline_error",
        "Le pipeline n'a pas pu traiter le dossier ; une revue humaine est nécessaire.",
        ErrorState.NEEDS_HUMAN_REVIEW,
    )


def _json(status: int, error: ApiError) -> JSONResponse:
    return JSONResponse(status_code=status, content=error.model_dump(mode="json"))


def _reject_constant(value: str) -> Any:
    raise ValueError(f"non-standard JSON constant {value}")


def _parse_form(text: str | None) -> dict[str, Any]:
    if text is None:
        raise _invalid("Le champ « form » est absent.", ["form"])
    try:
        parsed = json.loads(text, parse_constant=_reject_constant)
    except (ValueError, RecursionError) as exc:
        raise _invalid("Le champ « form » n'est pas un JSON valide.", ["form"]) from exc
    if not isinstance(parsed, dict):
        raise _invalid("Le champ « form » doit être un objet JSON.", ["form"])
    return parsed


def _summary(detail: ClaimDetail) -> ClaimSummary:
    decision = detail.outcome.decision
    return ClaimSummary(
        claim_id=detail.claim_id,
        submitted_at=detail.submitted_at,
        decision=decision.decision,
        route=decision.route,
        fraud_risk=detail.outcome.fraud_risk,
        rule=detail.outcome.rule,
        needs_human_review=decision.needs_human_review,
        human_reviews=len(detail.human_reviews),
    )


def _queue_item(detail: ClaimDetail) -> ReviewQueueItem:
    decision = detail.outcome.decision
    return ReviewQueueItem(
        claim_id=detail.claim_id,
        submitted_at=detail.submitted_at,
        route=decision.route,
        rule=detail.outcome.rule,
        error_states=decision.error_states,
        fraud_signals=decision.fraud_signals,
        fraud_risk=detail.outcome.fraud_risk,
    )


def _validation_fields(exc: RequestValidationError) -> list[str]:
    """Top-level field names, without the ``body`` prefix nor list indices."""
    fields: list[str] = []
    for error in exc.errors():
        loc = [part for part in error.get("loc", ()) if part != "body"]
        if loc and isinstance(loc[0], str) and loc[0] not in fields:
            fields.append(loc[0])
    return fields


def create_app(settings: ApiSettings | None = None, pipeline: Pipeline | None = None) -> FastAPI:
    """Build an independent application (no global state); see SPEC-11 §3.1."""
    settings = settings or ApiSettings()
    runs_dir = settings.runs_dir.resolve()
    runs_dir.mkdir(parents=True, exist_ok=True)
    index = ContractIndex.from_markdown(settings.contract_path)
    policies = load_policies(settings.policies_path)
    pipe = pipeline if pipeline is not None else Pipeline(index)
    store = RunStore(runs_dir)
    review_lock = asyncio.Lock()

    app = FastAPI(
        title="VeriClaim API",
        version=__version__,
        description="Prototype — données synthétiques uniquement. Le score de fraude est un "
        "signal, jamais une preuve.",
        redoc_url=None,
    )
    app.state.settings = settings
    app.state.pipeline = pipe
    app.state.contract_index = index
    app.state.policies = policies
    app.state.store = store
    app.state.review_lock = review_lock

    # --- errors -----------------------------------------------------------------------------

    @app.exception_handler(ApiFailure)
    async def _on_api_failure(_: Request, exc: ApiFailure) -> JSONResponse:
        return _json(exc.status, exc.body)

    @app.exception_handler(RequestValidationError)
    async def _on_validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        failure = _invalid("Corps de requête invalide.", _validation_fields(exc))
        return _json(failure.status, failure.body)

    @app.exception_handler(StarletteHTTPException)
    async def _on_http(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        if exc.status_code == 404:
            body = ApiError(error="not_found", message="Ressource introuvable.")
        elif exc.status_code == 405:
            body = ApiError(error="method_not_allowed", message="Méthode non permise.")
        elif exc.status_code < 500:
            failure = _invalid("Requête invalide.")
            return _json(failure.status, failure.body)
        else:
            body = ApiError(
                error="internal_error",
                message="Erreur interne.",
                error_state=ErrorState.NEEDS_HUMAN_REVIEW,
            )
        return _json(exc.status_code, body)

    @app.exception_handler(Exception)
    async def _on_unexpected(_: Request, __: Exception) -> JSONResponse:
        body = ApiError(
            error="internal_error",
            message="Erreur interne.",
            error_state=ErrorState.NEEDS_HUMAN_REVIEW,
        )
        return _json(500, body)

    # --- one structured log per request -----------------------------------------------------

    @app.middleware("http")
    async def _log_request(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        started = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            # Unexpected errors are rendered 500 outside this middleware: still log them once.
            _log_once(request, started, 500)
            raise
        _log_once(request, started, response.status_code)
        return response

    def _log_once(request: Request, started: float, status: int) -> None:
        path = request.url.path
        for method, pattern, step in _LOGGED_ROUTES:
            match = pattern.match(path)
            if request.method != method or match is None:
                continue
            claim_id = getattr(request.state, "claim_id", None)
            if claim_id is None and match.groups():
                candidate = request.path_params.get("claim_id") or match.group(1)
                claim_id = candidate if is_valid_claim_id(candidate) else None
            payload = {
                "claim_id": claim_id,
                "step": step,
                "duration_ms": round((time.perf_counter() - started) * 1000, 3),
                "status": status,
            }
            logger.info(json.dumps(payload))
            return

    # --- helpers bound to this app ----------------------------------------------------------

    def known(claim_id: str) -> ClaimDetail:
        # The pattern is checked before any path is built: no disk access otherwise.
        if not is_valid_claim_id(claim_id) or not store.is_complete(claim_id):
            raise _unknown_claim()
        return store.detail(claim_id)

    async def read_parts(request: Request) -> tuple[str | None, list[UploadFile]]:
        content_type = request.headers.get("content-type", "")
        if content_type.split(";", 1)[0].strip().lower() != "multipart/form-data":
            raise _invalid("Le dépôt doit être envoyé en multipart/form-data.")
        try:
            data = await request.form(
                max_files=settings.max_attachments,
                max_part_size=settings.max_form_bytes + 1,
            )
        except StarletteHTTPException as exc:
            if "maximum size" in str(exc.detail):
                raise _too_large("Le champ « form » est trop volumineux.", ["form"]) from exc
            raise _invalid("Corps multipart invalide.") from exc
        form_text: str | None = None
        uploads: list[UploadFile] = []
        for key, value in data.multi_items():
            if key == "form":
                if not isinstance(value, str) or form_text is not None:
                    raise _invalid("Le champ « form » doit être une seule partie texte.", ["form"])
                form_text = value
            elif key == "files" and not isinstance(value, str):
                uploads.append(value)
            else:
                raise _invalid(f"Partie inattendue : {key}.", [key])
        if len(uploads) > settings.max_attachments:
            raise _invalid("Trop de pièces jointes.", ["files"])
        if form_text is not None and len(form_text.encode("utf-8")) > settings.max_form_bytes:
            raise _too_large("Le champ « form » est trop volumineux.", ["form"])
        return form_text, uploads

    def stored_names(uploads: Sequence[UploadFile]) -> list[str]:
        # Name then extension of each file, in sending order: the first failure wins.
        cleaned: list[str] = []
        for i, upload in enumerate(uploads):
            name = sanitize_filename(upload.filename or "")
            if name is None:
                raise _invalid("Nom de pièce inexploitable.", [f"files[{i}]"])
            if Path(name).suffix.lower() not in settings.allowed_extensions:
                raise _unsupported("Type de pièce non accepté.", [f"files[{i}]"])
            cleaned.append(name)
        return unique_names(cleaned)  # de-duplication keeps each extension

    def reserve(claim_id: str | None) -> tuple[str, Path]:
        if claim_id is not None:
            try:
                return claim_id, store.reserve(claim_id)
            except FileExistsError as exc:
                raise ApiFailure(409, "claim_exists", "Ce dossier a déjà été soumis.") from exc
        while True:
            drawn = f"SANS-ID-{secrets.token_hex(6)}"
            try:
                return drawn, store.reserve(drawn)
            except FileExistsError:
                continue

    async def copy_attachments(
        run: Path, uploads: Sequence[UploadFile], names: Sequence[str]
    ) -> None:
        limit = settings.max_attachment_bytes
        for i, (upload, name) in enumerate(zip(uploads, names, strict=True)):
            content = await upload.read(limit + 1)
            if len(content) > limit:
                raise _too_large("Pièce jointe trop volumineuse.", [f"files[{i}]"])
            check = _SIGNATURES.get(Path(name).suffix.lower())
            if content and (check is None or not check(content)):
                raise _unsupported(
                    "Le contenu de la pièce ne correspond pas à son type.", [f"files[{i}]"]
                )
            (run / ATTACHMENTS_DIR / name).write_bytes(content)

    async def run_pipeline(form: dict[str, Any], run: Path, claim_id: str) -> ClaimOutcome:
        try:
            outcome = await pipe.process(
                form,
                base_dir=run / ATTACHMENTS_DIR,
                policies=policies,
                fallback_id=claim_id,
            )
        except Exception as exc:  # the pipeline already has its own fallbacks
            raise _pipeline_error() from exc
        if not isinstance(outcome, ClaimOutcome) or outcome.claim_id != claim_id:
            raise _pipeline_error()
        return outcome

    # --- routes -----------------------------------------------------------------------------

    @app.get("/health", response_model=Health)
    async def health() -> Health:
        return Health(status="ok", version=__version__)

    @app.post(
        "/claims",
        status_code=201,
        response_model=ClaimDetail,
        openapi_extra={"requestBody": _SUBMIT_BODY},
    )
    async def submit_claim(request: Request, response: Response) -> ClaimDetail:
        form_text, uploads = await read_parts(request)
        form = _parse_form(form_text)
        declared = form.get("claim_id")
        claim_id: str | None = None
        if isinstance(declared, str) and declared:
            if not is_valid_claim_id(declared):
                raise _invalid("Identifiant de dossier invalide.", ["claim_id"])
            claim_id = declared
            request.state.claim_id = claim_id
        names = stored_names(uploads)
        claim_id, run = reserve(claim_id)
        request.state.claim_id = claim_id
        try:
            await copy_attachments(run, uploads, names)
            transmitted = {**form, "attachments": list(names)}
            store.write_form(run, transmitted)
            outcome = await run_pipeline(transmitted, run, claim_id)
            store.write_outcome(run, outcome)
            meta = RunMeta(claim_id=claim_id, submitted_at=datetime.now(UTC), attachments=names)
            store.write_meta(run, meta)
        except BaseException:
            store.discard(run)
            raise
        response.headers["Location"] = f"/claims/{claim_id}"
        return store.detail(claim_id)

    @app.get("/claims", response_model=list[ClaimSummary])
    async def list_claims() -> list[ClaimSummary]:
        return [_summary(detail) for detail in store.details()]

    @app.get("/claims/{claim_id}", response_model=ClaimDetail)
    async def get_claim(claim_id: str) -> ClaimDetail:
        return known(claim_id)

    @app.get("/claims/{claim_id}/evidence", response_model=EvidenceView)
    async def get_evidence(claim_id: str) -> EvidenceView:
        detail = known(claim_id)
        return EvidenceView(claim_id=detail.claim_id, store=detail.outcome.store)

    @app.get("/claims/{claim_id}/trace", response_model=TraceView)
    async def get_trace(claim_id: str) -> TraceView:
        detail = known(claim_id)
        return TraceView(
            claim_id=detail.claim_id,
            trace=detail.outcome.trace,
            specialist_errors=detail.outcome.specialist_errors,
        )

    @app.get("/claims/{claim_id}/letter", response_model=LetterView)
    async def get_letter(claim_id: str) -> LetterView:
        detail = known(claim_id)
        return LetterView(claim_id=detail.claim_id, letter=detail.outcome.letter)

    @app.get("/review-queue", response_model=list[ReviewQueueItem])
    async def review_queue() -> list[ReviewQueueItem]:
        return [
            _queue_item(detail)
            for detail in store.details()
            if detail.outcome.decision.route is not Route.AUTOMATIC and not detail.human_reviews
        ]

    @app.post("/claims/{claim_id}/review", status_code=201, response_model=HumanReview)
    async def submit_review(claim_id: str, body: HumanReviewRequest) -> HumanReview:
        detail = known(claim_id)
        outcome = detail.outcome
        if outcome.decision.route is Route.AUTOMATIC:
            raise ApiFailure(
                409, "not_reviewable", "Ce dossier a été décidé automatiquement, sans revue."
            )
        evidence_ids = outcome.store.ids() if outcome.store is not None else frozenset()
        invalid = [
            citation
            for citation in body.citations
            if (
                citation not in evidence_ids
                if citation.startswith("ev-")
                else index.get(citation) is None
            )
        ]
        if invalid:
            raise ApiFailure(
                422,
                "citation_invalid",
                "Certaines citations n'existent ni dans les preuves du dossier ni dans le contrat.",
                ErrorState.CITATION_INVALID,
                invalid,
            )
        async with review_lock:
            count = len(store.reviews(claim_id))
            review = HumanReview(
                **body.model_dump(),
                review_id=f"rev-{count + 1:03d}",
                claim_id=claim_id,
                reviewed_at=datetime.now(UTC),
            )
            store.append_review(claim_id, review)
        return review

    return app


__all__ = ["ApiFailure", "create_app"]
