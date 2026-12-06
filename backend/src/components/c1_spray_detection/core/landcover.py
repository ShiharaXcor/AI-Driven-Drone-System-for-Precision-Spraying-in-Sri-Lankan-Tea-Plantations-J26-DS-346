"""
Land cover: where is tea, where is not?

All land-cover models return the same LandCoverResult, so the decision engine
and the mapping pipeline never need to know which model produced it.

Backends:
  - "exg"      (now): colour index ExG - ExR (Meyer & Neto, 2008). Separates
                vegetation from soil/road/rock. It can NOT tell tea from other
                vegetation (weeds, shade trees): that needs the trained model.
  - "yolo_seg" (S9):  your YOLO11-seg model trained on Colab.
"""
from dataclasses import dataclass, field
from typing import Protocol

import cv2
import numpy as np

Roi = tuple[int, int, int, int]  # x1, y1, x2, y2 in pixels


@dataclass
class LandCoverResult:
    masks: dict[str, np.ndarray]   # class name -> bool mask (H x W)
    tea_prob: np.ndarray           # float32 (H x W): probability each pixel is tea
    model: str                     # which backend produced this
    notes: list[str] = field(default_factory=list)

    def fraction(self, name: str, roi: Roi | None = None) -> float:
        """Share of the image (or ROI) covered by one class."""
        mask = self.masks.get(name)
        if mask is None:
            return 0.0
        if roi is not None:
            x1, y1, x2, y2 = roi
            mask = mask[y1:y2, x1:x2]
        return float(mask.mean()) if mask.size else 0.0

    def tea_confidence(self, roi: Roi | None = None) -> float:
        """Average tea probability over the tea pixels (0 if no tea)."""
        tea, prob = self.masks["tea"], self.tea_prob
        if roi is not None:
            x1, y1, x2, y2 = roi
            tea, prob = tea[y1:y2, x1:x2], prob[y1:y2, x1:x2]
        return float(prob[tea].mean()) if tea.any() else 0.0


class LandCoverModel(Protocol):
    name: str

    def predict(self, image_bgr: np.ndarray) -> LandCoverResult: ...


def _work_copy(image: np.ndarray, max_side: int) -> np.ndarray:
    h, w = image.shape[:2]
    scale = max_side / max(h, w)
    if scale >= 1:
        return image
    return cv2.resize(image, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)


def exgr_index(image_bgr: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Return (ExG - ExR, brightness). Uses chromatic coordinates, so it is
    largely independent of how bright the pixel is."""
    img = image_bgr.astype(np.float32)
    b, g, r = img[..., 0], img[..., 1], img[..., 2]
    total = b + g + r + 1e-6
    rn, gn, bn = r / total, g / total, b / total
    exg = 2 * gn - rn - bn
    exr = 1.4 * rn - gn
    return exg - exr, total / 3.0


class ExgLandCover:
    """Placeholder model: vegetation = 'tea', everything else = 'non_tea'."""

    name = "exg"

    def __init__(self, settings: dict):
        self.s = settings

    def predict(self, image_bgr: np.ndarray) -> LandCoverResult:
        s = self.s
        small = _work_copy(image_bgr, s["work_max_side"])
        if s["blur"] > 1:
            small = cv2.GaussianBlur(small, (s["blur"], s["blur"]), 0)

        index, brightness = exgr_index(small)

        # Soft score: 0.5 at the threshold, 1.0 when clearly green, 0.0 when clearly not
        prob = 0.5 + (index - s["exgr_threshold"]) / (2 * s["margin"])
        prob = np.clip(prob, 0.0, 1.0).astype(np.float32)

        # Very dark pixels: colour is unreliable -> neither tea nor non-tea
        too_dark = brightness < s["min_brightness"]
        prob[too_dark] = 0.5

        h, w = image_bgr.shape[:2]
        if prob.shape != (h, w):
            prob = cv2.resize(prob, (w, h), interpolation=cv2.INTER_LINEAR)

        tea = prob > 0.5
        non_tea = prob < 0.5
        notes = []
        if too_dark.mean() > 0.05:
            notes.append(f"{too_dark.mean():.0%} of pixels too dark to classify")
        return LandCoverResult(
            masks={"tea": tea, "non_tea": non_tea},
            tea_prob=prob,
            model=self.name,
            notes=notes,
        )


def get_landcover_model(settings: dict) -> LandCoverModel:
    """Choose the backend from LANDCOVER['backend'] in constants.py."""
    backend = settings["backend"]
    if backend == "exg":
        return ExgLandCover(settings)
    if backend == "yolo_seg":
        raise NotImplementedError("YOLO-seg land cover is added in S9 (trained model)")
    raise ValueError(f"Unknown land-cover backend: {backend}")