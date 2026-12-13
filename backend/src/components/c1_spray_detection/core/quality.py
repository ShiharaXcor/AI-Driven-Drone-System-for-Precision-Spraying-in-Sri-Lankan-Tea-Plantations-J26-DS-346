"""Simple image-quality checks: is the frame good enough to trust?"""
from dataclasses import dataclass

import cv2
import numpy as np


@dataclass
class ImageQuality:
    sharpness: float      # variance of the Laplacian: low = blurry
    overexposed: float    # share of nearly white pixels
    ok: bool
    problem: str          # "" | "blurry" | "overexposed"


def check_quality(image_bgr: np.ndarray, settings: dict, max_side: int = 1024) -> ImageQuality:
    h, w = image_bgr.shape[:2]
    scale = min(1.0, max_side / max(h, w))
    gray = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY)
    if scale < 1.0:  # same scale for every image, so sharpness values are comparable
        gray = cv2.resize(gray, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)

    sharpness = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    overexposed = float((gray >= 250).mean())

    problem = ""
    if sharpness < settings["min_sharpness"]:
        problem = "blurry"
    elif overexposed > settings["max_overexposed"]:
        problem = "overexposed"
    return ImageQuality(round(sharpness, 1), round(overexposed, 3), problem == "", problem)