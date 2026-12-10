"""FastAPI application exposing the deterministic pipeline (SPEC-11)."""

from __future__ import annotations

from fastapi import FastAPI

from vericlaim.api.models import ApiSettings
from vericlaim.orchestrator import Pipeline


def create_app(settings: ApiSettings | None = None, pipeline: Pipeline | None = None) -> FastAPI:
    """Build an independent application (no global state); see SPEC-11 §3.1."""
    raise NotImplementedError("T-11: the HTTP API is not implemented")


__all__ = ["create_app"]
