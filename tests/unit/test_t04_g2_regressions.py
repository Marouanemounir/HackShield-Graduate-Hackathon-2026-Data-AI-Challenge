"""T-04 G2 regressions: bounded first SVG render and model warm-up."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

import vericlaim.agents.image as image_module
from vericlaim.agents.image import Detection, ImageSpecialist
from vericlaim.config import IMAGE_SVG_MAX_SIDE_PX

_SVG_NS = 'xmlns="http://www.w3.org/2000/svg"'


def _stripes(width: int, height: int, *, sized: bool = True) -> str:
    """Sharp black and white stripes; ``sized=False`` leaves only the viewBox."""
    size = f'width="{width}" height="{height}" ' if sized else ""
    bars = "".join(
        f'<rect x="{x}" y="0" width="20" height="{height}" fill="#000"/>'
        for x in range(0, width, 40)
    )
    return (
        f'<svg {_SVG_NS} {size}viewBox="0 0 {width} {height}">'
        f'<rect width="{width}" height="{height}" fill="#fff"/>{bars}</svg>'
    )


def _spy_rasterize(monkeypatch: pytest.MonkeyPatch) -> list[tuple[int, int]]:
    sizes: list[tuple[int, int]] = []
    real = image_module._rasterize

    def spy(*args: Any, **kwargs: Any) -> Image.Image:
        rendered = real(*args, **kwargs)
        sizes.append(rendered.size)
        return rendered

    monkeypatch.setattr(image_module, "_rasterize", spy)
    return sizes


@pytest.mark.parametrize(
    "svg",
    [
        pytest.param(_stripes(2200, 400), id="width-height"),
        pytest.param(_stripes(2200, 400, sized=False), id="viewbox-only"),
        pytest.param(
            _stripes(2200, 400)
            .replace('width="2200" height="400" ', 'width="100%" height="100%" ')
            .replace(' viewBox="0 0 2200 400"', ""),
            id="unreadable-size",
        ),
    ],
)
def test_first_svg_render_is_already_bounded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, svg: str
) -> None:
    path = tmp_path / "wide.svg"
    path.write_text(svg, encoding="utf-8")
    sizes = _spy_rasterize(monkeypatch)

    image = image_module._render_svg(path)

    assert sizes, "resvg was never called"
    assert max(sizes[0]) <= IMAGE_SVG_MAX_SIDE_PX
    assert len(sizes) == 1
    assert max(image.size) <= IMAGE_SVG_MAX_SIDE_PX
    assert image.mode == "RGB"


def test_small_svg_keeps_its_intrinsic_size(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "small.svg"
    path.write_text(_stripes(1200, 700), encoding="utf-8")
    sizes = _spy_rasterize(monkeypatch)

    image = image_module._render_svg(path)

    assert sizes == [(1200, 700)]
    assert image.size == (1200, 700)


class _WarmPort:
    model_version = "warm-1"

    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.warmups = 0
        self.uses = 0

    def warmup(self) -> None:
        self.warmups += 1
        if self.fail:
            raise RuntimeError("load failed")

    def detect(self, image: Image.Image) -> Sequence[Detection]:
        self.uses += 1
        return []

    def probabilities(self, image: Image.Image, prompts: Sequence[str]) -> Sequence[float]:
        self.uses += 1
        return [1.0 / len(prompts)] * len(prompts)


def test_warmup_loads_both_default_ports_without_analysing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    detector, zero_shot = _WarmPort(), _WarmPort()
    monkeypatch.setattr(image_module, "default_detector", lambda weights=None: detector)
    monkeypatch.setattr(image_module, "default_zero_shot", lambda: zero_shot)

    specialist = ImageSpecialist()
    specialist.warmup()

    assert (detector.warmups, zero_shot.warmups) == (1, 1)
    assert (detector.uses, zero_shot.uses) == (0, 0)


def test_warmup_never_raises() -> None:
    failing, plain = _WarmPort(fail=True), object()
    ImageSpecialist(detector=failing, zero_shot=None).warmup()
    ImageSpecialist(detector=None, zero_shot=plain).warmup()  # type: ignore[arg-type]
    ImageSpecialist(detector=None, zero_shot=None).warmup()
    assert failing.warmups == 1


def test_real_adapters_swallow_load_failures(tmp_path: Path) -> None:
    """A broken weights file must not escape warm-up; the run keeps its fallback."""
    broken = tmp_path / "broken.pt"
    broken.write_bytes(b"not a model")
    adapter = image_module._YoloDetector(broken)
    adapter.warmup()
    adapter.warmup()
    with pytest.raises(image_module.ModelUnavailableError):
        adapter.detect(Image.new("RGB", (8, 8)))
