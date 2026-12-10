"""On-disk storage of submitted claims and attachment-name sanitising (SPEC-11 §3.6, §3.7)."""

from __future__ import annotations

import json
import os
import re
import shutil
import unicodedata
from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from vericlaim.api.models import ClaimDetail, HumanReview
from vericlaim.config import API_CLAIM_ID_PATTERN, API_MAX_FILENAME_LENGTH
from vericlaim.contracts._base import ContractModel
from vericlaim.orchestrator import ClaimOutcome

_CLAIM_ID = re.compile(API_CLAIM_ID_PATTERN)
_UNSAFE_CHAR = re.compile(r"[^A-Za-z0-9._-]")

FORM_FILE = "form.json"
OUTCOME_FILE = "outcome.json"
META_FILE = "meta.json"
REVIEWS_FILE = "reviews.jsonl"
ATTACHMENTS_DIR = "attachments"


class RunMeta(ContractModel):
    """``meta.json``: written last, it marks a complete submission."""

    claim_id: str
    submitted_at: datetime
    attachments: list[str]


def is_valid_claim_id(value: str) -> bool:
    return _CLAIM_ID.fullmatch(value) is not None


def _split_ext(name: str) -> tuple[str, str]:
    """``("stem", ".ext")`` on the last dot, ``("name", "")`` without one."""
    dot = name.rfind(".")
    if dot <= 0:
        return name, ""
    return name[:dot], name[dot:]


def _fit(stem: str, ext: str, max_length: int) -> str:
    return stem[: max(0, max_length - len(ext))] + ext


def sanitize_filename(raw: str, max_length: int = API_MAX_FILENAME_LENGTH) -> str | None:
    """Safe stored name for an uploaded file, or ``None`` when nothing usable is left."""
    name = unicodedata.normalize("NFKC", raw)
    name = re.split(r"[/\\]", name)[-1]
    name = _UNSAFE_CHAR.sub("_", name)
    name = name.lstrip(".")
    if not name:
        return None
    stem, ext = _split_ext(name)
    if len(ext) >= max_length:
        # No room for even one character of stem: the name cannot be kept within the limit.
        return None
    name = stem + ext.lower()
    if len(name) > max_length:
        name = _fit(stem, ext.lower(), max_length)
    return name or None


def unique_names(names: Sequence[str], max_length: int = API_MAX_FILENAME_LENGTH) -> list[str]:
    """Suffix case-insensitive duplicates with ``-2``, ``-3``… before the extension."""
    used: set[str] = set()
    result: list[str] = []
    for name in names:
        candidate = name
        stem, ext = _split_ext(name)
        counter = 1
        while candidate.lower() in used:
            counter += 1
            candidate = _fit(stem, f"-{counter}{ext}", max_length)
        used.add(candidate.lower())
        result.append(candidate)
    return result


def _read_nofollow(path: Path) -> bytes:
    """Read a managed file, refusing a symbolic link (``OSError``/ELOOP)."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as handle:
        return handle.read()


class RunStore:
    """Reads and writes ``<runs_dir>/<claim_id>/``; every read goes back to the disk."""

    def __init__(self, runs_dir: Path) -> None:
        self.runs_dir = runs_dir

    def run_dir(self, claim_id: str) -> Path:
        if not is_valid_claim_id(claim_id):
            raise ValueError("unsafe claim_id")
        return self.runs_dir / claim_id

    def reserve(self, claim_id: str) -> Path:
        """Exclusive creation of the run directory; ``FileExistsError`` if already taken."""
        run = self.run_dir(claim_id)
        run.mkdir()  # exclusive: the only source of 409
        try:
            (run / ATTACHMENTS_DIR).mkdir()
        except BaseException:
            shutil.rmtree(run, ignore_errors=True)
            raise
        return run

    @staticmethod
    def discard(run: Path) -> None:
        shutil.rmtree(run, ignore_errors=True)

    @staticmethod
    def write_form(run: Path, form: Mapping[str, Any]) -> None:
        (run / FORM_FILE).write_text(json.dumps(form, ensure_ascii=False), encoding="utf-8")

    @staticmethod
    def write_outcome(run: Path, outcome: ClaimOutcome) -> None:
        with (run / OUTCOME_FILE).open("x", encoding="utf-8") as handle:
            handle.write(outcome.model_dump_json())

    @staticmethod
    def write_meta(run: Path, meta: RunMeta) -> None:
        with (run / META_FILE).open("x", encoding="utf-8") as handle:
            handle.write(meta.model_dump_json())

    def is_complete(self, claim_id: str) -> bool:
        """A real (non-link) run directory holding a real ``meta.json``."""
        if not is_valid_claim_id(claim_id):
            return False
        run = self.runs_dir / claim_id
        meta = run / META_FILE
        return not run.is_symlink() and run.is_dir() and not meta.is_symlink() and meta.is_file()

    def claim_ids(self) -> list[str]:
        if not self.runs_dir.is_dir():
            return []
        return [p.name for p in self.runs_dir.iterdir() if self.is_complete(p.name)]

    def _checked_run(self, claim_id: str) -> Path:
        run = self.run_dir(claim_id)
        if run.is_symlink():
            raise FileNotFoundError(claim_id)
        return run

    def meta(self, claim_id: str) -> RunMeta:
        return RunMeta.model_validate_json(_read_nofollow(self._checked_run(claim_id) / META_FILE))

    def outcome(self, claim_id: str) -> ClaimOutcome:
        path = self._checked_run(claim_id) / OUTCOME_FILE
        return ClaimOutcome.model_validate_json(_read_nofollow(path))

    def reviews(self, claim_id: str) -> list[HumanReview]:
        path = self._checked_run(claim_id) / REVIEWS_FILE
        if not path.exists() and not path.is_symlink():
            return []
        # Records are separated by LF only: str.splitlines would also split on U+2028 etc.
        lines = _read_nofollow(path).decode("utf-8").split("\n")
        return [HumanReview.model_validate_json(line) for line in lines if line.strip()]

    def append_review(self, claim_id: str, review: HumanReview) -> None:
        path = self._checked_run(claim_id) / REVIEWS_FILE
        flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW
        fd = os.open(path, flags, 0o644)
        with os.fdopen(fd, "a", encoding="utf-8") as handle:
            handle.write(review.model_dump_json() + "\n")

    def detail(self, claim_id: str) -> ClaimDetail:
        meta = self.meta(claim_id)
        return ClaimDetail(
            claim_id=meta.claim_id,
            submitted_at=meta.submitted_at,
            attachments=meta.attachments,
            outcome=self.outcome(claim_id),
            human_reviews=self.reviews(claim_id),
        )

    def details(self) -> list[ClaimDetail]:
        """Every complete submission, in submission order (``submitted_at``, then ``claim_id``)."""
        found = [self.detail(claim_id) for claim_id in self.claim_ids()]
        return sorted(found, key=lambda d: (d.submitted_at, d.claim_id))


__all__ = ["RunMeta", "RunStore", "is_valid_claim_id", "sanitize_filename", "unique_names"]
