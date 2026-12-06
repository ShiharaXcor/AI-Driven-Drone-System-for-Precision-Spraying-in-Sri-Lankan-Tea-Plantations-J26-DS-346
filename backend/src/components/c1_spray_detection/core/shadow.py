"""
Shadow detection and shadow-only enhancement (OpenCV, no deep learning).

Two detectors (compared in experiment E2):
  - baseline: one fixed brightness threshold on the grayscale image (pixel level)
  - adaptive (proposed): region level. Smooth away leaf texture, Otsu on the LAB
    lightness channel, contrast guard, "warm colour" filter that rejects dark
    brown soil, morphology clean-up and removal of small regions

Enhancement (experiment E3): CLAHE then gamma on the lightness channel, blended
into the image ONLY inside the shadow mask, with soft (feathered) edges.
"""
from dataclasses import dataclass

import cv2
import numpy as np


@dataclass
class ShadowResult:
    mask: np.ndarray   # uint8, same size as the image: 255 = shadow, 0 = lit
    ratio: float       # fraction of the image in shadow (0.0 - 1.0)
    level: str         # "none" | "light" | "moderate" | "heavy"


# ---------- helpers ----------

def _odd(n: int) -> int:
    n = max(3, int(n))
    return n if n % 2 == 1 else n + 1


def _work_copy(image: np.ndarray, max_side: int) -> np.ndarray:
    """Downscale big drone images for speed; masks are scaled back later."""
    h, w = image.shape[:2]
    scale = max_side / max(h, w)
    if scale >= 1:
        return image
    return cv2.resize(image, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)


def _to_full_size(mask: np.ndarray, shape: tuple) -> np.ndarray:
    h, w = shape[:2]
    if mask.shape[:2] == (h, w):
        return mask
    return cv2.resize(mask, (w, h), interpolation=cv2.INTER_NEAREST)


def shadow_level(ratio: float, levels: dict) -> str:
    if ratio < levels["none"]:
        return "none"
    if ratio < levels["light"]:
        return "light"
    if ratio < levels["moderate"]:
        return "moderate"
    return "heavy"


def _result(mask: np.ndarray, settings: dict) -> ShadowResult:
    ratio = float(np.count_nonzero(mask)) / mask.size
    return ShadowResult(mask=mask, ratio=round(ratio, 4),
                        level=shadow_level(ratio, settings["levels"]))


# ---------- detectors ----------

def detect_shadow_baseline(image: np.ndarray, settings: dict) -> ShadowResult:
    """Baseline: every pixel darker than one fixed grey level is 'shadow'."""
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    mask = np.where(gray < settings["baseline_threshold"], 255, 0).astype(np.uint8)
    return _result(mask, settings)


def detect_shadow_adaptive(image: np.ndarray, settings: dict) -> ShadowResult:
    """Proposed: region-level LAB/Otsu threshold + contrast guard + warm filter + clean-up."""
    small = _work_copy(image, settings["work_max_side"])
    side = min(small.shape[:2])
    lab = cv2.cvtColor(small, cv2.COLOR_BGR2LAB)
    lightness, a, b = cv2.split(lab)

    # 0. Look at REGIONS, not single leaves: a large blur averages out the dark
    #    gaps between leaves, so only big dark areas (cast shadows) stay dark.
    k_smooth = _odd(side * settings["smooth_frac"])
    lightness = cv2.GaussianBlur(lightness, (k_smooth, k_smooth), 0)
    a = cv2.GaussianBlur(a, (k_smooth, k_smooth), 0)
    b = cv2.GaussianBlur(b, (k_smooth, k_smooth), 0)

    # 1. Otsu finds the best split between dark and bright for THIS image
    otsu_t, _ = cv2.threshold(lightness, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    threshold = min(otsu_t, settings["max_dark_l"])  # never call mid-tones "shadow"
    dark = lightness < threshold

    # 2. Contrast guard: if dark and bright parts are similar, there is no real shadow
    if dark.any() and (~dark).any():
        contrast = lightness[~dark].mean() - lightness[dark].mean()
    else:
        contrast = 0.0
    if contrast < settings["min_contrast"]:
        empty = np.zeros(image.shape[:2], dtype=np.uint8)
        return _result(empty, settings)

    # 3. Warm-colour filter: dark AND reddish/brown = soil, not shadow.
    #    In LAB, a > 128 is red, b > 128 is yellow. Shadowed tea stays green (a < 128).
    not_warm = (a <= settings["warm_a_max"]) & (b <= settings["warm_b_max"])
    mask = np.where(dark & not_warm, 255, 0).astype(np.uint8)

    # 4. Morphology: remove specks, then fill small holes
    k = _odd(side * settings["morph_frac"])
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)

    # 5. Keep only regions big enough to be a real shadow
    min_area = settings["min_region_frac"] * mask.size
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    keep = np.zeros(count, dtype=bool)
    keep[1:] = stats[1:, cv2.CC_STAT_AREA] >= min_area
    mask = np.where(keep[labels], 255, 0).astype(np.uint8)

    return _result(_to_full_size(mask, image.shape), settings)


# ---------- enhancement ----------

def enhance(image: np.ndarray, mask: np.ndarray | None, settings: dict,
            use_gamma: bool = True, use_clahe: bool = True) -> np.ndarray:
    """
    Brighten and add local contrast to the LAB lightness channel.
    mask=None  -> apply to the whole image (global baseline for E3)
    mask given -> apply only inside the shadow, with feathered edges (proposed)
    """
    if not (use_gamma or use_clahe):
        return image.copy()

    lab = cv2.cvtColor(image, cv2.COLOR_BGR2LAB)
    lightness, a, b = cv2.split(lab)

    # CLAHE first (local contrast), THEN gamma (brightening).
    # The other order lets CLAHE re-darken what gamma just brightened.
    if use_clahe:
        tile = settings["clahe_tile"]
        clahe = cv2.createCLAHE(clipLimit=settings["clahe_clip"], tileGridSize=(tile, tile))
        lightness = clahe.apply(lightness)
    if use_gamma:  # gamma < 1 lifts dark values more than bright ones
        table = (((np.arange(256) / 255.0) ** settings["gamma"]) * 255).astype(np.uint8)
        lightness = cv2.LUT(lightness, table)

    enhanced = cv2.cvtColor(cv2.merge([lightness, a, b]), cv2.COLOR_LAB2BGR)
    if mask is None:
        return enhanced

    # Soft blend: 1 inside shadow, 0 outside, smooth transition at the edges
    k = _odd(min(image.shape[:2]) * settings["feather_frac"])
    alpha = cv2.GaussianBlur(mask.astype(np.float32) / 255.0, (k, k), 0)[..., None]
    blended = image.astype(np.float32) * (1 - alpha) + enhanced.astype(np.float32) * alpha
    return np.clip(blended, 0, 255).astype(np.uint8)