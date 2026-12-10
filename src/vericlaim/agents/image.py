"""Image specialist: quality gate, SVG rasterisation, YOLO damage and CLIP zone (SPEC-04).

Every image attachment goes through a quality gate (readability, size, Laplacian sharpness)
before any model sees it. SVG files are sanitised (text, ARIA attributes and external images
removed) then rasterised: only their pixels are analysed. Damage comes from a YOLO detector
trained on VehiDE, or from CLIP zero-shot when the detector is missing; the vehicle zone
always comes from CLIP. Heavy libraries (torch, ultralytics, open_clip) are imported only
inside the real adapters, on first use.
"""

from __future__ import annotations

import asyncio
import hashlib
import importlib
import importlib.util
import io
import json
import logging
import math
import os
import re
import threading
import unicodedata
import xml.etree.ElementTree as ET
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from time import perf_counter
from typing import TYPE_CHECKING, Any, Final, Protocol

from vericlaim.config import (
    IMAGE_CLIP_DAMAGE_PROMPTS,
    IMAGE_CLIP_MODEL,
    IMAGE_CLIP_PRETRAINED,
    IMAGE_CLIP_SEVERITY_PROMPTS,
    IMAGE_CONFIDENCE_DECIMALS,
    IMAGE_DAMAGE_LABELS_FR,
    IMAGE_DAMAGE_MIN_CONFIDENCE,
    IMAGE_DAMAGE_TYPES,
    IMAGE_MIN_SHARPNESS,
    IMAGE_MIN_SIDE_PX,
    IMAGE_SEVERITY_AREA_BOUNDS,
    IMAGE_SEVERITY_FLOOR_BY_TYPE,
    IMAGE_SEVERITY_LABELS_FR,
    IMAGE_SHARPNESS_LONG_SIDE_PX,
    IMAGE_SLUG_MAX_LENGTH,
    IMAGE_SVG_MAX_SIDE_PX,
    IMAGE_SVG_STRIPPED_TAGS,
    IMAGE_VEHIDE_CLASSES,
    IMAGE_YOLO_IMGSZ,
    IMAGE_YOLO_MAX_WEIGHTS_MB,
    IMAGE_YOLO_RAW_CONFIDENCE,
    IMAGE_YOLO_WEIGHTS_ENV,
    IMAGE_YOLO_WEIGHTS_PATH,
    IMAGE_ZONE_PROMPTS,
)
from vericlaim.contracts import (
    Attachment,
    ClaimContext,
    ErrorState,
    Evidence,
    SourceType,
    SpecialistError,
    SpecialistResult,
    SpecialistStatus,
)

if TYPE_CHECKING:
    from PIL import Image

_LOGGER = logging.getLogger(__name__)

_REPO_ROOT: Final[Path] = Path(__file__).resolve().parents[3]
_BYTES_PER_MB: Final[int] = 1024 * 1024
_HASH_CHUNK: Final[int] = 1024 * 1024
_VERSION_HEX_CHARS: Final[int] = 12
_PROBABILITY_SUM_TOLERANCE: Final[float] = 1e-3
_NO_DAMAGE: Final[str] = "none"
_SEVERITY_ORDER: Final[tuple[str, ...]] = ("minor", "moderate", "severe")
_RASTER_SUFFIXES: Final[frozenset[str]] = frozenset({".png", ".jpg", ".jpeg", ".webp"})
_NO_IMAGE_REF: Final[str] = "claim#/attachments"
_LAPLACIAN_CENTRE: Final[float] = 4.0
_WHITE: Final[tuple[int, int, int, int]] = (255, 255, 255, 255)
_XLINK_HREF: Final[str] = "{http://www.w3.org/1999/xlink}href"
_SLUG_SEPARATORS = re.compile(r"[^a-z0-9]+")
_SVG_LENGTH = re.compile(r"^\s*([0-9]*\.?[0-9]+(?:[eE][-+]?[0-9]+)?)\s*(?:px)?\s*$")

#: Fixed error sentences: nothing read from the attachment ever reaches a message (§3.6).
_MESSAGES: Final[dict[str, tuple[ErrorState, str]]] = {
    "no_image": (ErrorState.INVALID_INPUT, "aucune photo de dommage dans le dossier."),
    "image_unreadable": (ErrorState.LOW_QUALITY, "l'image ne peut pas être lue."),
    "image_too_small": (ErrorState.LOW_QUALITY, "l'image est trop petite pour être analysée."),
    "image_blurry": (ErrorState.LOW_QUALITY, "l'image est trop floue pour être analysée."),
    "model_unavailable": (ErrorState.EXTRACTION_FAILED, "aucun modèle d'analyse disponible."),
    "inference_failed": (ErrorState.EXTRACTION_FAILED, "l'analyse de l'image a échoué."),
}


class ModelUnavailableError(RuntimeError):
    """Raised by a port whose model cannot be loaded (missing weights, impossible import)."""


@dataclass(frozen=True, slots=True)
class Detection:
    """One detected damage: canonical type, confidence and normalised xyxy box."""

    damage_type: str
    confidence: float
    box: tuple[float, float, float, float]


class DamageDetector(Protocol):
    """Port of the damage detector (YOLO in production, fakes in tests)."""

    @property
    def model_version(self) -> str: ...

    def detect(self, image: Image.Image) -> Sequence[Detection]: ...


class ZeroShotClassifier(Protocol):
    """Port of the zero-shot classifier: one probability per prompt, summing to one."""

    @property
    def model_version(self) -> str: ...

    def probabilities(self, image: Image.Image, prompts: Sequence[str]) -> Sequence[float]: ...


class _Default:
    """Sentinel: argument omitted, use the default port."""


_DEFAULT = _Default()


# --- default ports and weights ------------------------------------------------------------


def weights_version(path: Path) -> str:
    """``sha256:`` followed by the first 12 hex characters of the file digest (REQ-11)."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(_HASH_CHUNK):
            digest.update(chunk)
    return "sha256:" + digest.hexdigest()[:_VERSION_HEX_CHARS]


def _weights_path(weights: Path | None) -> Path:
    if weights is not None:
        return weights
    configured = os.environ.get(IMAGE_YOLO_WEIGHTS_ENV) or IMAGE_YOLO_WEIGHTS_PATH
    path = Path(configured)
    return path if path.is_absolute() else _REPO_ROOT / path


def _module_available(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def default_detector(weights: Path | None = None) -> DamageDetector | None:
    """YOLO adapter if the weights exist, are small enough and ultralytics is installed.

    Nothing heavy is imported here: the model loads on the first ``detect`` call.
    """
    path = _weights_path(weights)
    try:
        if not path.is_file() or path.stat().st_size > IMAGE_YOLO_MAX_WEIGHTS_MB * _BYTES_PER_MB:
            return None
    except OSError:
        return None
    if not _module_available("ultralytics"):
        return None
    return _YoloDetector(path)


def default_zero_shot() -> ZeroShotClassifier | None:
    """CLIP adapter if open_clip is installed; the model loads on first use."""
    if not _module_available("open_clip"):
        return None
    return _ClipClassifier()


class _YoloDetector:
    """Ultralytics YOLO trained on VehiDE, CPU inference, loaded on the first call."""

    def __init__(self, weights: Path) -> None:
        self._weights = weights
        self._version: str | None = None
        self._model: Any = None
        self._failed = False
        self._lock = threading.Lock()

    @property
    def model_version(self) -> str:
        if self._version is None:
            self._version = weights_version(self._weights)
        return self._version

    def _load(self) -> Any:
        with self._lock:
            if self._model is None:
                if self._failed:
                    raise ModelUnavailableError("YOLO weights could not be loaded")
                try:
                    ultralytics = importlib.import_module("ultralytics")
                    self._model = ultralytics.YOLO(str(self._weights), task="detect")
                except Exception as exc:
                    self._failed = True
                    raise ModelUnavailableError("YOLO weights could not be loaded") from exc
            return self._model

    def warmup(self) -> None:
        """Load the model now, outside the timed path; a failure leaves the port absent."""
        try:
            self._load()
        except Exception:  # the run falls back to model_unavailable
            return

    def detect(self, image: Image.Image) -> Sequence[Detection]:
        model = self._load()
        results = model.predict(
            source=image,
            imgsz=IMAGE_YOLO_IMGSZ,
            conf=IMAGE_YOLO_RAW_CONFIDENCE,
            device="cpu",
            verbose=False,
        )
        names: dict[int, str] = model.names
        detections: list[Detection] = []
        for result in results:
            boxes = result.boxes
            if boxes is None:
                continue
            for xyxyn, confidence, cls in zip(
                boxes.xyxyn.tolist(), boxes.conf.tolist(), boxes.cls.tolist(), strict=True
            ):
                raw = names[int(cls)]
                x1, y1, x2, y2 = (float(v) for v in xyxyn)
                detections.append(
                    Detection(
                        damage_type=IMAGE_VEHIDE_CLASSES.get(raw, raw),
                        confidence=float(confidence),
                        box=(x1, y1, x2, y2),
                    )
                )
        return detections


class _ClipClassifier:
    """open_clip zero-shot classifier on CPU; prompt embeddings are cached."""

    def __init__(self) -> None:
        self._loaded: tuple[Any, Any, Any, Any] | None = None
        self._failed = False
        self._text_cache: dict[tuple[str, ...], Any] = {}
        self._lock = threading.Lock()

    @property
    def model_version(self) -> str:
        return f"{IMAGE_CLIP_MODEL}/{IMAGE_CLIP_PRETRAINED}"

    def _load(self) -> tuple[Any, Any, Any, Any]:
        with self._lock:
            if self._loaded is None:
                if self._failed:
                    raise ModelUnavailableError("CLIP model could not be loaded")
                try:
                    torch = importlib.import_module("torch")
                    open_clip = importlib.import_module("open_clip")
                    model, _train, preprocess = open_clip.create_model_and_transforms(
                        IMAGE_CLIP_MODEL, pretrained=IMAGE_CLIP_PRETRAINED, device="cpu"
                    )
                    model.eval()
                    tokenizer = open_clip.get_tokenizer(IMAGE_CLIP_MODEL)
                except Exception as exc:
                    self._failed = True
                    raise ModelUnavailableError("CLIP model could not be loaded") from exc
                self._loaded = (torch, model, preprocess, tokenizer)
            return self._loaded

    def warmup(self) -> None:
        """Load the model now, outside the timed path; a failure leaves the port absent."""
        try:
            self._load()
        except Exception:  # the run falls back to model_unavailable
            return

    def probabilities(self, image: Image.Image, prompts: Sequence[str]) -> Sequence[float]:
        torch, model, preprocess, tokenizer = self._load()
        key = tuple(prompts)
        with torch.inference_mode():
            text = self._text_cache.get(key)
            if text is None:
                text = model.encode_text(tokenizer(list(key)))
                text = text / text.norm(dim=-1, keepdim=True)
                self._text_cache[key] = text
            features = model.encode_image(preprocess(image).unsqueeze(0))
            features = features / features.norm(dim=-1, keepdim=True)
            logits = model.logit_scale.exp() * features @ text.T
            probabilities: list[float] = logits.softmax(dim=-1)[0].tolist()
        return probabilities


# --- loading and quality gate --------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Loaded:
    image: Image.Image
    from_svg: bool
    sharpness: float


class _Rejected(Exception):
    """An image stopped by the quality gate, with its error code."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _local_name(tag: object) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _sanitize_svg(text: str) -> str:
    """Drop text-bearing elements, ARIA attributes and non-inline images (§3.2)."""
    if "<!DOCTYPE" in text or "<!ENTITY" in text:
        raise ValueError("DTD declarations are refused")
    root = ET.fromstring(text)
    if _local_name(root.tag) != "svg":
        raise ValueError("not an SVG document")
    stack = [root]
    while stack:
        element = stack.pop()
        for child in list(element):
            name = _local_name(child.tag)
            href = child.get("href") or child.get(_XLINK_HREF) or ""
            if name in IMAGE_SVG_STRIPPED_TAGS or (
                name == "image" and not href.strip().startswith("data:")
            ):
                element.remove(child)
            else:
                stack.append(child)
        for attribute in [a for a in element.attrib if _local_name(a).startswith("aria-")]:
            del element.attrib[attribute]
    return ET.tostring(root, encoding="unicode")


def _flatten(image: Image.Image) -> Image.Image:
    from PIL import Image

    if image.mode in ("RGBA", "LA", "PA") or "transparency" in image.info:
        rgba = image.convert("RGBA")
        background = Image.new("RGBA", rgba.size, _WHITE)
        return Image.alpha_composite(background, rgba).convert("RGB")
    return image.convert("RGB")


def _rasterize(
    svg: str,
    zoom: float | None = None,
    *,
    width: int | None = None,
    height: int | None = None,
) -> Image.Image:
    """Render with resvg; ``width`` and ``height`` together fit the image inside that box."""
    import resvg_py
    from PIL import Image

    data = resvg_py.svg_to_bytes(
        svg_string=svg, skip_system_fonts=True, zoom=zoom, width=width, height=height
    )
    rendered = Image.open(io.BytesIO(bytes(data)))
    rendered.load()
    return rendered


def _svg_length(value: str | None) -> float | None:
    """A plain or ``px`` length; any other unit or a percentage is treated as unreadable."""
    match = _SVG_LENGTH.match(value or "")
    if match is None:
        return None
    length = float(match.group(1))
    return length if math.isfinite(length) and length > 0 else None


def _svg_intrinsic_size(svg: str) -> tuple[float, float] | None:
    """Width and height from the root attributes, completed by the viewBox ratio."""
    root = ET.fromstring(svg)
    width, height = _svg_length(root.get("width")), _svg_length(root.get("height"))
    box: tuple[float, float] | None = None
    parts = (root.get("viewBox") or "").replace(",", " ").split()
    if len(parts) == 4:
        try:
            box_w, box_h = float(parts[2]), float(parts[3])
        except ValueError:
            box_w = box_h = 0.0
        if math.isfinite(box_w) and math.isfinite(box_h) and box_w > 0 and box_h > 0:
            box = (box_w, box_h)
    if width is not None and height is not None:
        return width, height
    if box is not None:
        if width is not None:
            return width, width * box[1] / box[0]
        if height is not None:
            return height * box[0] / box[1], height
        return box
    return None


def _render_svg(path: Path) -> Image.Image:
    """Sanitised SVG rendered once, its long side capped before the first render (§3.2)."""
    from PIL import Image

    svg = _sanitize_svg(path.read_text(encoding="utf-8"))
    size = _svg_intrinsic_size(svg)
    if size is None:
        # Unreadable intrinsic size: render inside the bounded square, aspect kept.
        rendered = _rasterize(svg, width=IMAGE_SVG_MAX_SIDE_PX, height=IMAGE_SVG_MAX_SIDE_PX)
    else:
        long_side = max(size)
        zoom = IMAGE_SVG_MAX_SIDE_PX / long_side if long_side > IMAGE_SVG_MAX_SIDE_PX else None
        rendered = _rasterize(svg, zoom)
    if max(rendered.size) > IMAGE_SVG_MAX_SIDE_PX:  # rounding guard, never a second render
        rendered.thumbnail((IMAGE_SVG_MAX_SIDE_PX, IMAGE_SVG_MAX_SIDE_PX), Image.Resampling.LANCZOS)
    return _flatten(rendered)


def _read_raster(path: Path) -> Image.Image:
    from PIL import Image, ImageOps

    with Image.open(path) as opened:
        opened.load()
        oriented = ImageOps.exif_transpose(opened)
        return _flatten(oriented)


def _sharpness(image: Image.Image) -> float:
    """Population variance of the 4-neighbour Laplacian on the grey image (§3.2)."""
    import numpy as np
    from PIL import Image

    grey = image.convert("L")
    long_side = max(grey.size)
    if long_side > IMAGE_SHARPNESS_LONG_SIDE_PX:
        scale = IMAGE_SHARPNESS_LONG_SIDE_PX / long_side
        size = (max(1, round(grey.width * scale)), max(1, round(grey.height * scale)))
        grey = grey.resize(size, Image.Resampling.LANCZOS)
    pixels = np.asarray(grey, dtype=np.float64)
    if pixels.shape[0] < 3 or pixels.shape[1] < 3:
        return 0.0
    laplacian = (
        pixels[:-2, 1:-1]
        + pixels[2:, 1:-1]
        + pixels[1:-1, :-2]
        + pixels[1:-1, 2:]
        - _LAPLACIAN_CENTRE * pixels[1:-1, 1:-1]
    )
    return float(laplacian.var())


def _load_checked(path: Path) -> _Loaded:
    from_svg = path.suffix.lower() == ".svg"
    try:
        image = _render_svg(path) if from_svg else _read_raster(path)
    except Exception as exc:  # any read or render failure, DecompressionBombError included
        raise _Rejected("image_unreadable") from exc
    if min(image.size) < IMAGE_MIN_SIDE_PX:
        raise _Rejected("image_too_small")
    sharpness = _sharpness(image)
    if sharpness < IMAGE_MIN_SHARPNESS:
        raise _Rejected("image_blurry")
    return _Loaded(image=image, from_svg=from_svg, sharpness=sharpness)


# --- identifiers ---------------------------------------------------------------------------


def _base_slug(declared: str) -> str:
    stem = PurePosixPath(declared.replace("\\", "/")).stem
    ascii_only = "".join(
        c for c in unicodedata.normalize("NFKD", stem) if not unicodedata.combining(c)
    )
    slug = _SLUG_SEPARATORS.sub("-", ascii_only.lower()).strip("-")
    slug = slug[:IMAGE_SLUG_MAX_LENGTH].rstrip("-")
    return slug or "image"


def _slugs(images: Sequence[Attachment]) -> list[str]:
    taken: set[str] = set()
    slugs: list[str] = []
    for rank, piece in enumerate(images, start=1):
        slug = _base_slug(piece.path)
        while slug in taken:
            slug = f"{slug}-{rank}"
        taken.add(slug)
        slugs.append(slug)
    return slugs


# --- analysis ------------------------------------------------------------------------------


class _InvalidOutput(Exception):
    """A port returned an output that breaks the §3.3 contract."""


@dataclass(frozen=True, slots=True)
class _Damage:
    damage_type: str
    severity: str
    confidence: float
    model: str
    model_version: str
    boxes: tuple[Detection, ...]


def _is_unit(value: object) -> bool:
    return isinstance(value, int | float) and math.isfinite(value) and 0.0 <= value <= 1.0


def _validate_detections(raw: Sequence[Detection]) -> list[Detection]:
    detections = list(raw)
    for item in detections:
        if not isinstance(item, Detection) or item.damage_type not in IMAGE_DAMAGE_TYPES:
            raise _InvalidOutput("unknown damage type")
        if not _is_unit(item.confidence):
            raise _InvalidOutput("confidence out of range")
        if len(item.box) != 4 or not all(_is_unit(v) for v in item.box):
            raise _InvalidOutput("box not normalised")
        x1, y1, x2, y2 = item.box
        if not (x1 < x2 and y1 < y2):
            raise _InvalidOutput("degenerate box")
    return detections


def _validate_probabilities(raw: Sequence[float], expected: int) -> list[float]:
    values = list(raw)
    if len(values) != expected or not all(_is_unit(v) for v in values):
        raise _InvalidOutput("probabilities out of range")
    if abs(sum(values) - 1.0) > _PROBABILITY_SUM_TOLERANCE:
        raise _InvalidOutput("probabilities do not sum to one")
    return [float(v) for v in values]


def _argmax(keys: Sequence[str], values: Sequence[float]) -> tuple[str, float]:
    """Key of the highest value; the first one wins a tie."""
    best = 0
    for index, value in enumerate(values):
        if value > values[best]:
            best = index
    return keys[best], values[best]


def _ask(port: ZeroShotClassifier, image: Image.Image, prompts: dict[str, str]) -> list[float]:
    texts = list(prompts.values())
    return _validate_probabilities(port.probabilities(image, texts), len(texts))


def _area(box: tuple[float, float, float, float]) -> float:
    x1, y1, x2, y2 = box
    return (x2 - x1) * (y2 - y1)


def _severity_from(kept: Sequence[Detection]) -> str:
    largest = max(_area(d.box) for d in kept)
    low, high = IMAGE_SEVERITY_AREA_BOUNDS
    by_area = "minor" if largest < low else "moderate" if largest < high else "severe"
    ranks = [_SEVERITY_ORDER.index(by_area)]
    ranks += [
        _SEVERITY_ORDER.index(IMAGE_SEVERITY_FLOOR_BY_TYPE[d.damage_type])
        for d in kept
        if d.damage_type in IMAGE_SEVERITY_FLOOR_BY_TYPE
    ]
    return _SEVERITY_ORDER[max(ranks)]


def _damage_from_detections(raw: Sequence[Detection], version: str) -> _Damage:
    detections = _validate_detections(raw)
    kept = sorted(
        (d for d in detections if d.confidence >= IMAGE_DAMAGE_MIN_CONFIDENCE),
        key=lambda d: (-d.confidence, d.box),
    )
    if not kept:
        max_damage = max((d.confidence for d in detections), default=0.0)
        return _Damage(_NO_DAMAGE, _NO_DAMAGE, 1.0 - max_damage, "yolo", version, ())
    first = kept[0]
    return _Damage(
        first.damage_type, _severity_from(kept), first.confidence, "yolo", version, tuple(kept)
    )


def _damage_from_clip(port: ZeroShotClassifier, image: Image.Image) -> _Damage:
    keys = list(IMAGE_CLIP_DAMAGE_PROMPTS)
    probabilities = _ask(port, image, IMAGE_CLIP_DAMAGE_PROMPTS)
    key, probability = _argmax(keys, probabilities)
    version = port.model_version
    if key != _NO_DAMAGE and probability >= IMAGE_DAMAGE_MIN_CONFIDENCE:
        severities = _ask(port, image, IMAGE_CLIP_SEVERITY_PROMPTS)
        severity, _ = _argmax(list(IMAGE_CLIP_SEVERITY_PROMPTS), severities)
        return _Damage(key, severity, probability, "clip", version, ())
    max_damage = max(
        (p for k, p in zip(keys, probabilities, strict=True) if k != _NO_DAMAGE), default=0.0
    )
    return _Damage(_NO_DAMAGE, _NO_DAMAGE, 1.0 - max_damage, "clip", version, ())


def _round(value: float) -> float:
    return round(float(value), IMAGE_CONFIDENCE_DECIMALS)


def _claim_text(damage: _Damage, zone: str) -> str:
    if damage.damage_type == _NO_DAMAGE:
        return f"L'image ne montre aucun dommage visible sur la zone {zone}."
    return (
        f"L'image montre un dommage {IMAGE_SEVERITY_LABELS_FR[damage.severity]} "
        f"de type {IMAGE_DAMAGE_LABELS_FR[damage.damage_type]} sur la zone {zone}."
    )


def _evidence(
    slug: str,
    piece: Attachment,
    loaded: _Loaded,
    damage: _Damage,
    zone: tuple[str, float, str],
) -> Evidence:
    zone_key, zone_confidence, zone_version = zone
    return Evidence(
        evidence_id=f"ev-image-{slug}",
        source_type=SourceType.IMAGE,
        source_ref=piece.path,
        claim=_claim_text(damage, zone_key),
        confidence=_round(min(damage.confidence, zone_confidence)),
        attributes={
            "zone": zone_key,
            "severity": damage.severity,
            "damage_type": damage.damage_type,
            "damage_confidence": _round(damage.confidence),
            "zone_confidence": _round(zone_confidence),
            "model": damage.model,
            "model_version": damage.model_version,
            "zone_model_version": zone_version,
            "boxes": [
                {
                    "damage_type": d.damage_type,
                    "confidence": _round(d.confidence),
                    "box": [_round(v) for v in d.box],
                }
                for d in damage.boxes
            ],
            "width": loaded.image.width,
            "height": loaded.image.height,
            "sharpness": _round(loaded.sharpness),
            "rasterized_from_svg": loaded.from_svg,
        },
    )


def _error(code: str, source_ref: str) -> SpecialistError:
    state, sentence = _MESSAGES[code]
    return SpecialistError(state=state, source_ref=source_ref, message=f"{code}: {sentence}")


def _status(errors: Sequence[SpecialistError]) -> SpecialistStatus:
    states = {e.state for e in errors}
    if ErrorState.INVALID_INPUT in states:
        return SpecialistStatus.INVALID_INPUT
    if ErrorState.EXTRACTION_FAILED in states:
        return SpecialistStatus.EXTRACTION_FAILED
    if ErrorState.LOW_QUALITY in states:
        return SpecialistStatus.LOW_QUALITY
    return SpecialistStatus.OK


# --- specialist ----------------------------------------------------------------------------


class ImageSpecialist:
    """SPEC-00 specialist: one ``ev-image-*`` evidence per usable image attachment."""

    name = "image"

    def __init__(
        self,
        *,
        detector: DamageDetector | _Default | None = _DEFAULT,
        zero_shot: ZeroShotClassifier | _Default | None = _DEFAULT,
    ) -> None:
        self._detector: DamageDetector | None = (
            default_detector() if isinstance(detector, _Default) else detector
        )
        self._zero_shot: ZeroShotClassifier | None = (
            default_zero_shot() if isinstance(zero_shot, _Default) else zero_shot
        )

    def warmup(self) -> None:
        """Preload the default models without analysing anything; never raises.

        Called by ``Pipeline.warmup()`` at start-up. A port without ``warmup`` (an injected
        double) is left alone; a failing load is logged and keeps its fallback.
        """
        for port_name, port in (("detector", self._detector), ("zero_shot", self._zero_shot)):
            hook = getattr(port, "warmup", None)
            if not callable(hook):
                continue
            try:
                hook()
            except Exception as exc:  # warm-up must never stop the start-up
                _LOGGER.warning(
                    json.dumps(
                        {
                            "step": "image_warmup",
                            "port": port_name,
                            "status": "error",
                            "detail": type(exc).__name__,
                        }
                    )
                )

    async def run(self, ctx: ClaimContext) -> SpecialistResult:
        started = perf_counter()
        images = [piece for piece in ctx.claim.attachments if piece.kind == "image"]
        if images:
            evidences, errors = await asyncio.to_thread(self._analyse_all, ctx.base_dir, images)
        else:
            evidences, errors = [], [_error("no_image", _NO_IMAGE_REF)]
        result = SpecialistResult(
            agent=self.name,
            status=_status(errors),
            evidences=evidences,
            errors=errors,
            duration_ms=(perf_counter() - started) * 1000,
        )
        _LOGGER.info(
            "%s",
            json.dumps(
                {
                    "claim_id": ctx.claim.claim_id,
                    "step": self.name,
                    "duration_ms": result.duration_ms,
                    "status": result.status.value,
                }
            ),
        )
        return result

    def _analyse_all(
        self, base_dir: Path, images: Sequence[Attachment]
    ) -> tuple[list[Evidence], list[SpecialistError]]:
        evidences: list[Evidence] = []
        errors: list[SpecialistError] = []
        for slug, piece in zip(_slugs(images), images, strict=True):
            try:
                loaded = _load_checked(base_dir / piece.path)
                evidences.append(self._analyse(slug, piece, loaded))
            except _Rejected as rejected:
                errors.append(_error(rejected.code, piece.path))
        return evidences, errors

    def _analyse(self, slug: str, piece: Attachment, loaded: _Loaded) -> Evidence:
        """Damage then zone for one usable image; raises ``_Rejected`` with an extraction code."""
        if self._zero_shot is None:
            raise _Rejected("model_unavailable")
        zero_shot = self._zero_shot
        try:
            damage = self._damage(zero_shot, loaded.image)
            probabilities = _ask(zero_shot, loaded.image, IMAGE_ZONE_PROMPTS)
        except ModelUnavailableError:
            self._zero_shot = None
            raise _Rejected("model_unavailable") from None
        except Exception:
            raise _Rejected("inference_failed") from None
        zone, zone_confidence = _argmax(list(IMAGE_ZONE_PROMPTS), probabilities)
        return _evidence(
            slug, piece, loaded, damage, (zone, zone_confidence, zero_shot.model_version)
        )

    def _damage(self, zero_shot: ZeroShotClassifier, image: Image.Image) -> _Damage:
        detector = self._detector
        if detector is not None:
            try:
                return _damage_from_detections(detector.detect(image), detector.model_version)
            except ModelUnavailableError:
                self._detector = None
        return _damage_from_clip(zero_shot, image)
