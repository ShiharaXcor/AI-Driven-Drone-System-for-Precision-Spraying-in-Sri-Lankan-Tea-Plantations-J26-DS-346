import numpy as np
import pytest

from src.components.c1_spray_detection.constants import LANDCOVER
from src.components.c1_spray_detection.core.landcover import (
    ExgLandCover,
    exgr_index,
    get_landcover_model,
)

TEA = (50, 160, 60)         # BGR green
SHADED_TEA = (20, 70, 25)   # BGR dark green
SOIL = (80, 120, 160)       # BGR light brown
TOO_DARK = (8, 12, 10)      # almost black


def half_image(left, right, size=(200, 400)):
    image = np.zeros((*size, 3), dtype=np.uint8)
    image[:, : size[1] // 2] = left
    image[:, size[1] // 2:] = right
    return image


def test_green_is_tea_and_brown_is_not():
    result = ExgLandCover(LANDCOVER).predict(half_image(TEA, SOIL))
    assert result.masks["tea"][:, :190].all()
    assert result.masks["non_tea"][:, 210:].all()
    assert 0.45 < result.fraction("tea") < 0.55


def test_shaded_tea_is_still_tea():
    """ExG-ExR uses colour ratios, so darker green is still green."""
    result = ExgLandCover(LANDCOVER).predict(half_image(SHADED_TEA, SOIL))
    assert result.fraction("tea", roi=(0, 0, 190, 200)) > 0.95


def test_too_dark_pixels_are_uncertain():
    result = ExgLandCover(LANDCOVER).predict(half_image(TOO_DARK, TEA))
    assert np.allclose(result.tea_prob[:, :190], 0.5)
    assert not result.masks["tea"][:, :190].any()
    assert result.notes


def test_roi_fraction_and_confidence():
    result = ExgLandCover(LANDCOVER).predict(half_image(TEA, SOIL))
    assert result.fraction("tea", roi=(0, 0, 100, 200)) == 1.0
    assert result.fraction("tea", roi=(300, 0, 400, 200)) == 0.0
    assert result.tea_confidence(roi=(0, 0, 100, 200)) > 0.9
    assert result.tea_confidence(roi=(300, 0, 400, 200)) == 0.0


def test_large_image_keeps_full_size():
    image = np.full((3000, 4000, 3), TEA, dtype=np.uint8)
    result = ExgLandCover(LANDCOVER).predict(image)
    assert result.tea_prob.shape == (3000, 4000)
    assert result.masks["tea"].shape == (3000, 4000)


def test_index_sign():
    green = np.full((1, 1, 3), TEA, dtype=np.uint8)
    brown = np.full((1, 1, 3), SOIL, dtype=np.uint8)
    assert exgr_index(green)[0][0, 0] > 0
    assert exgr_index(brown)[0][0, 0] < 0


def test_factory():
    assert get_landcover_model(LANDCOVER).name == "exg"
    with pytest.raises(NotImplementedError):
        get_landcover_model({**LANDCOVER, "backend": "yolo_seg"})
    with pytest.raises(ValueError):
        get_landcover_model({**LANDCOVER, "backend": "magic"})