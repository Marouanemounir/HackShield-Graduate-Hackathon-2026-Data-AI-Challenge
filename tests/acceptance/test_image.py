"""SPEC-04 acceptance tests for the image specialist (RED)."""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import subprocess
import sys
import textwrap
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import pytest
import resvg_py
from PIL import Image, ImageFilter

from vericlaim.agents.document import DocumentSpecialist
from vericlaim.agents.image import (
    Detection,
    ImageSpecialist,
    ModelUnavailableError,
    default_detector,
    weights_version,
)
from vericlaim.config import (
    IMAGE_CLIP_DAMAGE_PROMPTS,
    IMAGE_CLIP_SEVERITY_PROMPTS,
    IMAGE_ZONE_PROMPTS,
)
from vericlaim.consistency import audit
from vericlaim.contracts import (
    EVIDENCE_ID_PATTERN,
    Claim,
    ClaimContext,
    ErrorState,
    SourceType,
    SpecialistResult,
    SpecialistStatus,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
KIT_LEFT = "../sample-claim/damage-left-side.svg"
KIT_FRONT = "../sample-claim/damage-front-bumper.svg"
KIT_REAR = "../sample-claim/damage-rear-view.svg"
SENTINEL = "ZQX-SENTINEL-4410"
FORBIDDEN_MODULES = ("torch", "ultralytics", "open_clip", "litellm", "vericlaim.llm")

ZONE = IMAGE_ZONE_PROMPTS
DAMAGE = IMAGE_CLIP_DAMAGE_PROMPTS
SEVERITY = IMAGE_CLIP_SEVERITY_PROMPTS


# --- synthetic images ------------------------------------------------------------------------


def checkerboard(width: int = 640, height: int = 480, cell: int = 16) -> Image.Image:
    image = Image.new("L", (width, height), 255)
    pixels = image.load()
    assert pixels is not None
    for y in range(height):
        for x in range(width):
            if ((x // cell) + (y // cell)) % 2 == 0:
                pixels[x, y] = 0
    return image.convert("RGB")


def write_png(path: Path, image: Image.Image) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, format="PNG")
    return path.as_posix()


def sharp_png(path: Path) -> None:
    write_png(path, checkerboard())


def sanitized_render(svg: str) -> Image.Image:
    """Test-side rendering of a kit SVG without any text (the specialist does its own)."""
    for tag in ("title", "desc", "text"):
        svg = re.sub(rf"<{tag}\b.*?</{tag}>", "", svg, flags=re.DOTALL)
    svg = svg.replace('aria-labelledby="title desc"', "")
    data = resvg_py.svg_to_bytes(svg_string=svg, skip_system_fonts=True)
    return Image.open(io.BytesIO(bytes(data))).convert("RGB")


def pixel_hash(image: Image.Image) -> str:
    return hashlib.sha256(image.tobytes()).hexdigest()


# --- fake ports ------------------------------------------------------------------------------


class FakeYolo:
    """Deterministic detector that records what it received."""

    def __init__(
        self,
        detections: Sequence[Detection] | Callable[[str], Sequence[Detection]] = (),
        *,
        version: str = "fake-yolo-1",
        error: Callable[[int], Exception | None] | None = None,
    ) -> None:
        self.model_version = version
        self._detections = detections
        self._error = error
        self.received: list[dict[str, Any]] = []

    @property
    def calls(self) -> int:
        return len(self.received)

    def detect(self, image: Image.Image) -> Sequence[Detection]:
        digest = pixel_hash(image)
        index = len(self.received)
        self.received.append(
            {
                "size": image.size,
                "mode": image.mode,
                "sha256": digest,
                "origin": image.getpixel((0, 0)),
            }
        )
        if self._error is not None and (exc := self._error(index)) is not None:
            raise exc
        if callable(self._detections):
            return self._detections(digest)
        return self._detections


class FakeClip:
    """Gives 0.70 to the favoured prompt requested and spreads the rest uniformly."""

    model_version = "fake-clip-1"

    def __init__(self, *favored: str, bad_call: int | None = None) -> None:
        self._favored = set(favored)
        self._bad_call = bad_call
        self.received: list[dict[str, Any]] = []

    @property
    def calls(self) -> int:
        return len(self.received)

    def probabilities(self, image: Image.Image, prompts: Sequence[str]) -> Sequence[float]:
        index = len(self.received)
        self.received.append(
            {
                "size": image.size,
                "mode": image.mode,
                "sha256": pixel_hash(image),
                "prompts": list(prompts),
            }
        )
        count = len(prompts)
        if self._bad_call == index:
            return [1.0 / (count + 1)] * (count + 1)
        chosen = next((i for i, p in enumerate(prompts) if p in self._favored), None)
        if chosen is None:
            return [1.0 / count] * count
        rest = 0.30 / (count - 1)
        return [0.70 if i == chosen else rest for i in range(count)]


def box_of_area(area: float) -> tuple[float, float, float, float]:
    return (0.0, 0.0, 1.0, area)


# --- contexts --------------------------------------------------------------------------------


def kit_context(
    data_dir: Path, claim_id: str = "CLM-SYN-001", attachments: list[str] | None = None
) -> ClaimContext:
    dataset = data_dir / "synthetic-dataset"
    claims = json.loads((dataset / "claims.json").read_text(encoding="utf-8"))
    raw = next(claim for claim in claims if claim["claim_id"] == claim_id)
    if attachments is not None:
        raw = {**raw, "attachments": attachments}
    return ClaimContext(claim=Claim.model_validate(raw), policy=None, base_dir=dataset)


def tmp_context(base_dir: Path, attachments: list[str]) -> ClaimContext:
    raw = {
        "claim_id": "CLM-SYN-001",
        "policy_id": "POL-SYN-AUTO-001",
        "incident": {"date": "2026-11-17", "type": "collision", "description": "Synthetic."},
        "estimated_amount_eur": 1850,
        "attachments": attachments,
    }
    return ClaimContext(claim=Claim.model_validate(raw), policy=None, base_dir=base_dir)


async def run_image(ctx: ClaimContext, specialist: ImageSpecialist) -> SpecialistResult:
    assert specialist.name == "image"
    result = await specialist.run(ctx)
    assert isinstance(result, SpecialistResult)
    assert result.agent == "image"
    return result


def stable_dump(result: SpecialistResult) -> dict[str, Any]:
    dumped = result.model_dump(mode="json")
    dumped.pop("duration_ms")
    return dumped


def attrs(result: SpecialistResult, index: int = 0) -> dict[str, Any]:
    return dict(result.evidences[index].attributes)


def assert_no_model_call(*ports: FakeYolo | FakeClip) -> None:
    assert [port.calls for port in ports] == [0] * len(ports)


DENT = Detection("dent", 0.82, (0.3875, 0.4, 0.5167, 0.5643))


# --- AC-1 ------------------------------------------------------------------------------------


@pytest.mark.parametrize("claim_id", ["CLM-SYN-001", "CLM-SYN-003"])
async def test_ac1_kit_left_side_damage_evidence(data_dir: Path, claim_id: str) -> None:
    yolo = FakeYolo([DENT])
    clip = FakeClip(ZONE["portiere avant gauche"])

    result = await run_image(
        kit_context(data_dir, claim_id), ImageSpecialist(detector=yolo, zero_shot=clip)
    )

    assert result.status is SpecialistStatus.OK
    assert result.errors == []
    assert len(result.evidences) == 1
    evidence = result.evidences[0]
    assert evidence.evidence_id == "ev-image-damage-left-side"
    assert evidence.source_type is SourceType.IMAGE
    assert evidence.source_ref == KIT_LEFT
    assert evidence.confidence == 0.7
    assert (
        evidence.claim
        == "L'image montre un dommage modéré de type bosse sur la zone portiere avant gauche."
    )
    attributes = dict(evidence.attributes)
    assert attributes["zone"] == "portiere avant gauche"
    assert attributes["severity"] == "moderate"
    assert attributes["damage_type"] == "dent"
    assert attributes["model"] == "yolo"
    assert attributes["model_version"] == "fake-yolo-1"
    assert attributes["zone_model_version"] == "fake-clip-1"
    assert attributes["damage_confidence"] == 0.82
    assert attributes["zone_confidence"] == 0.7
    assert json.loads(json.dumps(attributes["boxes"])) == [
        {"damage_type": "dent", "confidence": 0.82, "box": [0.3875, 0.4, 0.5167, 0.5643]}
    ]
    assert attributes["width"] == 1200
    assert attributes["height"] == 700
    assert attributes["sharpness"] >= 100
    assert attributes["rasterized_from_svg"] is True
    assert [(r["size"], r["mode"]) for r in yolo.received] == [((1200, 700), "RGB")]
    assert clip.calls >= 1
    assert all((r["size"], r["mode"]) == ((1200, 700), "RGB") for r in clip.received)
    json.dumps(result.model_dump(mode="json"))


# --- AC-2 ------------------------------------------------------------------------------------


async def test_ac2_kit_clean_views_publish_none_severity(data_dir: Path) -> None:
    yolo = FakeYolo([])
    clip = FakeClip(ZONE["pare-chocs avant"])
    ctx = kit_context(data_dir, "CLM-SYN-002", attachments=[KIT_FRONT, KIT_REAR])

    result = await run_image(ctx, ImageSpecialist(detector=yolo, zero_shot=clip))

    assert result.status is SpecialistStatus.OK
    assert result.errors == []
    assert [e.evidence_id for e in result.evidences] == [
        "ev-image-damage-front-bumper",
        "ev-image-damage-rear-view",
    ]
    for evidence in result.evidences:
        attributes = dict(evidence.attributes)
        assert attributes["severity"] == "none"
        assert attributes["damage_type"] == "none"
        assert list(attributes["boxes"]) == []
        assert evidence.confidence == 0.7
        assert attributes["damage_confidence"] == 1.0
        assert attributes["sharpness"] >= 100
        assert (
            evidence.claim
            == "L'image ne montre aucun dommage visible sur la zone pare-chocs avant."
        )
    assert yolo.calls == 2


# --- AC-3 ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("damage_type", "area", "severity"),
    [
        ("dent", 0.005, "minor"),
        ("dent", 0.01, "moderate"),
        ("dent", 0.05, "moderate"),
        ("dent", 0.15, "severe"),
        ("dent", 0.30, "severe"),
        ("broken_glass", 0.005, "moderate"),
    ],
)
async def test_ac3_severity_from_box_area_and_type_floor(
    tmp_path: Path, damage_type: str, area: float, severity: str
) -> None:
    sharp_png(tmp_path / "photo.png")
    yolo = FakeYolo([Detection(damage_type, 0.9, box_of_area(area))])
    clip = FakeClip(ZONE["capot"])

    result = await run_image(
        tmp_context(tmp_path, ["photo.png"]), ImageSpecialist(detector=yolo, zero_shot=clip)
    )

    assert result.status is SpecialistStatus.OK
    attributes = attrs(result)
    assert attributes["severity"] == severity
    assert attributes["damage_type"] == damage_type


async def test_ac3_low_confidence_detection_is_dropped(tmp_path: Path) -> None:
    sharp_png(tmp_path / "photo.png")
    yolo = FakeYolo([Detection("dent", 0.20, box_of_area(0.3))])

    result = await run_image(
        tmp_context(tmp_path, ["photo.png"]),
        ImageSpecialist(detector=yolo, zero_shot=FakeClip(ZONE["capot"])),
    )

    attributes = attrs(result)
    assert attributes["severity"] == "none"
    assert attributes["damage_type"] == "none"
    assert list(attributes["boxes"]) == []
    assert attributes["damage_confidence"] == 0.8
    assert result.evidences[0].confidence == 0.7


async def test_ac3_two_detections_sorted_by_confidence_severity_from_largest_box(
    tmp_path: Path,
) -> None:
    sharp_png(tmp_path / "photo.png")
    big_dent = Detection("dent", 0.5, box_of_area(0.20))
    small_scratch = Detection("scratch", 0.9, box_of_area(0.005))
    yolo = FakeYolo([big_dent, small_scratch])

    result = await run_image(
        tmp_context(tmp_path, ["photo.png"]),
        ImageSpecialist(detector=yolo, zero_shot=FakeClip(ZONE["capot"])),
    )

    attributes = attrs(result)
    assert attributes["damage_type"] == "scratch"
    assert attributes["damage_confidence"] == 0.9
    assert attributes["severity"] == "severe"
    boxes = json.loads(json.dumps(attributes["boxes"]))
    assert [(b["damage_type"], b["confidence"]) for b in boxes] == [("scratch", 0.9), ("dent", 0.5)]
    assert result.evidences[0].confidence == 0.7


# --- AC-4 ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("claim_id", "attachments"),
    [("CLM-SYN-004", None), ("CLM-SYN-001", [])],
    ids=["estimate-only", "no-attachment"],
)
async def test_ac4_no_image_is_invalid_input(
    data_dir: Path, claim_id: str, attachments: list[str] | None
) -> None:
    yolo = FakeYolo([DENT])
    clip = FakeClip(ZONE["capot"])

    result = await run_image(
        kit_context(data_dir, claim_id, attachments), ImageSpecialist(detector=yolo, zero_shot=clip)
    )

    assert result.status is SpecialistStatus.INVALID_INPUT
    assert result.evidences == []
    assert len(result.errors) == 1
    error = result.errors[0]
    assert error.state is ErrorState.INVALID_INPUT
    assert error.source_ref == "claim#/attachments"
    assert error.message.startswith("no_image: ")
    assert_no_model_call(yolo, clip)


# --- AC-5 ------------------------------------------------------------------------------------

_SVG_NS = 'xmlns="http://www.w3.org/2000/svg"'
_SVG_WITH_ENTITY = (
    '<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY a "b">]>'
    f'<svg {_SVG_NS} width="400" height="400"><rect width="400" height="400" fill="red"/>&a;</svg>'
)


def _write_blurry_kit(path: Path, data_dir: Path) -> None:
    svg = (data_dir / "sample-claim" / "damage-left-side.svg").read_text(encoding="utf-8")
    write_png(path, sanitized_render(svg).filter(ImageFilter.GaussianBlur(2)))


def _write_small(path: Path, data_dir: Path) -> None:
    write_png(path, checkerboard(200, 150))


def _write_truncated_png(path: Path, data_dir: Path) -> None:
    buffer = io.BytesIO()
    checkerboard().save(buffer, format="PNG")
    path.write_bytes(buffer.getvalue()[:20])


def _write_text_jpg(path: Path, data_dir: Path) -> None:
    path.write_text("ceci n'est pas une image", encoding="utf-8")


def _write_malformed_svg(path: Path, data_dir: Path) -> None:
    path.write_text("<svg", encoding="utf-8")


def _write_doctype_svg(path: Path, data_dir: Path) -> None:
    path.write_text(_SVG_WITH_ENTITY, encoding="utf-8")


@pytest.mark.parametrize(
    ("filename", "writer", "code"),
    [
        pytest.param("blurry.png", _write_blurry_kit, "image_blurry", id="a-blurry-kit"),
        pytest.param("small.png", _write_small, "image_too_small", id="b-too-small"),
        pytest.param("cut.png", _write_truncated_png, "image_unreadable", id="c-truncated-png"),
        pytest.param("fake.jpg", _write_text_jpg, "image_unreadable", id="d-text-as-jpg"),
        pytest.param("broken.svg", _write_malformed_svg, "image_unreadable", id="e-malformed-svg"),
        pytest.param("entity.svg", _write_doctype_svg, "image_unreadable", id="f-doctype-svg"),
    ],
)
async def test_ac5_unusable_image_is_low_quality_without_evidence(
    data_dir: Path,
    tmp_path: Path,
    filename: str,
    writer: Callable[[Path, Path], None],
    code: str,
) -> None:
    writer(tmp_path / filename, data_dir)
    yolo = FakeYolo([DENT])
    clip = FakeClip(ZONE["capot"])

    result = await run_image(
        tmp_context(tmp_path, [filename]), ImageSpecialist(detector=yolo, zero_shot=clip)
    )

    assert result.status is SpecialistStatus.LOW_QUALITY
    assert result.evidences == []
    assert len(result.errors) == 1
    error = result.errors[0]
    assert error.state is ErrorState.LOW_QUALITY
    assert error.source_ref == filename
    assert error.message.startswith(f"{code}: ")
    assert_no_model_call(yolo, clip)


# --- AC-6 ------------------------------------------------------------------------------------

_ORIGINAL_FILL = 'fill="#dc4b4b"'
_CHANGED_FILL = 'fill="#3b7d3b"'


def _sentinel_text(svg: str) -> str:
    replacement = f"{SENTINEL} pare-chocs arriere droit severe"
    for tag in ("title", "desc", "text"):
        svg = re.sub(
            rf"(<{tag}\b[^>]*>).*?(</{tag}>)", rf"\g<1>{replacement}\g<2>", svg, flags=re.DOTALL
        )
    return svg


def _sentinel_aria(svg: str) -> str:
    return svg.replace("<svg ", f'<svg aria-label="{SENTINEL} aria" ', 1)


def _external_image(svg: str) -> str:
    return svg.replace(
        "</svg>",
        '<image href="file:///C:/Windows/win.ini" x="0" y="0" width="100" height="100"/></svg>',
    )


async def _run_svg_variant(root: Path, name: str, svg: str) -> tuple[SpecialistResult, FakeYolo]:
    folder = root / name
    folder.mkdir()
    (folder / "damage-left-side.svg").write_text(svg, encoding="utf-8")
    return await _run_gated(folder, None)


async def _run_gated(folder: Path, gate: str | None) -> tuple[SpecialistResult, FakeYolo]:
    yolo = FakeYolo(lambda digest: [DENT] if digest == gate else [])
    clip = FakeClip(ZONE["portiere avant gauche"])
    result = await run_image(
        tmp_context(folder, ["damage-left-side.svg"]),
        ImageSpecialist(detector=yolo, zero_shot=clip),
    )
    return result, yolo


def _spy_svg_renderer(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Record every SVG document handed to resvg (keyword or positional)."""
    seen: list[str] = []
    real = resvg_py.svg_to_bytes

    def spy(*args: Any, **kwargs: Any) -> Any:
        document = kwargs.get("svg_string", args[0] if args else None)
        seen.append(document if isinstance(document, str) else repr(document))
        return real(*args, **kwargs)

    monkeypatch.setattr(resvg_py, "svg_to_bytes", spy)
    return seen


async def test_ac6_svg_text_never_changes_output(
    data_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    original_svg = (data_dir / "sample-claim" / "damage-left-side.svg").read_text(encoding="utf-8")
    assert _ORIGINAL_FILL in original_svg
    probe, probe_yolo = await _run_svg_variant(tmp_path, "probe", original_svg)
    assert probe.status is SpecialistStatus.OK
    gate = probe_yolo.received[0]["sha256"]

    folders = {}
    for name, svg in {
        "original": original_svg,
        "text": _sentinel_text(original_svg),
        "aria": _sentinel_aria(original_svg),
        "external": _external_image(original_svg),
        "recolored": original_svg.replace(_ORIGINAL_FILL, _CHANGED_FILL),
    }.items():
        folder = tmp_path / f"gated-{name}"
        folder.mkdir()
        (folder / "damage-left-side.svg").write_text(svg, encoding="utf-8")
        folders[name] = folder

    rendered = _spy_svg_renderer(monkeypatch)
    results = {}
    for name, folder in folders.items():
        before = len(rendered)
        results[name] = await _run_gated(folder, gate)
        sent = rendered[before:]
        assert sent, name
        if name == "external":
            # The external <image> must be removed before rendering, not merely ignored by resvg.
            assert all("<image" not in doc and "win.ini" not in doc for doc in sent)

    reference, reference_yolo = results["original"]
    assert reference.status is SpecialistStatus.OK
    assert attrs(reference)["damage_type"] == "dent"
    for name in ("text", "aria", "external"):
        variant, variant_yolo = results[name]
        assert [r["sha256"] for r in variant_yolo.received] == [
            r["sha256"] for r in reference_yolo.received
        ], name
        assert stable_dump(variant) == stable_dump(reference), name
        serialized = json.dumps(variant.model_dump(mode="json"))
        assert SENTINEL not in serialized, name
        assert "win.ini" not in serialized, name
    recolored, recolored_yolo = results["recolored"]
    assert recolored_yolo.received[0]["sha256"] != reference_yolo.received[0]["sha256"]
    assert attrs(recolored)["damage_type"] == "none"


# --- AC-7 ------------------------------------------------------------------------------------


def _clip_fallback_port() -> FakeClip:
    return FakeClip(DAMAGE["scratch"], SEVERITY["moderate"], ZONE["capot"])


def _assert_clip_evidence(result: SpecialistResult) -> None:
    assert result.status is SpecialistStatus.OK
    assert result.errors == []
    assert result.evidences
    for evidence in result.evidences:
        attributes = dict(evidence.attributes)
        assert attributes["model"] == "clip"
        assert attributes["model_version"] == "fake-clip-1"
        assert attributes["damage_type"] == "scratch"
        assert attributes["severity"] == "moderate"
        assert attributes["zone"] == "capot"
        assert list(attributes["boxes"]) == []


async def test_ac7_clip_fallback_when_detector_missing(tmp_path: Path) -> None:
    sharp_png(tmp_path / "a.png")
    sharp_png(tmp_path / "b.png")

    # (a) detector explicitly absent
    result = await run_image(
        tmp_context(tmp_path, ["a.png"]),
        ImageSpecialist(detector=None, zero_shot=_clip_fallback_port()),
    )
    _assert_clip_evidence(result)
    assert len(result.evidences) == 1

    # (b) detector present but unloadable: asked once for two images
    broken = FakeYolo(error=lambda _index: ModelUnavailableError("no weights"))
    result = await run_image(
        tmp_context(tmp_path, ["a.png", "b.png"]),
        ImageSpecialist(detector=broken, zero_shot=_clip_fallback_port()),
    )
    _assert_clip_evidence(result)
    assert len(result.evidences) == 2
    assert broken.calls == 1

    # (c) detector available: CLIP only sees the zone prompts
    yolo = FakeYolo([])
    clip = _clip_fallback_port()
    result = await run_image(
        tmp_context(tmp_path, ["a.png"]), ImageSpecialist(detector=yolo, zero_shot=clip)
    )
    assert attrs(result)["model"] == "yolo"
    assert clip.calls >= 1
    assert all(call["prompts"] == list(ZONE.values()) for call in clip.received)


# --- AC-8 ------------------------------------------------------------------------------------


_NO_HEAVY_IMPORT_SCRIPT = textwrap.dedent(
    """
    import asyncio, json, sys
    from pathlib import Path

    from PIL import Image

    from vericlaim.agents.image import ImageSpecialist, default_detector
    from vericlaim.contracts import Claim, ClaimContext

    work = Path(sys.argv[1])
    sparse = work / "big.pt"
    with sparse.open("wb") as handle:
        handle.truncate(26 * 1024 * 1024)
    # Sharp 16 px checkerboard: the image must pass the quality gate (SPEC-04 §3.2)
    # so that the missing models, not the image, decide the status.
    board = Image.new("RGB", (320, 320), "white")
    for x in range(0, 320, 16):
        for y in range(0, 320, 16):
            if (x // 16 + y // 16) % 2:
                board.paste((0, 0, 0), (x, y, x + 16, y + 16))
    board.save(work / "a.png")
    missing = default_detector(work / "absent.pt") is None
    oversized = default_detector(sparse) is None
    claim = Claim.model_validate({
        "claim_id": "CLM-SYN-001", "policy_id": "POL-SYN-AUTO-001",
        "incident": {"date": "2026-11-17", "type": "collision", "description": "x"},
        "estimated_amount_eur": 1, "attachments": ["a.png"],
    })
    ctx = ClaimContext(claim=claim, policy=None, base_dir=work)
    result = asyncio.run(ImageSpecialist(detector=None, zero_shot=None).run(ctx))
    heavy = [m for m in __FORBIDDEN__ if m in sys.modules]
    # Omitted arguments, models made unavailable deterministically: the weights path points
    # to a missing file (environment) and open_clip is marked as not importable.
    sys.modules["open_clip"] = None
    omitted = asyncio.run(ImageSpecialist().run(ctx))
    heavy += [m for m in __FORBIDDEN__ if sys.modules.get(m) is not None and m not in heavy]
    print(json.dumps({
        "missing": missing, "oversized": oversized, "status": result.status.value,
        "omitted_status": omitted.status.value,
        "omitted_errors": [e.message.split(":")[0] for e in omitted.errors],
        "heavy": heavy,
    }))
    """
).replace("__FORBIDDEN__", repr(FORBIDDEN_MODULES))


async def _assert_model_unavailable(tmp_path: Path, detector: FakeYolo | None) -> None:
    result = await run_image(
        tmp_context(tmp_path, ["a.png", "b.png"]),
        ImageSpecialist(detector=detector, zero_shot=None),
    )
    assert result.status is SpecialistStatus.EXTRACTION_FAILED
    assert result.evidences == []
    assert [(e.state, e.source_ref) for e in result.errors] == [
        (ErrorState.EXTRACTION_FAILED, "a.png"),
        (ErrorState.EXTRACTION_FAILED, "b.png"),
    ]
    assert all(e.message.startswith("model_unavailable: ") for e in result.errors)


async def test_ac8_no_model_is_extraction_failed_without_heavy_imports(tmp_path: Path) -> None:
    sharp_png(tmp_path / "a.png")
    sharp_png(tmp_path / "b.png")
    await _assert_model_unavailable(tmp_path, None)  # (a)
    await _assert_model_unavailable(tmp_path, FakeYolo([DENT]))  # (b)

    # (c) fresh interpreter
    work = tmp_path / "subprocess"
    work.mkdir()
    env = dict(os.environ)
    env["VERICLAIM_YOLO_WEIGHTS"] = str(work / "absent.pt")
    env["PYTHONPATH"] = str(REPO_ROOT / "src")
    completed = subprocess.run(
        [sys.executable, "-c", _NO_HEAVY_IMPORT_SCRIPT, str(work)],
        capture_output=True,
        text=True,
        env=env,
        cwd=REPO_ROOT,
        timeout=120,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr[-800:]
    report = json.loads(completed.stdout.strip().splitlines()[-1])
    assert report == {
        "missing": True,
        "oversized": True,
        "status": "extraction_failed",
        "omitted_status": "extraction_failed",
        "omitted_errors": ["model_unavailable"],
        "heavy": [],
    }


async def test_ac8_omitted_arguments_use_the_default_ports(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import vericlaim.agents.image as image_module

    yolo = FakeYolo([DENT])
    clip = FakeClip(ZONE["capot"])
    factories = {"detector": 0, "zero_shot": 0}

    def fake_detector(weights: Path | None = None) -> FakeYolo:
        factories["detector"] += 1
        return yolo

    def fake_zero_shot() -> FakeClip:
        factories["zero_shot"] += 1
        return clip

    monkeypatch.setattr(image_module, "default_detector", fake_detector)
    monkeypatch.setattr(image_module, "default_zero_shot", fake_zero_shot)
    sharp_png(tmp_path / "a.png")

    result = await run_image(tmp_context(tmp_path, ["a.png"]), ImageSpecialist())

    assert factories == {"detector": 1, "zero_shot": 1}
    assert result.status is SpecialistStatus.OK
    assert result.errors == []
    assert [e.evidence_id for e in result.evidences] == ["ev-image-a"]
    assert attrs(result)["damage_type"] == "dent"
    assert yolo.calls == 1


# --- AC-9 ------------------------------------------------------------------------------------


def _yolo_failing_first(bad: Sequence[Detection] | Exception) -> FakeYolo:
    """Detector that misbehaves on its first call only, then returns a valid detection."""
    served = {"count": 0}

    def detections(_digest: str) -> Sequence[Detection]:
        served["count"] += 1
        if served["count"] == 1 and not isinstance(bad, Exception):
            return bad
        return [DENT]

    def error(index: int) -> Exception | None:
        return bad if index == 0 and isinstance(bad, Exception) else None

    return FakeYolo(detections, error=error)


@pytest.mark.parametrize(
    "variant",
    ["a-exception", "b-nan-confidence", "c-degenerate-box", "d-unknown-type", "e-clip-length"],
)
async def test_ac9_model_failure_is_isolated_per_image(tmp_path: Path, variant: str) -> None:
    sharp_png(tmp_path / "photo-a.png")
    sharp_png(tmp_path / "photo-b.png")
    clip = FakeClip(ZONE["capot"])
    if variant == "a-exception":
        yolo = _yolo_failing_first(RuntimeError("boom-ZQX secret"))
    elif variant == "b-nan-confidence":
        yolo = _yolo_failing_first([Detection("dent", float("nan"), (0.1, 0.1, 0.5, 0.5))])
    elif variant == "c-degenerate-box":
        yolo = _yolo_failing_first([Detection("dent", 0.8, (0.6, 0.2, 0.4, 0.5))])
    elif variant == "d-unknown-type":
        yolo = _yolo_failing_first([Detection("rouille", 0.8, (0.1, 0.1, 0.5, 0.5))])
    else:
        yolo = FakeYolo([DENT])
        clip = FakeClip(ZONE["capot"], bad_call=0)

    result = await run_image(
        tmp_context(tmp_path, ["photo-a.png", "photo-b.png"]),
        ImageSpecialist(detector=yolo, zero_shot=clip),
    )

    assert result.status is SpecialistStatus.EXTRACTION_FAILED
    assert len(result.errors) == 1
    error = result.errors[0]
    assert error.state is ErrorState.EXTRACTION_FAILED
    assert error.source_ref == "photo-a.png"
    assert error.message.startswith("inference_failed: ")
    assert "ZQX" not in error.message
    assert [e.evidence_id for e in result.evidences] == ["ev-image-photo-b"]


async def test_ac9_quality_error_does_not_hide_inference_failure(
    data_dir: Path, tmp_path: Path
) -> None:
    _write_small(tmp_path / "small.png", data_dir)
    sharp_png(tmp_path / "photo-b.png")
    sharp_png(tmp_path / "photo-c.png")
    yolo = _yolo_failing_first(RuntimeError("boom-ZQX secret"))

    result = await run_image(
        tmp_context(tmp_path, ["small.png", "photo-b.png", "photo-c.png"]),
        ImageSpecialist(detector=yolo, zero_shot=FakeClip(ZONE["capot"])),
    )

    assert result.status is SpecialistStatus.EXTRACTION_FAILED
    assert sorted((e.source_ref, e.state, e.message.split(":")[0]) for e in result.errors) == [
        ("photo-b.png", ErrorState.EXTRACTION_FAILED, "inference_failed"),
        ("small.png", ErrorState.LOW_QUALITY, "image_too_small"),
    ]
    assert all("ZQX" not in e.message for e in result.errors)
    assert [e.evidence_id for e in result.evidences] == ["ev-image-photo-c"]
    assert yolo.calls == 2


# --- AC-10 -----------------------------------------------------------------------------------

LONG_NAME = "a" * 47 + "-" + "b" * 10 + ".png"
_ID_PATHS = [
    "a/photo.png",
    "b/photo.png",
    "photo.jpg",
    "Photo Été!.png",
    "___.png",
    LONG_NAME,
]


def _write_id_files(root: Path, *, first_is_small: bool) -> None:
    for relative in _ID_PATHS:
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if relative.endswith(".jpg"):
            checkerboard().save(target, format="JPEG", quality=95)
        elif relative == "a/photo.png" and first_is_small:
            write_png(target, checkerboard(200, 150))
        else:
            write_png(target, checkerboard())


async def test_ac10_ids_are_deterministic_and_collision_free(tmp_path: Path) -> None:
    sharp_root = tmp_path / "sharp"
    small_root = tmp_path / "small"
    _write_id_files(sharp_root, first_is_small=False)
    _write_id_files(small_root, first_is_small=True)

    def specialist() -> ImageSpecialist:
        return ImageSpecialist(detector=FakeYolo([]), zero_shot=FakeClip(ZONE["capot"]))

    first = await run_image(tmp_context(sharp_root, _ID_PATHS), specialist())
    second = await run_image(tmp_context(sharp_root, _ID_PATHS), specialist())
    small = await run_image(tmp_context(small_root, _ID_PATHS), specialist())

    expected = [
        "ev-image-photo",
        "ev-image-photo-2",
        "ev-image-photo-3",
        "ev-image-photo-ete",
        "ev-image-image",
        "ev-image-" + "a" * 47,
    ]
    ids = [e.evidence_id for e in first.evidences]
    assert ids == expected
    assert len(set(ids)) == len(ids)
    assert all(re.fullmatch(EVIDENCE_ID_PATTERN, i) for i in ids)
    assert stable_dump(first) == stable_dump(second)

    assert small.status is SpecialistStatus.LOW_QUALITY
    assert [e.evidence_id for e in small.evidences] == expected[1:]
    assert [(e.state, e.source_ref) for e in small.errors] == [
        (ErrorState.LOW_QUALITY, "a/photo.png")
    ]
    assert small.errors[0].message.startswith("image_too_small: ")


# --- AC-11 -----------------------------------------------------------------------------------


async def test_ac11_exif_orientation_and_rgb(tmp_path: Path) -> None:
    exif = Image.Exif()
    exif[0x0112] = 6
    checkerboard().save(tmp_path / "rotated.jpg", format="JPEG", quality=95, exif=exif)
    rgba = Image.new("RGBA", (640, 480))
    sharp = checkerboard().convert("L")
    rgba.paste((0, 0, 0, 128), mask=sharp.point(lambda v: 255 if v == 0 else 0))
    rgba.paste((255, 255, 255, 128), mask=sharp.point(lambda v: 255 if v == 255 else 0))
    rgba.save(tmp_path / "alpha.png", format="PNG")

    jpeg_yolo = FakeYolo([])
    jpeg_result = await run_image(
        tmp_context(tmp_path, ["rotated.jpg"]),
        ImageSpecialist(detector=jpeg_yolo, zero_shot=FakeClip(ZONE["capot"])),
    )
    png_yolo = FakeYolo([])
    png_result = await run_image(
        tmp_context(tmp_path, ["alpha.png"]),
        ImageSpecialist(detector=png_yolo, zero_shot=FakeClip(ZONE["capot"])),
    )

    assert jpeg_result.status is SpecialistStatus.OK
    assert [(r["size"], r["mode"]) for r in jpeg_yolo.received] == [((480, 640), "RGB")]
    assert attrs(jpeg_result)["width"] == 480
    assert attrs(jpeg_result)["height"] == 640
    assert png_result.status is SpecialistStatus.OK
    assert [(r["size"], r["mode"]) for r in png_yolo.received] == [((640, 480), "RGB")]
    # Alpha composited over white: a half-transparent black cell becomes mid-grey, not black.
    assert all(126 <= channel <= 129 for channel in png_yolo.received[0]["origin"])


# --- AC-12 -----------------------------------------------------------------------------------


def test_ac12_weights_version_is_sha256_prefix(tmp_path: Path) -> None:
    content = bytes(range(256)) * 4
    weights = tmp_path / "weights.pt"
    weights.write_bytes(content)

    assert len(content) == 1024
    assert weights_version(weights) == "sha256:" + hashlib.sha256(content).hexdigest()[:12]


def test_ac12_default_detector_rejects_missing_weights(tmp_path: Path) -> None:
    assert default_detector(tmp_path / "absent.pt") is None


# --- AC-13 -----------------------------------------------------------------------------------


async def test_ac13_zone_feeds_consistency_auditor(data_dir: Path) -> None:
    ctx = kit_context(data_dir, "CLM-SYN-001")
    estimate = await DocumentSpecialist().run(ctx)
    assert estimate.status is SpecialistStatus.OK
    assert "ev-pdf-estimate-zone" in {e.evidence_id for e in estimate.evidences}

    async def findings_for(zone: str) -> list[Any]:
        image = await run_image(
            ctx, ImageSpecialist(detector=FakeYolo([DENT]), zero_shot=FakeClip(ZONE[zone]))
        )
        assert image.status is SpecialistStatus.OK
        _report, findings = audit([*image.evidences, *estimate.evidences])
        return [f for f in findings if f.code == "zone_mismatch"]

    assert await findings_for("portiere avant gauche") == []

    mismatches = await findings_for("pare-chocs arriere")
    assert len(mismatches) == 1
    assert sorted(mismatches[0].evidence_ids) == [
        "ev-image-damage-left-side",
        "ev-pdf-estimate-zone",
    ]


# --- AC-14 -----------------------------------------------------------------------------------


class ScriptedDamageClip:
    """CLIP double with a scripted damage distribution; favours `toit` at 0.70 for the zone."""

    model_version = "fake-clip-1"

    def __init__(self, none: float, dent: float) -> None:
        self._none = none
        self._dent = dent
        self.prompt_sets: list[list[str]] = []

    def probabilities(self, image: Image.Image, prompts: Sequence[str]) -> Sequence[float]:
        self.prompt_sets.append(list(prompts))
        count = len(prompts)
        if list(prompts) == list(DAMAGE.values()):
            keys = list(DAMAGE)
            rest = (1.0 - self._none - self._dent) / (count - 2)
            return [
                self._none if k == "none" else self._dent if k == "dent" else rest for k in keys
            ]
        favored = list(ZONE.values()).index(ZONE["toit"])
        spread = 0.30 / (count - 1)
        return [0.70 if i == favored else spread for i in range(count)]


@pytest.mark.parametrize(
    ("none", "dent", "damage_confidence"),
    [(0.60, 0.30, 0.7), (0.10, 0.20, 0.8)],
    ids=["none-is-max", "dent-below-minimum"],
)
async def test_ac14_clip_fallback_without_damage(
    tmp_path: Path, none: float, dent: float, damage_confidence: float
) -> None:
    sharp_png(tmp_path / "photo.png")
    clip = ScriptedDamageClip(none, dent)

    result = await run_image(
        tmp_context(tmp_path, ["photo.png"]), ImageSpecialist(detector=None, zero_shot=clip)
    )

    assert result.status is SpecialistStatus.OK
    assert result.errors == []
    attributes = attrs(result)
    assert attributes["model"] == "clip"
    assert attributes["severity"] == "none"
    assert attributes["damage_type"] == "none"
    assert list(attributes["boxes"]) == []
    assert attributes["damage_confidence"] == damage_confidence
    assert attributes["zone"] == "toit"
    assert result.evidences[0].confidence == 0.7
    assert result.evidences[0].claim == "L'image ne montre aucun dommage visible sur la zone toit."
    assert list(DAMAGE.values()) in clip.prompt_sets
    assert list(SEVERITY.values()) not in clip.prompt_sets
