"""HTTP API of VeriClaim (SPEC-11). Run: ``uv run uvicorn vericlaim.api:create_app --factory``."""

from vericlaim.api.app import create_app
from vericlaim.api.models import ApiSettings

__all__ = ["ApiSettings", "create_app"]
