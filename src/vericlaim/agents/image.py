"""Image specialist: quality gate, SVG rasterisation, YOLO damage and CLIP zone (SPEC-04).

RED skeleton: public signatures only, every body raises ``NotImplementedError``.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

from vericlaim.contracts import ClaimContext, SpecialistResult

if TYPE_CHECKING:
    from PIL import Image


class ModelUnavailableError(RuntimeError):
    """Raised by a port whose model cannot be loaded (missing weights, impossible import)."""


@dataclass(frozen=True, slots=True)
class Detection:
    damage_type: str
    confidence: float
    box: tuple[float, float, float, float]


class DamageDetector(Protocol):
    @property
    def model_version(self) -> str: ...

    def detect(self, image: Image.Image) -> Sequence[Detection]: ...


class ZeroShotClassifier(Protocol):
    @property
    def model_version(self) -> str: ...

    def probabilities(self, image: Image.Image, prompts: Sequence[str]) -> Sequence[float]: ...


class _Default:
    """Sentinel: argument omitted, use the default port."""


_DEFAULT = _Default()


def default_detector(weights: Path | None = None) -> DamageDetector | None:
    raise NotImplementedError("T-04: default_detector")


def default_zero_shot() -> ZeroShotClassifier | None:
    raise NotImplementedError("T-04: default_zero_shot")


def weights_version(path: Path) -> str:
    raise NotImplementedError("T-04: weights_version")


class ImageSpecialist:
    name = "image"

    def __init__(
        self,
        *,
        detector: DamageDetector | _Default | None = _DEFAULT,
        zero_shot: ZeroShotClassifier | _Default | None = _DEFAULT,
    ) -> None:
        self._detector = detector
        self._zero_shot = zero_shot

    async def run(self, ctx: ClaimContext) -> SpecialistResult:
        raise NotImplementedError("T-04: ImageSpecialist.run")
