import cv2
import numpy as np

from src.components.c1_spray_detection.constants import SHADOW
from src.components.c1_spray_detection.core.shadow import (
    detect_shadow_adaptive,
    detect_shadow_baseline,
    enhance,
    shadow_level,
)

LIT_TEA = (60, 170, 70)       # BGR: bright green
SHADOW_TEA = (30, 70, 35)     # BGR: same green, much darker
DARK_SOIL = (15, 40, 80)      # BGR: dark brown


def scene(region_colour, size=(400, 600)):
    """Lit tea image with one rectangle (rows 100-300, cols 150-450) of another colour."""
    image = np.full((*size, 3), LIT_TEA, dtype=np.uint8)
    image[100:300, 150:450] = region_colour
    truth = np.zeros(size, dtype=np.uint8)
    truth[100:300, 150:450] = 255
    return image, truth


def iou(a, b):
    a, b = a > 0, b > 0
    return (a & b).sum() / max((a | b).sum(), 1)


def test_adaptive_finds_shadow_rectangle():
    image, truth = scene(SHADOW_TEA)
    result = detect_shadow_adaptive(image, SHADOW)
    assert iou(result.mask, truth) > 0.9
    assert result.level == "moderate"   # 200x300 / 400x600 = 0.25


def test_uniform_image_has_no_shadow():
    image = np.full((400, 600, 3), LIT_TEA, dtype=np.uint8)
    result = detect_shadow_adaptive(image, SHADOW)
    assert result.ratio == 0.0
    assert result.level == "none"


def test_dark_soil_is_not_shadow():
    image, _ = scene(DARK_SOIL)
    result = detect_shadow_adaptive(image, SHADOW)
    assert result.ratio < 0.02


def test_baseline_also_flags_dark_soil():
    """The baseline cannot tell soil from shadow: the reason we propose the adaptive one."""
    image, truth = scene(DARK_SOIL)
    gray_level = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)[200, 300]
    assert gray_level < SHADOW["baseline_threshold"]
    assert iou(detect_shadow_baseline(image, SHADOW).mask, truth) > 0.9


def test_large_image_mask_has_full_size():
    image, _ = scene(SHADOW_TEA, size=(3000, 4000))
    result = detect_shadow_adaptive(image, SHADOW)
    assert result.mask.shape == (3000, 4000)


def test_mask_guided_enhancement_brightens_shadow_only():
    image, _ = scene(SHADOW_TEA)
    mask = detect_shadow_adaptive(image, SHADOW).mask
    out = enhance(image, mask, SHADOW)
    inside = cv2.cvtColor(out, cv2.COLOR_BGR2GRAY)[150:250, 200:400].mean()
    before = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)[150:250, 200:400].mean()
    assert inside > before + 15
    # far from the shadow, the lit area stays (almost) unchanged
    assert np.abs(out[0:50, 0:50].astype(int) - image[0:50, 0:50].astype(int)).max() <= 2


def test_global_enhancement_changes_lit_area_too():
    image, _ = scene(SHADOW_TEA)
    out = enhance(image, None, SHADOW)
    assert np.abs(out[0:50, 0:50].astype(int) - image[0:50, 0:50].astype(int)).max() > 2


def test_no_enhancement_returns_copy():
    image, _ = scene(SHADOW_TEA)
    out = enhance(image, None, SHADOW, use_gamma=False, use_clahe=False)
    assert np.array_equal(out, image) and out is not image


def test_shadow_levels():
    levels = SHADOW["levels"]
    assert shadow_level(0.01, levels) == "none"
    assert shadow_level(0.10, levels) == "light"
    assert shadow_level(0.30, levels) == "moderate"
    assert shadow_level(0.70, levels) == "heavy"




def textured_scene(seed=0, size=(600, 800)):
    """Realistic-ish: leaf texture (noise + dark specks) everywhere, big shadow in the middle."""
    rng = np.random.default_rng(seed)
    image = np.full((*size, 3), LIT_TEA, dtype=np.float32)
    image[150:450, 200:600] = SHADOW_TEA
    image += rng.normal(0, 15, image.shape)
    specks = rng.random(size) < 0.08          # dark gaps between leaves
    image[specks] *= 0.4
    truth = np.zeros(size, dtype=np.uint8)
    truth[150:450, 200:600] = 255
    return np.clip(image, 0, 255).astype(np.uint8), truth


def test_leaf_gaps_alone_are_not_shadow():
    rng = np.random.default_rng(1)
    image = np.full((600, 800, 3), LIT_TEA, dtype=np.float32)
    image += rng.normal(0, 15, image.shape)
    image[rng.random((600, 800)) < 0.08] *= 0.4
    image = np.clip(image, 0, 255).astype(np.uint8)
    assert detect_shadow_adaptive(image, SHADOW).ratio < 0.02


def test_textured_shadow_region_is_found():
    image, truth = textured_scene()
    assert iou(detect_shadow_adaptive(image, SHADOW).mask, truth) > 0.8


def test_enhancement_brightens_textured_shadow():
    """Shadow pixels must end up clearly brighter, also on textured canopy."""
    image, truth = textured_scene()
    out = enhance(image, truth, SHADOW)
    gray_in = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)[truth > 0].mean()
    gray_out = cv2.cvtColor(out, cv2.COLOR_BGR2GRAY)[truth > 0].mean()
    assert gray_out > gray_in + 15